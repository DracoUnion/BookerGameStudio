"""Generic, command-agnostic helpers shared by every ``ga`` subcommand.

Port of the reusable pieces of the original CLI plus the BookerMarkdownTool
``util.py`` conventions (file I/O, hashing, templating, slugs, exit codes).
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# Exit-code contract: 0 pass, 1 a check failed / NOT_RUN, 2 usage or setup.
# ---------------------------------------------------------------------------
EXIT_PASS = 0
EXIT_FAIL = 1
EXIT_USAGE = 2


class UsageError(Exception):
    """A usage or setup error. The dispatcher turns this into exit code 2."""


class GateError(Exception):
    """A runtime dependency gate (browser, node, RL) that reports NOT_RUN.

    Carries a structured ``details`` payload so callers can emit a machine
    readable report instead of crashing.
    """

    def __init__(self, message: str, *, reason: str = "not_installed", **details: Any) -> None:
        super().__init__(message)
        self.reason = reason
        self.details = details
        self.details.setdefault("reason", reason)
        self.details.setdefault("message", message)


def read_text(path: Path | str, **kw: Any) -> str:
    return Path(path).read_text(encoding=kw.pop("encoding", "utf-8"), **kw)


def write_text(path: Path | str, text: str, *, mode: str = "w", encoding: str = "utf-8") -> None:
    p = Path(path)
    safe_mkdir(p.parent)
    with open(p, mode, encoding=encoding) as fh:
        fh.write(text)


def read_json(path: Path | str) -> Any:
    try:
        return json.loads(read_text(path))
    except json.JSONDecodeError as error:
        raise UsageError(f"cannot read {Path(path).name}: {error}") from error


def read_json_optional(path: Path | str) -> Any:
    p = Path(path)
    if not p.is_file():
        return None
    return read_json(p)


def write_json(path: Path | str, obj: Any, *, indent: int = 2) -> None:
    write_text(path, json.dumps(obj, indent=indent, ensure_ascii=False) + "\n")


def safe_mkdir(path: Path | str) -> Path:
    p = Path(path)
    p.mkdir(parents=True, exist_ok=True)
    return p


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path | str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_object(obj: Any) -> str:
    """Deterministic hash of a JSON-serialisable value (like ``gen_objs_md5``)."""
    canonical = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return sha256_bytes(canonical.encode("utf-8"))


_SUGGEST = re.compile(r"[^a-z0-9]+")


def slugify(text: str) -> str:
    text = _SUGGEST.sub("-", text.strip().lower()).strip("-")
    return text or "game"


def is_game_id(value: str) -> bool:
    """A game id must be a lowercase slug (enforced by the original ``ga init``)."""
    return bool(re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", value))


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def which(command: str) -> str | None:
    return shutil.which(command)


def render(template: str, **kwargs: str) -> str:
    """Fill ``{placeholder}`` tokens in *template* (like ``render_prompt``)."""
    return template.format(**kwargs)


def ext_cont_block(text: str, tag: str = "content") -> str:
    """Extract the inner text of ``[tag]...[/tag]``; fall back to the raw text."""
    import re as _re
    m = _re.search(rf"\[{re.escape(tag)}\]\s*([\s\S]*?)\s*\[/{re.escape(tag)}\]", text)
    return (m.group(1).strip() if m else text.strip())


def ext_code_block(text: str, lang: str | None = None) -> str | None:
    """Extract the first ```...``` fenced block's body, or None if absent."""
    pat = rf"```{re.escape(lang) if lang else '[a-zA-Z0-9_-]*'}\n?([\s\S]*?)```"
    m = re.search(pat, text)
    return m.group(1).strip() if m else None


def relpath(path: Path | str, start: Path | str | None = None) -> str:
    try:
        return str(Path(path).relative_to(Path(start) if start else Path.cwd()))
    except ValueError:
        return str(path)


def status_icon(status: str) -> str:
    return {
        "PASS": "✓", "FAIL": "✗", "NOT_RUN": "·", "PENDING": "·", "NOT_APPLICABLE": "·",
    }.get(status, "·")


def image_ext(data: bytes) -> str | None:
    """Guess the image extension from the magic bytes, or ``None`` if unknown."""
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if data[:3] == b"\xff\xd8\xff":
        return ".jpg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    if data[:4] == b"II*\x00" or data[:4] == b"MM\x00*":
        return ".tiff"
    if data[:4] == b"\x89PNG" or (data[:2] == b"BM"):
        return ".png" if data[:4] == b"\x89PNG" else ".bmp"
    return None


def write_image(path, blob: bytes) -> str:
    """Write image *blob* to *path*, fixing/adding the extension from its magic bytes."""
    out = Path(path)
    ext = image_ext(blob)
    if ext and out.suffix.lower() != ext:
        out = out.with_suffix(ext)
    safe_mkdir(out.parent)
    out.write_bytes(blob)
    return str(out)


def suite_not_run(message: str, *, reason: str = "not_installed", **details: Any) -> dict[str, Any]:
    """Build a NOT_RUN suite result (a gate could not be satisfied)."""
    payload = {
        "status": "NOT_RUN",
        "summary": message,
        "details": {"gateStatus": "NOT_RUN", "reason": reason, **details},
    }
    return payload


@dataclass
class Result:
    """A thin result wrapper so handlers can return either an exit code or a report."""

    exit_code: int
    report: Any = None
