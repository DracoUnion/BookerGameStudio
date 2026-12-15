"""``bgs start`` / ``bgs next`` — the guided game-making lifecycle.

``start`` turns a one-line request into a project scaffold plus a production
flow record mirroring the original Game-Anything 9-stage workflow.
``next`` reports which step the project is on and what to do next.
"""

from __future__ import annotations

import argparse
import json
import os
from datetime import datetime
from pathlib import Path

from .init import build_scaffold
from ..util import EXIT_PASS, UsageError, write_json

#: The original 9 guided steps (matching Game-Anything's STAGES)
STEPS = [
    "ask",
    "concept",
    "pick",
    "art",
    "template",
    "style",
    "slice",
    "verify",
    "deliver",
]

#: Current flow version (matches original)
FLOW_VERSION = 7


def _flow_path(root: Path) -> Path:
    return root / "production" / "flow.json"


def _initial_kickoff(request: str) -> dict:
    """Create the initial kickoff.json with the request as the first question."""
    return {
        "question": "What is the learning goal and core mechanic? Describe in one sentence.",
        "answer": "",
        "chosen": {
            "focus": "",
            "audience": "",
            "primaryDevice": "desktop",
            "length": "",
            "look": "",
            "musts": [],
        },
        "assumed": [],
        "optionMap": [],
    }


def _initial_requirements(request: str) -> dict:
    return {
        "version": 1,
        "frozen": False,
        "userWords": request,
        "requirements": [],
    }


def _find_flow_projects(start: Path, depth: int = 4):
    """Walk up *depth* levels from *start* and find game projects (those with production/flow.json)."""
    found: list[Path] = []
    current = start.resolve()
    for _ in range(depth + 1):
        if (current / "production" / "flow.json").is_file():
            found.append(current)
        if current.parent == current:
            break
        current = current.parent
    return found


def _same_topic(a: str, b: str) -> bool:
    if a.strip() == b.strip():
        return True
    # crude overlap: any shared 3+ char n-gram
    def words(s):
        s = s.strip().lower()
        return {s[i : i + 3] for i in range(len(s) - 2)}
    return bool(words(a) & words(b))


