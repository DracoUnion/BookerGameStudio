"""Game-Anything-specific shared infrastructure.

This is the domain analogue of the LLM client layer in the reference project:
everything the subcommands need to load a game package, serve it locally, and
report on the runtime dependencies that only the original Node.js harness can
fully provide (a Playwright browser, headless RL training, paid media keys).

Pure-Python commands run fully here. The commands that need a browser or an
agent-learning runtime return a structured NOT_RUN report through the gates
below instead of crashing — that keeps the CLI honest and testable on a
machine without Node/Playwright.
"""

from __future__ import annotations

import http.server
import json
import socket
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import HARNESS_DIR
from .util import (
    UsageError,
    read_json_optional,
    read_text,
    safe_mkdir,
    sha256_bytes,
    which,
)

# -- static rosters pulled from the original harness -----------------------

#: Engine names accepted by ``bgs init --engine``. ``plain`` is the browser starter.
ENGINES: list[str] = ["plain", "realtime", "scene", "3d", "diorama", "unity", "godot"]

#: Genre template ids shipped in ``harness/kits/genre-templates``.
GENRE_TEMPLATES: list[str] = [
    "action-rpg", "auto-battler", "balance-3d", "branching-story", "breeding-sim",
    "builder-sandbox", "card-duel", "card-roguelite", "city-builder",
    "conveyor-action", "courtroom-reaction", "fishing", "forecast-duel",
    "grid-tactics", "investigation", "logic-puzzle", "orbital-puzzle",
    "platformer", "policy-turns", "production-chain", "racing", "room-management",
    "rts-lite", "soaring-race", "sports", "story-rpg", "survival-crafting",
    "timing-arcade", "tower-defense", "traffic-3d", "truss-bridge",
]

#: The six player-facing checks ``bgs verify`` runs, grouped the way the CLI does.
VERIFY_GROUPS: dict[str, list[str]] = {
    "validate": ["launch", "render", "input", "determinism", "restart", "readability", "onboarding", "world"],
    "playtest": ["coreLoop", "outcome", "groundTruth", "difficulty", "dominance"],
    "spec-check": ["spec"],
    "art-check": ["assets", "art"],
}

#: Review/session hosts (from ``harness/cli/lib/hosts.json``).
HOSTS: list[dict[str, Any]] = [
    {"id": "codex", "name": "Codex", "cli": ["codex"], "review": True, "model": True},
    {"id": "claude", "name": "Claude Code", "cli": ["claude"], "review": True, "model": True},
    {"id": "workbuddy", "name": "WorkBuddy", "cli": ["codebuddy"], "review": True, "model": False},
    {"id": "gemini", "name": "Gemini CLI", "cli": ["gemini"], "review": True, "model": True},
    {"id": "agy", "name": "Antigravity CLI", "cli": ["agy"], "review": True, "model": True},
    {"id": "cursor", "name": "Cursor", "cli": ["cursor-agent"], "review": False, "model": False},
    {"id": "opencode", "name": "OpenCode", "cli": ["opencode"], "review": False, "model": False},
    {"id": "deepseek", "name": "DeepSeek Harness", "cli": ["dsh"], "review": True, "model": False},
    {"id": "copilot", "name": "GitHub Copilot", "cli": ["copilot"], "review": False, "model": False},
    {"id": "nanobot", "name": "nanobot", "cli": ["nanobot"], "review": False, "model": False},
]

#: Studio roles a ``bgs session <role>`` can prepare.
STUDIO_ROLES: list[str] = [
    "designer", "narrative", "art", "audio", "interface", "build", "qa", "production",
]

SESSION_HOSTS: list[str] = ["manual", "codex", "claude", "gemini", "agy", "deepseek"]

#: The six checks, as (English, 简体中文, suites) tuples, shown by ``bgs verify``.
PLAYER_CHECKS: list[tuple[str, str, list[str]]] = [
    ("Opens and plays", "能打开能玩", ["launch", "render", "input", "determinism", "restart", "readability", "onboarding", "world"]),
    ("A newcomer knows what to do", "新手知道要做什么", ["ux", "notext"]),
    ("Looks good in the chosen style", "看起来符合所选风格", ["assets", "art", "life"]),
    ("Fun and fair", "好玩且公平", ["difficulty", "dominance", "coverage"]),
    ("The domain's rules decide outcomes", "领域规则决定结果", ["groundTruth"]),
    ("Replays reliably and agents can train", "可复现且智能体可训练", ["mastery"]),
]


# -- package loading -------------------------------------------------------


def read_project_json_bytes(root: Path, relative: str, flag: str) -> bytes:
    """Read a package-relative JSON file, rejecting absolute/escaping paths."""
    parts = relative.split("/")
    if not relative.endswith(".json") or any(p in ("", ".", "..") for p in parts):
        raise UsageError(f"{flag} needs a package-relative JSON path")
    target = Path(root)
    for i, part in enumerate(parts):
        target = target / part
        if i == len(parts) - 1:
            if not target.is_file():
                raise UsageError(f"{flag} needs a regular package file at {relative}")
        elif not target.is_dir():
            raise UsageError(f"{flag} needs a regular package file at {relative}")
    return target.read_bytes()


def read_project_json(root: Path, relative: str, flag: str) -> Any:
    return json.loads(read_project_json_bytes(root, relative, flag).decode("utf-8"))


def _languages(manifest: dict[str, Any]) -> dict[str, list[str]]:
    i18n = manifest.get("i18n") or {}
    locales = list(i18n.get("locales") or ([i18n.get("default")] if i18n.get("default") else []))
    return {"locales": locales, "default": i18n.get("default")}


