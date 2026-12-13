"""``bgs start`` / ``bgs next`` — the guided game-making lifecycle.

``start`` turns a one-line request into a project scaffold plus a production
flow record. ``next`` reports which step the project is on and what to do
next, and (like the original) advances a provisional preview after handover.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .init import build_scaffold
from ..util import EXIT_PASS, UsageError, write_json

#: The guided steps, in order (mirrors the nine-step workflow).
STEPS = ["concept", "style", "slice", "play", "revise", "verify", "pack", "publish"]


def _flow_path(root: Path) -> Path:
    return root / "production" / "flow.json"


def start_hdl(args: argparse.Namespace) -> int:
    request = " ".join(args.request.split()) if getattr(args, "request", None) else "a new game"
    if not args.dir:
        raise UsageError('bgsstart <dir> "<request>"')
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
        flow = json.loads(_flow_path(dest).read_text()) if _flow_path(dest).exists() else {"current": STEPS[0]}
        print(f"existing project: current step {flow.get('current')}")
        return EXIT_PASS
    write_json(_flow_path(pkg.root), {"mode": "guided", "lang": args.lang or "en",
                                       "request": request, "current": STEPS[0]})
    print(f"✓ started {args.dir}")
    print(f"request: {request}")
    print(f"next: bgsnext {args.dir}")
    return EXIT_PASS


def next_hdl(args: argparse.Namespace) -> int:
    root = Path(args.dir).resolve()
    flow_file = _flow_path(root)
    if not flow_file.is_file():
        raise UsageError(f"not a bgsstart project (missing production/flow.json): {root}")
    flow = json.loads(flow_file.read_text())
    current = flow.get("current", STEPS[0])
    if args.delivered is not None:
        idx = STEPS.index(current) if current in STEPS else 0
        flow["current"] = STEPS[min(idx + 1, len(STEPS) - 1)]
        flow["delivered"] = args.delivered
        write_json(flow_file, flow)
    hint = {
        "concept": "record the concept and rules in design/knowledge.json, then bgsspec-check " + args.dir + " --lint",
        "style": "run bgsstyles list, pick a look, then bgsinit --adopt into this project",
        "slice": "finish a playable slice, then bgsserve " + args.dir,
        "play": "have a newcomer play two minutes; bgscheckpoint " + args.dir + " greybox",
        "revise": "revise with feedback (bgsbuild-id " + args.dir + " to identify the build)",
        "verify": "bgsverify " + args.dir,
        "pack": "bgspack " + args.dir,
        "publish": "bgspublish " + args.dir,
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
    p.add_argument("--polish-scope"); p.add_argument("--polish-from"); p.add_argument("--json", action="store_true")
    p.set_defaults(func=start_hdl)

    p = subparsers.add_parser("next", help="Print what to do next in a bgsstart project.")
    p.add_argument("dir"); p.add_argument("--delivered")
    p.add_argument("--classroom-export"); p.add_argument("--classroom-link")
    p.add_argument("--preview", action="store_true"); p.add_argument("--json", action="store_true")
    p.set_defaults(func=next_hdl)
