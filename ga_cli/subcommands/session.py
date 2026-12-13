"""``bgs session <kind>`` — prepare or import an independent review (pattern b).

Preparing a session is pure Python: it writes the review prompt and a ticket
into the game's ``qa/`` tree. Actually running the review (``--run``) needs a
coding-agent host, so it is gated. Studio roles prepare a role-scoped prompt.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from ..runtime import SESSION_HOSTS, STUDIO_ROLES, gate_report, load_package, require_browser
from ..util import EXIT_FAIL, EXIT_PASS, UsageError, safe_mkdir, write_text

_SESSION_KINDS = ["review", "art-review", "blind"]


def _prepare(args: argparse.Namespace, kind: str, host: str, target_dir: str | None) -> int:
    pkg = load_package(Path(target_dir or ".").resolve())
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
"""
    write_text(prompt, brief)
    ticket.write_text(json.dumps({"kind": kind, "host": host, "game": pkg.manifest["id"],
                                  "prompt": str(prompt.relative_to(pkg.root))}, indent=2))
    if args.host == "manual" or not args.run:
        print(f"prompt:  {prompt.relative_to(pkg.root)}")
        print(f"ticket:  {ticket.name}")
        print(f"command: run the review in {args.host} when available")
        return EXIT_PASS
    # --run: needs a host to actually drive the review.
    gate = require_browser()
    if not gate["ok"]:
        print(json.dumps(gate_report(gate, f"session {kind}", detail=f"--run needs a {host} host"), indent=2))
        return EXIT_FAIL
    print(f"session pending: {host} review started at {prompt}")
    return EXIT_FAIL


def session_hdl(args: argparse.Namespace) -> int:
    kind = args.kind
    if kind in STUDIO_ROLES:
        if not args.dir:
            raise UsageError(f"bgs session {kind} <dir> --phase <phase>")
        return _prepare(args, f"role-{kind}", args.host or "manual", args.dir)
    if kind not in _SESSION_KINDS:
        raise UsageError(f"unknown session kind {kind!r}; use {', '.join(_SESSION_KINDS + STUDIO_ROLES)}")
    return _prepare(args, kind, args.host, args.dir)


def reg_subparser(subparsers: argparse._SubParsersAction) -> None:
    parser = subparsers.add_parser(
        "session", help="Prepare or import an independent review.",
        description=f"bgs session {'|'.join(_SESSION_KINDS + STUDIO_ROLES)} --host <id>")
    parser.add_argument("kind", choices=_SESSION_KINDS + STUDIO_ROLES)
    parser.add_argument("dir", nargs="?", help="the game package directory")
    parser.add_argument("--host", default="manual")
    parser.add_argument("--model")
    parser.add_argument("--run", action="store_true")
    parser.add_argument("--builder")
    parser.add_argument("--out")
    parser.add_argument("--phase")
    parser.add_argument("--finish")
    parser.add_argument("--json", action="store_true")
    parser.set_defaults(func=session_hdl)