def _platforms(manifest: dict[str, Any]) -> list[str]:
    plats = manifest.get("platforms") or ["desktop"]
    return list(plats)


def platform_viewport(manifest: dict[str, Any], platform: str) -> dict[str, int]:
    table = {
        "desktop": {"width": 1280, "height": 800},
        "tablet": {"width": 834, "height": 1112},
        "phone": {"width": 393, "height": 852},
    }
    return table.get(platform, table["desktop"])


class _StaticHandler(http.server.SimpleHTTPRequestHandler):
    """Serve a package root; rewrite request paths to the entry on the index."""

    def log_message(self, *args: Any) -> None:  # keep the preview quiet
        return


@dataclass
class PreviewServer:
    """A tiny static preview server (pure Python, replaces the Node runtime)."""

    base: str
    _httpd: Any = field(repr=False, default=None)
    _thread: Any = field(repr=False, default=None)

    def close(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        if self._thread is not None:
            self._thread.join(timeout=2)


def serve(root: Path | str, port: int = 0, scope: str | None = None) -> PreviewServer:
    """Serve *root* over loopback and return a server with a stable base URL.

    The original ``ga`` uses a Node preview runtime; a plain static game is
    served faithfully by the standard library here. ``scope`` mirrors the
    original's path scoping but is accepted for API compatibility.
    """
    root = Path(root).resolve()
    if not root.is_dir():
        raise UsageError(f"package directory does not exist: {root}")
    safe_mkdir(root / "qa")

    class Handler(_StaticHandler):
        def __init__(self, *a: Any, **kw: Any) -> None:
            super().__init__(*a, directory=str(root), **kw)

    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return PreviewServer(base=f"http://127.0.0.1:{port}/", _httpd=httpd, _thread=thread)


# -- the loaded game package ----------------------------------------------


@dataclass
class Package:
    root: Path
    manifest: dict[str, Any]
    evidence_root: Path = field(default=None)

    def __post_init__(self) -> None:
        if self.evidence_root is None:
            self.evidence_root = self.root

    @property
    def domain(self) -> str:
        return self.manifest.get("domain", "")

    @property
    def player_capability(self) -> str:
        return self.manifest.get("playerCapability", "")

    @property
    def languages(self) -> dict[str, list[str]]:
        return _languages(self.manifest)

    @property
    def platforms(self) -> list[str]:
        return _platforms(self.manifest)

    @property
    def thresholds(self) -> dict[str, Any]:
        return self.manifest.get("thresholds") or {}

    def path(self, *parts: str) -> Path:
        return self.root.joinpath(*parts)


def load_package(root: str | Path, *, evidence_dir: str | None = None) -> Package:
    root = Path(root).resolve()
    manifest_file = root / "ga.json"
    if not manifest_file.is_file():
        raise UsageError(f"not a game package (missing ga.json): {root}")
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    if not manifest.get("id"):
        raise UsageError(f"{manifest_file} has no id")
    ev = Path(evidence_dir).resolve() if evidence_dir else None
    return Package(root=root, manifest=manifest, evidence_root=ev or root)


def playable_identity(root: Path, manifest: dict[str, Any]) -> dict[str, Any]:
    """A stable digest of the playable build (entry + manifest)."""
    entry = manifest.get("entry", "game/index.html")
    files: list[tuple[str, str]] = []
    try:
        entry_path = root / entry
        if entry_path.is_file():
            files.append((entry, sha256_bytes(entry_path.read_bytes())))
    except OSError:
        pass
    files.append((str("ga.json"), sha256_bytes(json.dumps(manifest, sort_keys=True).encode())))
    blob = "\n".join(f"{name} {digest}" for name, digest in sorted(files))
    return {"entry": entry, "files": [dict(zip(("name", "sha256"), f)) for f in files],
            "digest": sha256_bytes(blob.encode())}


# -- runtime gates (browser / node / RL) ------------------------------------


def require_node() -> dict[str, Any]:
    """Report Node.js availability; the headless runtime is Node-gated."""
    node = which("node")
    if not node:
        return {"ok": False, "message": "Node.js is not installed (needed for the headless game rules and Playwright)"}
    return {"ok": True, "message": "Node.js available"}


def require_browser(manifest: dict[str, Any] | None = None) -> dict[str, Any]:
    """Whether a Playwright browser is available for the browser suites.

    The Python port drives the browser suites through Python Playwright when
    available; otherwise it reports NOT_RUN so the pure-Python checks can
    still run.
    """
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return {"ok": False, "message": "Python Playwright is not installed"}
    with sync_playwright() as p:
        for bt in (p.chromium, p.firefox, p.webkit):
            try:
                browser = bt.launch()
                browser.close()
                return {"ok": True, "message": f"browser available via Python Playwright ({bt.name})"}
            except Exception:
                continue
    return {"ok": False, "message": "Playwright installed but no browser could launch"}


def require_agents() -> dict[str, Any]:
    """The RL / agent-environment gate (``bgs env``/``arena``/``window``)."""
    return require_node()


def gate_report(gate: dict[str, Any], command: str, *, detail: str = "") -> dict[str, Any]:
    """Turn a gate into a machine-readable NOT_RUN result for *command*."""
    from .util import suite_not_run
    reason = "browser" if command in ("verify", "shots", "record", "art-shots") else \
        "node" if command in ("env", "arena", "window", "evolve") else "runtime"
    return suite_not_run(gate.get("message", "runtime unavailable"), reason=reason,
                         gate=command, detail=detail)
