"""``bgs assets <action>`` — asset provenance, availability and generation.

Nested command: ``lines``, ``check`` and ``providers`` run in pure Python;
``fetch``/``import``/``gen`` touch the network or external media tools and are
reported as gated rather than silently faked.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from ..runtime import gate_report, load_package
from ..util import (
    EXIT_FAIL,
    EXIT_PASS,
    UsageError,
    read_json_optional,
    safe_mkdir,
)

#: Generation providers the original ships, keyed by the env var that configures them.
PROVIDERS: list[dict] = [
    {"id": "openai", "media": "image", "env": "OPENAI_API_KEY", "builtIn": True},
    {"id": "nano-banana", "media": "image", "env": "GEMINI_API_KEY", "builtIn": True},
    {"id": "happywan", "media": "video", "env": "HAPPYWAN_API_KEY", "builtIn": True},
    {"id": "seedance", "media": "video", "env": "SEEDANCE_API_KEY", "builtIn": True},
    {"id": "minimax-m4", "media": "review", "env": "MINIMAX_API_KEY", "builtIn": True},
    {"id": "comfyui", "media": "image", "env": "COMFYUI_URL", "builtIn": False},
]


def _assets_check(pkg_root: Path, json_out: bool) -> int:
    pkg = load_package(pkg_root)
    ledger = read_json_optional(pkg.root / "game" / "assets" / "manifest.json")
    assets = (ledger or {}).get("assets", [])
    problems: list[str] = []
    for i, a in enumerate(assets):
        where = a.get("path", f"assets[{i}]")
        if not a.get("path"):
            problems.append(f"{i}: missing path")
            continue
        src = a.get("source") or {}
        if src.get("kind") in (None, "open", "imported", "model", "audio"):
            if not src.get("license"):
                problems.append(f"{where}: no provenance licence")
        if a.get("anchor") is False and src.get("kind") == "generated" and not a.get("derivedFrom"):
            problems.append(f"{where}: generated asset must derive from the key art")
    payload = {"ok": not problems, "problems": problems, "assetFiles": len(assets)}
    if json_out:
        print(json.dumps(payload, indent=2))
    else:
        for p in problems:
            print(f"✗ {p}")
        if not problems:
            print("✓ ok")
    return EXIT_PASS if payload["ok"] else EXIT_FAIL


def _assets_lines(json_out: bool) -> int:
    import os
    lines = {
        "code": {"ok": True, "why": "the plain browser starter is code only"},
        "open": {"ok": False, "why": "no open-asset catalogue configured"},
        "gen": {"cli": {"why": "no generation CLI on PATH"},
                "host": {"status": "none", "why": "no image-gen host configured"}},
    }
    for p in PROVIDERS:
        if os.environ.get(p["env"]):
            lines["gen"]["host"]["status"] = "configured"
            lines["gen"]["host"]["why"] = p["id"]
    print(f"{'✓' if lines['code']['ok'] else '✗'} code    {lines['code']['why']}")
    print(f"{'✓' if lines['open']['ok'] else '✗'} open    {lines['open']['why']}")
    print(f"· gen CLI: {lines['gen']['cli']['why']}")
    print(f"· gen host tools: {lines['gen']['host']['status']} ({lines['gen']['host']['why']})")
    return EXIT_PASS


def _assets_providers(json_out: bool) -> int:
    import os
    rows = []
    for p in PROVIDERS:
        configured = bool(os.environ.get(p["env"]))
        row = {"provider": p["id"], "media": p["media"], "key": p["env"],
               "configured": configured, "builtIn": p["builtIn"], "inputs": [], "params": {}}
        rows.append(row)
    if json_out:
        print(json.dumps(rows, indent=2))
    else:
        for row in rows:
            mark = "✓" if row["configured"] else "·"
            print(f"{mark} {row['provider']:<12} {row['media']:<6} {row['key']}"
                  + ("" if row["builtIn"] else " (GA_PROVIDER_PATH)"))
    return EXIT_PASS


def _assets_gen(args: argparse.Namespace) -> int:
    """Generate one asset (real call). ``--kind video`` goes through
    ``SeedanceClient``; the default (image) goes through ``OpenAIClient.call_tti``.
    """
    import os
    prompt = (getattr(args, "prompt", None) or "").strip()
    if not prompt:
        raise UsageError('bgs assets gen <dir> --prompt "..." [--kind image|video] [--out p]')
    if getattr(args, "kind", None) == "video":
        return _assets_gen_video(args, prompt)

    from ..openai import LLMError, OpenAIClient
    key = getattr(args, "tti_key", None) or getattr(args, "key", None) or os.environ.get("OPENAI_API_KEY")
    host = getattr(args, "tti_host", None) or getattr(args, "host", None)
    model = getattr(args, "im", None) or getattr(args, "tti_model", None) or getattr(args, "model", None)
    if not key:
        raise UsageError("set -ik/--tti-key (or -k/--key / OPENAI_API_KEY) to generate")
    if not model:
        raise UsageError("set -im/--tti-model (or -m/--model) for the image model")

    client = OpenAIClient(api_key=key, base_url=host, stream=False)
    out = Path(getattr(args, "out", None) or
               Path(getattr(args, "target", None) or ".").resolve() / "design" / "art-raw" / "generated.png")
    size = getattr(args, "size", None) or "1024x1024"
    try:
        blob = client.call_tti_retry(prompt, model, size, nothrow=False)
    except LLMError as error:
        print(f"bgs: {error}")
        return EXIT_FAIL
    if blob is None:
        print("bgs: image generation failed")
        return EXIT_FAIL
    safe_mkdir(out.parent)
    out.write_bytes(blob)
    print(json.dumps({"file": str(out), "model": model, "size": size, "bytes": len(blob)}, indent=2)
          if getattr(args, "json", False) else f"✓ {out} ({len(blob)} bytes, {model})")
    return EXIT_PASS


def _assets_gen_video(args: argparse.Namespace, prompt: str) -> int:
    """Text-to-video via ``SeedanceClient`` (``-sk/-sh/-sm`` globals)."""
    from ..seedance import SeedanceAuthError, SeedanceError, create_client_from_args
    try:
        client = create_client_from_args(args)
    except SeedanceAuthError as error:
        raise UsageError(str(error))
    out = Path(getattr(args, "out", None) or
               Path(getattr(args, "target", None) or ".").resolve() / "design" / "art-raw" / "generated.mp4")
    try:
        task_id = client.create_video_task(prompt, duration=int(getattr(args, "seconds", None) or 8))
        video_url = client.wait_video_task(task_id)
        downloaded = client.download_video(video_url, str(out))
    except SeedanceError as error:
        print(f"bgs: {error}")
        return EXIT_FAIL
    finally:
        client.close()
    print(json.dumps({"file": str(downloaded), "provider": "seedance"}, indent=2)
          if getattr(args, "json", False) else f"✓ {downloaded} (seedance)")
    return EXIT_PASS


def _gated(args: argparse.Namespace, action: str, note: str) -> int:
    from ..runtime import require_node
    gate = require_node()
    print(json.dumps(gate_report(gate, f"assets {action}", detail=note), indent=2))
    return EXIT_FAIL


def assets_hdl(args: argparse.Namespace) -> int:
    action = getattr(args, "action", None)
    if action == "check":
        target = Path(args.target or ".").resolve()
        return _assets_check(target, args.json)
    if action == "lines":
        return _assets_lines(args.json)
    if action == "providers":
        return _assets_providers(args.json)
    if action == "fetch":
        return _gated(args, "fetch", "downloading an open-licence asset needs HTTPS access")
    if action == "import":
        return _gated(args, "import", "converting media provenance needs ffmpeg / the media toolchain")
    if action == "gen":
        return _assets_gen(args)
    raise UsageError("bgs assets lines|fetch|import|check|gen|providers")


def reg_subparser(subparsers: argparse._SubParsersAction) -> None:
    parser = subparsers.add_parser(
        "assets", help="Asset provenance, availability and generation.",
        description="bgs assets lines|fetch|import|check|gen|providers")
    sub = parser.add_subparsers(dest="action", required=True)

    sub.add_parser("lines", help="Show code, open and generated asset availability").set_defaults(action="lines")
    p_check = sub.add_parser("check", help="Check provenance for every shipped asset.")
    p_check.add_argument("target", nargs="?", help="the game package directory")
    p_check.add_argument("--json", action="store_true")
    p_check.set_defaults(action="check")
    p_fetch = sub.add_parser("fetch", help="Download an open-licence asset and record provenance.")
    p_fetch.add_argument("url"); p_fetch.add_argument("target", nargs="?")
    p_fetch.add_argument("--license"); p_fetch.add_argument("--author")
    p_fetch.add_argument("--json", action="store_true")
    p_fetch.set_defaults(action="fetch")
    p_imp = sub.add_parser("import", help="Convert local art, a model or audio with provenance.")
    p_imp.add_argument("target"); p_imp.add_argument("source")
    p_imp.add_argument("--kind"); p_imp.add_argument("--license"); p_imp.add_argument("--author")
    p_imp.add_argument("--json", action="store_true")
    p_imp.set_defaults(action="import")
    p_gen = sub.add_parser("gen", help="Generate one image/video via OpenAIClient/SeedanceClient (real call).")
    p_gen.add_argument("target", nargs="?")
    p_gen.add_argument("--provider"); p_gen.add_argument("--prompt")
    p_gen.add_argument("--out"); p_gen.add_argument("--kind"); p_gen.add_argument("--size")
    p_gen.add_argument("--seconds")
    p_gen.add_argument("--json", action="store_true")
    p_gen.set_defaults(action="gen")
    p_prov = sub.add_parser("providers", help="List the generation providers.")
    p_prov.add_argument("--json", action="store_true")
    p_prov.set_defaults(action="providers")

    # default json flag for actions that registered it
    parser.set_defaults(func=assets_hdl)
