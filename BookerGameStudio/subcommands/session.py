"""``bgs session <kind>`` — prepare or import / run an independent review.

Preparing a session is pure Python: it writes the review prompt and a ticket
into the game's ``qa/`` tree. ``--run`` performs a real model review of the
build's governing artifacts (``Agent.review``) — attaching ``--image`` stills
routes the review through the vision model. Studio roles prepare a role prompt.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from ..runtime import STUDIO_ROLES, load_package
from ..util import EXIT_FAIL, EXIT_PASS, UsageError, read_json_optional, safe_mkdir, write_text

_SESSION_KINDS = ["review", "art-review", "blind"]


def _spec_blob(pkg) -> str:
    """Concatenate the governing artifacts of the game for the model to review."""
    m = pkg.manifest
    parts = [f"# {m.get('title') or m.get('id')} ({m.get('id')})",
             f"domain: {pkg.domain} | playerCapability: {m.get('playerCapability', '')} | genre: {m.get('genre', '')}"]
    for rel, label in (("requirements.json", "requirements"),
                       ("design/knowledge.json", "knowledge"),
                       ("design/levels.json", "levels")):
        data = read_json_optional(pkg.root / rel)
        if data:
            parts.append(f"## {label}\n{json.dumps(data, ensure_ascii=False, indent=2)}")
    brief = pkg.root / "design" / "llm-design.md"
    if brief.is_file():
        parts.append("## design/llm-design.md\n" + brief.read_text(encoding="utf-8")[:8000])
    flow = read_json_optional(pkg.root / "production" / "flow.json")
    if flow:
        parts.append(f"current production step: {flow.get('current')}")
    return "\n\n".join(parts)


def _review(args: argparse.Namespace, kind: str, pkg, host: str) -> int:
    """Run a real model review of the build material and write the verdict."""
    from ..agent import Agent
    raws: list[bytes] = []
    for p in (getattr(args, "image", None) or []):
        blob = Path(p).read_bytes()
        if blob:
            raws.append(blob)
    question = (getattr(args, "prompt", None) or "").strip() or None
    verdict = Agent(args).review(_spec_blob(pkg), raws, question)

    out = pkg.root / "qa" / "sessions" / kind / f"{kind}.md"
    safe_mkdir(out.parent)
    out.write_text(verdict + "\n", encoding="utf-8")
    (out.parent / f"{kind}.verdict.json").write_text(json.dumps(
        {"kind": kind, "host": host, "game": pkg.manifest["id"],
         "status": "REVIEWED", "report": str(out.relative_to(pkg.root))}, indent=2), encoding="utf-8")
    print(f"report:  {out.relative_to(pkg.root)}")
    print(verdict)
    return EXIT_PASS


def _prepare(args: argparse.Namespace, kind: str, host: str, target_dir: str | None) -> int:
    pkg = load_package(Path(target_dir or ".").resolve())
    if args.run:
        return _review(args, kind, pkg, host)
    qa = safe_mkdir(pkg.root / "qa" / "sessions") / kind
    prompt = qa / f"{kind}.prompt.md"
    ticket = qa / f"{kind}.ticket.json"
    brief = f"""# Independent {kind} review

Game: {pkg.manifest.get('title') or pkg.manifest.get('id')} ({pkg.manifest['id']})
Host: {host}

Play the frozen build and record, with evidence:
- what a newcomer understands in the first two minutes,
- whether the deciding rules actually change outcomes,
- any rule that dominates the legal choices.

Run with: bgs session {kind} {pkg.root.name} --run [--image <shot.png> ...] [--prompt "<question>"]
"""
    write_text(prompt, brief)
    ticket.write_text(json.dumps({"kind": kind, "host": host, "game": pkg.manifest["id"],
                                  "prompt": str(prompt.relative_to(pkg.root))}, indent=2), encoding="utf-8")
    print(f"prompt:  {prompt.relative_to(pkg.root)}")
    print(f"ticket:  {ticket.name}")
    print(f"command: bgs session {kind} <dir> --run [--image ...] to run the model review now")
    return EXIT_PASS


def session_hdl(args: argparse.Namespace) -> int:
    kind = args.kind
    if kind in STUDIO_ROLES:
        if not args.dir:
            raise UsageError(f"bgs session {kind} <dir> --phase <phase>")
        return _prepare(args, f"role-{kind}", args.review_host or "manual", args.dir)
    if kind not in _SESSION_KINDS:
        raise UsageError(f"unknown session kind {kind!r}; use {', '.join(_SESSION_KINDS + STUDIO_ROLES)}")
    return _prepare(args, kind, args.review_host, args.dir)


def reg_subparser(subparsers: argparse._SubParsersAction) -> None:
    parser = subparsers.add_parser(
        "session", help="Prepare, run, or import an independent review.",
        description=f"bgs session {'|'.join(_SESSION_KINDS + STUDIO_ROLES)} --host <id> [--run]")
    parser.add_argument("kind", choices=_SESSION_KINDS + STUDIO_ROLES)
    parser.add_argument("dir", nargs="?", help="the game package directory")
    parser.add_argument("--host", dest="review_host", default="manual")
    parser.add_argument("--run", action="store_true", help="run the model review now")
    parser.add_argument("--builder")
    parser.add_argument("--image", action="append", help="a frame to review (repeatable)")
    parser.add_argument("--prompt")
    parser.add_argument("--out")
    parser.add_argument("--phase")
    parser.add_argument("--finish")
    parser.add_argument("--json", action="store_true")
    parser.set_defaults(func=session_hdl)