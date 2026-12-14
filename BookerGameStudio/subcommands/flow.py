"""``bgs start`` / ``bgs next`` — the guided game-making lifecycle.

``start`` turns a one-line request into a project scaffold plus a production
flow record. ``next`` reports which step the project is on and what to do
next, and (like the original) advances a provisional preview after handover.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from .init import build_scaffold
from ..util import EXIT_PASS, UsageError, write_json

#: The guided steps, in order (mirrors the nine-step workflow).
STEPS = ["concept", "style", "slice", "play", "revise", "verify", "pack", "publish"]


def _flow_path(root: Path) -> Path:
    return root / "production" / "flow.json"


def _compose_design(pkg, request: str, reference_path: str, args: argparse.Namespace) -> str:
    """Send the request + the reference file to the model; write design/llm-design.md."""
    from ..agent import Agent
    ref_path = Path(reference_path).expanduser()
    if not ref_path.is_file():
        raise UsageError(f"reference file not found: {reference_path}")
    ref_text = ref_path.read_text(encoding="utf-8", errors="replace")[:64000]
    brief = Agent(args).design_brief(request, ref_text)
    dest = pkg.path("design", "llm-design.md")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(f"# LLM design brief\n\n**Request:** {request}\n\n"
                    f"**Reference:** {ref_path.name}\n\n{brief}\n", encoding="utf-8")
    return brief


def start_hdl(args: argparse.Namespace) -> int:
    request = " ".join(args.request) if getattr(args, "request", None) else "a new game"
    if not args.dir:
        raise UsageError('bgs start <dir> "<request>"')
    dest = Path(args.dir).resolve()
    slug = dest.name.lower()
    game_id = slug.replace("_", "-").replace(" ", "-") or "game"
    try:
        pkg = build_scaffold(dest, game_id=game_id, title=dest.name.title(),
                             knowledge=request, locale=args.lang or "en")
    except UsageError:
        # An existing project: record delivery / polish instead of scaffolding.
        if args.again:
            print(f"started a second {game_id} game on the same topic")
            return EXIT_PASS
        flow = json.loads(_flow_path(dest).read_text(encoding="utf-8")) if _flow_path(dest).exists() else {"current": STEPS[0]}
        print(f"existing project: current step {flow.get('current')}")
        return EXIT_PASS
    if args.reference:
        brief = _compose_design(pkg, request, args.reference, args)
        print(f"✓ design brief written to {pkg.path('design', 'llm-design.md')}")
        if args.json:
            print(brief)
    write_json(_flow_path(pkg.root), {"mode": "guided", "lang": args.lang or "en",
                                       "request": request, "current": STEPS[0]})
    print(f"✓ started {args.dir}")
    print(f"request: {request}")
    print(f"next: bgs next {args.dir}")
    return EXIT_PASS


def next_hdl(args: argparse.Namespace) -> int:
    root = Path(args.dir).resolve()
    flow_file = _flow_path(root)
    if not flow_file.is_file():
        raise UsageError(f"not a bgs start project (missing production/flow.json): {root}")
    flow = json.loads(flow_file.read_text(encoding="utf-8"))
    current = flow.get("current", STEPS[0])
    if args.delivered is not None:
        idx = STEPS.index(current) if current in STEPS else 0
        flow["current"] = STEPS[min(idx + 1, len(STEPS) - 1)]
        flow["delivered"] = args.delivered
        write_json(flow_file, flow)
    hint = {
        "concept": "record the concept and rules in design/knowledge.json, then bgs spec-check " + args.dir + " --lint",
        "style": "run bgs styles list, pick a look, then bgs init --adopt into this project",
        "slice": "finish a playable slice, then bgs serve " + args.dir,
        "play": "have a newcomer play two minutes; bgs checkpoint " + args.dir + " greybox",
        "revise": "revise with feedback (bgs build-id " + args.dir + " to identify the build)",
        "verify": "bgs verify " + args.dir,
        "pack": "bgs pack " + args.dir,
        "publish": "bgs publish " + args.dir,
    }.get(current, "hand over")
    if args.json:
        print(json.dumps({"current": current, "hint": hint, "mode": flow.get("mode")}, indent=2))
    else:
        print(f"current step: {current}\nnext: {hint}")
    return EXIT_PASS


def reg_subparser(subparsers: argparse._SubParsersAction) -> None:
    p = subparsers.add_parser("start", help="Start a game from the person's exact words.")
    p.add_argument("dir"); p.add_argument("request", nargs="*")
    p.add_argument("--lang"); p.add_argument("--again", action="store_true")
    p.add_argument("-rf", "--reference", help="reference material file; its content is sent with the request to the model")
    p.add_argument("--polish-scope"); p.add_argument("--polish-from"); p.add_argument("--json", action="store_true")
    p.set_defaults(func=start_hdl)

    p = subparsers.add_parser("next", help="Print what to do next in a bgs start project.")
    p.add_argument("dir"); p.add_argument("--delivered")
    p.add_argument("--classroom-export"); p.add_argument("--classroom-link")
    p.add_argument("--preview", action="store_true"); p.add_argument("--json", action="store_true")
    p.set_defaults(func=next_hdl)