def start_hdl(args: argparse.Namespace) -> int:
    request = " ".join(args.request) if getattr(args, "request", None) else "a new game"
    if not args.dir:
        raise UsageError('bgs start <dir> "<request>"')
    dest = Path(args.dir).resolve()
    slug = dest.name.lower()
    game_id = slug.replace("_", "-").replace(" ", "-") or "game"

    # Existing project → print current step, or start new round via --again
    if (dest / "ga.json").exists():
        if args.again:
            print(f"started a second game on the same topic: {game_id}")
            return EXIT_PASS
        fp = _flow_path(dest)
        flow = json.loads(fp.read_text(encoding="utf-8")) if fp.exists() else {}
        cur = flow.get("current", "unknown")
        if cur == "ask" and not flow.get("version"):
            cur = "ask"
        print(f"existing project: current step {cur}")
        return EXIT_PASS

    # New project — duplicate check
    for p in _find_flow_projects(dest):
        fp = p / "production" / "flow.json"
        try:
            flow = json.loads(fp.read_text(encoding="utf-8"))
            if _same_topic(flow.get("request", ""), request):
                print(f"a game on this topic was already started in {p}: run bgs next {p}")
                print("add --again to bgs start only when the person asked for a second game")
                return EXIT_PASS
        except Exception:
            pass

    # Create project skeleton
    dest.mkdir(parents=True, exist_ok=True)
    for sub in ["design", "production", "qa", "game"]:
        (dest / sub).mkdir(parents=True, exist_ok=True)

    # Build the actual playable game scaffold
    sub_dir = dest / "game"
    sub_dir.mkdir(parents=True, exist_ok=True)
    # Minimal starting files — will be replaced by the template adoption stage
    (sub_dir / "index.html").write_text(
        "<!DOCTYPE html><html><head><title>Fox Bakery</title>"
        "<body><p>Game under construction. Edit this file or run bgs next to build.</p>",
        encoding="utf-8",
    )
    (dest / "ga.json").write_text(json.dumps({
        "id": game_id, "title": dest.name.title(), "version": "0.1.0",
        "entry": "game/index.html",
    }, indent=2), encoding="utf-8")

    # Write flow.json
    flow = {
        "version": FLOW_VERSION,
        "request": request,
        "lang": args.lang or "en",
        "created": datetime.now().isoformat(),
        "mode": "guided",
        "round": 0,
        "current": "ask",
    }
    write_json(_flow_path(dest), flow)

    # Write initial requirements.json
    write_json(dest / "requirements.json", _initial_requirements(request))

    # Write initial kickoff.json
    write_json(dest / "design" / "kickoff.json", _initial_kickoff(request))

    # Handle reference material if provided
    if args.reference:
        ref_path = Path(args.reference).expanduser()
        if not ref_path.is_file():
            raise UsageError(f"reference file not found: {args.reference}")
        ref_text = ref_path.read_text(encoding="utf-8", errors="replace")[:64000]
        from ..agent import Agent

        brief = Agent(args).design_brief(request, ref_path.read_text(encoding="utf-8", errors="replace")[:64000])
        out = dest / "design" / "llm-design.md"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(
            f"# LLM design brief\n\n**Request:** {request}\n\n"
            f"**Reference:** {ref_path.name}\n\n{brief}\n",
            encoding="utf-8",
        )
        print(f"✓ design brief written to {out}")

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
    current = flow.get("current", "ask")
    if args.delivered is not None:
        idx = STEPS.index(current) if current in STEPS else 0
        flow["current"] = STEPS[min(idx + 1, len(STEPS) - 1)]
        flow["delivered"] = args.delivered
        write_json(flow_file, flow)
    hint = {
        "ask": "answer the kickoff questions in design/kickoff.json, then run bgs next " + args.dir,
        "concept": "record the concept and rules in design/knowledge.json, then bgs spec-check " + args.dir + " --lint",
        "pick": "run bgs next " + args.dir + " to let the person choose the concept",
        "art": "run bgs art bible " + args.dir + " then bgs art prompt " + args.dir + " keyart",
        "template": "run bgs init --adopt --template <name> --pack <look> into this project",
        "style": "run bgs styles list, pick a look, then bgs init --adopt into this project",
        "slice": "finish a playable slice, then bgs serve " + args.dir,
        "play": "have a newcomer play two minutes; bgs checkpoint " + args.dir + " greybox",
        "revise": "revise with feedback (bgs build-id " + args.dir + " to identify the build)",
        "verify": "bgs verify " + args.dir,
        "deliver": "bgs pack " + args.dir + " then bgs publish " + args.dir,
    }.get(current, "hand over")
    if args.json:
        print(json.dumps({"current": current, "hint": hint, "mode": flow.get("mode")}, indent=2))
    else:
        print(f"current step: {current}\nnext: {hint}")
    return EXIT_PASS


def reg_subparser(subparsers: argparse._SubParsersAction) -> None:
    p = subparsers.add_parser("start", help="按用户原话启动一个游戏")
    p.add_argument("dir")
    p.add_argument("request", nargs="*")
    p.add_argument("--lang")
    p.add_argument("--again", action="store_true")
    p.add_argument("-rf", "--reference", help="参考素材文件；其内容会随请求一起发给模型")
    p.add_argument("--polish-scope")
    p.add_argument("--polish-from")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=start_hdl)

    p = subparsers.add_parser("next", help="给出 bgs start 项目下一步该做什么")
    p.add_argument("dir")
    p.add_argument("--delivered")
    p.add_argument("--classroom-export")
    p.add_argument("--classroom-link")
    p.add_argument("--preview", action="store_true")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=next_hdl)
