"""``bgs start`` / ``bgs next`` — the guided game-making lifecycle.

``start`` turns a one-line request into a project scaffold plus a production
flow record mirroring the original Game-Anything 9-stage workflow.
``next`` reports which step the project is on; ``--run`` actually executes it
via the Agent with ``call_llm_with_toolcall_retry`` + all available tools.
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


def _read_json_opt(root: Path, name: str):
    try:
        p = root / name
        if p.is_file():
            return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        pass
    return None


def _write_json(root: Path, name: str, data) -> None:
    p = root / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _ensure_dirs(root: Path):
    for sub in ["design", "production", "qa", "game"]:
        (root / sub).mkdir(parents=True, exist_ok=True)


def _stage_status(root: Path) -> str:
    """Return the current stage ID by checking filesystem artifacts."""
    if not (root / "ga.json").exists():
        return "unknown"
    # Check stage completion in order
    if not (root / "design" / "kickoff.json").is_file():
        return "ask"
    k = _read_json_opt(root, "design/kickoff.json") or {}
    if not k.get("answer"):
        return "ask"
    if not (root / "design" / "concept-scores.json").is_file():
        return "concept"
    if not (root / "design" / "concept-pick.json").is_file():
        return "pick"
    if not (root / "design" / "art-bible.json").is_file():
        return "art"
    # Check for a non-default index.html (means the game has real content)
    idx = root / "game" / "index.html"
    if idx.is_file() and "Fox Bakery" not in idx.read_text(encoding="utf-8"):
        return "slice"
    if (root / "qa" / "verification.json").is_file() \
            and (_read_json_opt(root, "qa/verification.json") or {}).get("status") == "PASS":
        return "verify"
    if (root / "qa" / "delivery.json").is_file():
        return "deliver"
    return "template"


# ── FlowRunner: run the next stage via call_llm_with_toolcall_retry ──────

def _tools_prompt(root: Path) -> str:
    request = ""
    flow = _read_json_opt(root, "production/flow.json") or {}
    request = flow.get("request", "a game")
    return request


def _advance_current(root: Path) -> str:
    """Advance the current stage in flow.json to the next one after a stage completes."""
    status = _stage_status(root)
    flow = _read_json_opt(root, "production/flow.json") or {}
    flow["current"] = status
    _write_json(root, "production/flow.json", flow)
    return status


def _run_stage(args: argparse.Namespace) -> int:
    """Execute the current stage using call_llm_with_toolcall_retry + tools."""
    root = Path(args.dir).resolve()
    if not _flow_path(root).is_file():
        raise UsageError(f"not a bgs start project (missing production/flow.json): {root}")
    stage = _stage_status(root)
    flow = _read_json_opt(root, "production/flow.json") or {}
    request = flow.get("request", "a game")
    lang = flow.get("lang", "en")

    if stage == "deliver":
        print("all stages complete — the game is ready to hand over.")
        return EXIT_PASS

    from ..agent import Agent
    from .. import pmt

    if stage == "ask":
        # ask is a user-interaction stage, not an LLM action
        print("current step: ask")
        print("next: answer the kickoff questions in design/kickoff.json, then run bgs next <dir> --run")
        return EXIT_PASS

    if stage == "pick":
        # pick is a user-interaction stage
        print("current step: pick")
        print("next: review the concepts in design/concept-scores.json and write design/concept-pick.json, then run bgs next <dir> --run")
        return EXIT_PASS

    # Build the stage-specific prompt and let the Agent use tools
    prompt_map = {
        "concept": (
            f"Design the game concept for this request: {request}\n\n"
            "Write design/concept-scores.json with at least 2 passing concepts "
            "(concepts with scores >= 13 on the 8-dimension rubric, none scoring 0). "
            "Each concept has: id, title, card (role, decision, firstScreenshot, best10s), "
            "scores [8 numbers 0-2], evidence [8 quotes], reviewer. "
            "Read design/kickoff.json for the chosen focus/audience/look/musts."
        ),
        "art": (
            f"Write design/art-bible.json for this game: {request}\n\n"
            "Fields: title, about, look (specific light/line/material), palette (2-4 hex colours), "
            "do (2-4 rules), avoid (2-4 rules). Read design/concept-pick.json if it exists for the "
            "chosen concept title. Then verify with bgs art bible <dir>."
        ),
        "template": (
            f"Adopt a genre template into this project.\n\n"
            "Run: bgs init <dir> --adopt --template <name> --pack <look>\n"
            f"Pick a template that fits: {request}\n\n"
            "After adopting, the game/index.html must contain the real game."
        ),
        "style": (
            f"Generate key art for this game.\n\n"
            "Run: bgs art prompt <dir> keyart\n"
            "Then: bgs art gen <dir> --as keyart\n"
            f"Based on the design: {request}"
        ),
        "slice": (
            f"Build or finish the playable game slice.\n\n"
            "The game/index.html should be a complete, playable game. "
            f"Request: {request}\n\n"
            "Read design/concept-scores.json and design/art-bible.json for the design."
        ),
        "verify": (
            "Run: bgs verify <dir>\n\n"
            "Check the qa/verification.json report and fix any FAIL suites."
        ),
    }

    prompt_text = prompt_map.get(stage, "Continue the game-making flow.")

    from ..openai import ToolsMixin
    tools = ToolsMixin()
    tools.pj_dir = str(root)

    print(f"▶ Executing stage: {stage} (via call_llm_with_toolcall_retry)")
    answer = Agent(args).chat(prompt_text, tools)

    # After running, re-check the stage status
    new_stage = _advance_current(root)
    print(f"\n▶ Stage {stage} → {new_stage}")
    print(answer)
    return EXIT_PASS if new_stage != stage else EXIT_PASS


def start_hdl(args: argparse.Namespace) -> int:
    request = " ".join(args.request) if getattr(args, "request", None) else "a new game"
    if not args.dir:
        raise UsageError('bgs start <dir> "<request>"')
    dest = Path(args.dir).resolve()
    slug = dest.name.lower()
    game_id = slug.replace("_", "-").replace(" ", "-") or "game"

    _ensure_dirs(dest)

    # Existing project → report or start a new round
    if (dest / "ga.json").exists():
        if args.again:
            flow = _read_json_opt(dest, "production/flow.json") or {}
            flow["request"] = request
            _write_json(dest, "production/flow.json", flow)
            print(f"started a second round for {game_id}")
            return EXIT_PASS
        print(f"existing project: current step {_stage_status(dest)}")
        return EXIT_PASS

    # Write the placeholder game and the flow state
    (dest / "game" / "index.html").write_text(
        "<!DOCTYPE html><html><head><title>Fox Bakery</title>"
        "<body><p>Game under construction. Edit this file or run bgs next --run.</p>",
        encoding="utf-8", )
    (dest / "ga.json").write_text(json.dumps({
        "id": game_id, "title": dest.name.title(), "version": "0.1.0",
        "entry": "game/index.html",
    }, indent=2), encoding="utf-8")
    _write_json(dest, "production/flow.json", {
        "version": FLOW_VERSION, "request": request, "lang": args.lang or "en",
        "created": datetime.now().isoformat(), "mode": "guided", "round": 0,
        "current": "ask",
    })
    _write_json(dest, "requirements.json", {
        "version": 1, "frozen": False, "userWords": request, "requirements": [],
    })
    _write_json(dest, "design/kickoff.json", {
        "question": "What is the learning goal and core mechanic? Describe in one sentence.",
        "answer": "", "chosen": {}, "assumed": [], "optionMap": [],
    })

    # Optional reference design brief
    if args.reference:
        ref = Path(args.reference).expanduser()
        if not ref.is_file():
            raise UsageError(f"reference file not found: {args.reference}")
        from ..agent import Agent
        brief = Agent(args).design_brief(request, ref.read_text(encoding="utf-8", errors="replace")[:64000])
        (dest / "design" / "llm-design.md").write_text(
            f"# LLM design brief\n\n**Request:** {request}\n\n**Reference:** {ref.name}\n\n{brief}\n",
            encoding="utf-8",
        )
        print(f"✓ design brief written to {dest / 'design' / 'llm-design.md'}")

    print(f"✓ started {args.dir}")
    print(f"request: {request}")
    print(f"next: bgs next {args.dir}" + (" --run" if not args.reference else ""))
    return EXIT_PASS


def next_hdl(args: argparse.Namespace) -> int:
    root = Path(args.dir).resolve()
    if not _flow_path(root).is_file():
        raise UsageError(f"not a bgs start project (missing production/flow.json): {root}")

    if args.delivered is not None:
        flow = _read_json_opt(root, "production/flow.json") or {}
        flow["delivered"] = args.delivered
        _write_json(root, "production/flow.json", flow)
        print(f"delivery recorded: {args.delivered}")
        return EXIT_PASS

    if getattr(args, "run", False):
        return _run_stage(args)

    stage = _stage_status(root)
    hints = {
        "ask": "answer the kickoff questions in design/kickoff.json, then run bgs next <dir> --run",
        "concept": "write design/concept-scores.json, then run bgs next <dir> --run",
        "pick": "write design/concept-pick.json, then run bgs next <dir> --run",
        "art": "run bgs art bible <dir> --draft, then bgs next <dir> --run",
        "template": "run bgs init <dir> --adopt --template <name> --pack <look>, then bgs next <dir> --run",
        "style": "run bgs art prompt <dir> keyart && bgs art gen <dir> --as keyart, then bgs next <dir> --run",
        "slice": "build the playable game/index.html, then bgs next <dir> --run",
        "verify": "run bgs verify <dir>, then bgs next <dir> --run",
        "deliver": "run bgs pack <dir> && bgs publish <dir>",
        "unknown": "this directory is not a project; run bgs start <dir> \"<request>\" first",
    }
    if args.json:
        print(json.dumps({"current": stage, "hint": hints.get(stage, "hand over")}, indent=2))
    else:
        print(f"current step: {stage}\nnext: {hints.get(stage, 'hand over')}")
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
    p.add_argument("--run", action="store_true", help="运行下一阶段（调用大模型+工具）")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=next_hdl)