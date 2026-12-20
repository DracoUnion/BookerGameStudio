"""``bgs start`` / ``bgs next`` / ``bgs auto`` — the guided game-making lifecycle.

``start`` turns a one-line request into a project scaffold plus a production
flow record mirroring the original Game-Anything 9-stage workflow.
``next`` reports which step the project is on; ``--run`` actually executes it
via the Agent with ``call_llm_with_toolcall_retry`` + all available tools.
``auto`` runs the full pipeline end-to-end.
"""

from __future__ import annotations

import argparse
import json
import os
from datetime import datetime
from pathlib import Path

from .init import build_scaffold
from .art import _art_bible, _art_gen, _art_make
from .assets import _assets_gen
from .verify import verify_hdl
from .. import agent as agent_mod
from .. import pmt
from ..runtime import load_package
from ..util import (
    EXIT_FAIL, EXIT_PASS, UsageError, write_json, read_json_optional,
    safe_mkdir, render as render_prompt,
)
from .pack_publish_hub_mod import pack_hdl, publish_hdl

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
    # Check for a non-default index.html (means build happened)
    idx = root / "game" / "index.html"
    if idx.is_file() and "Fox Bakery" not in idx.read_text(encoding="utf-8"):
        return "slice"
    if (root / "qa" / "verification.json").is_file() \
            and (_read_json_opt(root, "qa/verification.json") or {}).get("status") == "PASS":
        return "verify"
    if (root / "qa" / "delivery.json").is_file():
        return "deliver"
    return "template"


def _find_flow_projects(start: Path, depth: int = 4):
    """Walk up *depth* levels from *start* and find game projects."""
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


# ── Public command handlers ────────────────────────────────────────────

def start_hdl(args: argparse.Namespace) -> int:
    request = " ".join(args.request) if getattr(args, "request", None) else "a new game"
    if not args.dir:
        raise UsageError('bgs start <dir> "<request>"')
    dest = Path(args.dir).resolve()
    slug = dest.name.lower()
    game_id = slug.replace("_", "-").replace(" ", "-") or "game"

    _ensure_dirs(dest)

    # Existing project → report current step, or start a new round via --again
    if (dest / "ga.json").exists():
        if args.again:
            flow = _read_json_opt(dest, "production/flow.json") or {}
            flow["request"] = request
            _write_json(dest, "production/flow.json", flow)
            print(f"started a second round for {game_id}")
            return EXIT_PASS
        print(f"existing project: current step {_stage_status(dest)}")
        return EXIT_PASS

    # Check for duplicate topic
    for p in _find_flow_projects(dest):
        fp = p / "production" / "flow.json"
        try:
            flow = json.loads(fp.read_text(encoding="utf-8"))
            if _same_topic(flow.get("request", ""), request):
                print(f"a game on this topic was already started in {p}: run bgs next {p}")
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
    (sub_dir / "index.html").write_text(
        "<!DOCTYPE html><html><head><title>Game</title>"
        "<body><p>Game under construction. Edit this file or run bgs next --run.</p>",
        encoding="utf-8",
    )
    (dest / "ga.json").write_text(json.dumps({
        "id": game_id, "title": dest.name.title(), "version": "0.1.0",
        "entry": "game/index.html",
    }, indent=2), encoding="utf-8")

    # Initialize flow
    _write_json(dest, "production/flow.json", {
        "version": FLOW_VERSION,
        "request": request,
        "lang": args.lang or "en",
        "created": datetime.now().isoformat(),
        "mode": "guided",
        "round": 0,
        "current": "ask",
    })
    _write_json(dest, "requirements.json", _initial_requirements(request))
    _write_json(dest, "design/kickoff.json", _initial_kickoff(request))

    # Handle reference material if provided
    if args.reference:
        ref_path = Path(args.reference).expanduser()
        if not ref_path.is_file():
            raise UsageError(f"reference file not found: {args.reference}")
        ref_text = ref_path.read_text(encoding="utf-8", errors="replace")[:64000]
        from ..agent import Agent
        brief = Agent(args).design_brief(request, ref_text)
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
        "revise": "revise with feedback (bgs build-id " + str(root) + " to identify the build)",
        "verify": "run bgs verify <dir>, then bgs next <dir> --run",
        "deliver": "run bgs pack <dir> && bgs publish <dir>",
        "unknown": "this directory is not a project; run bgs start <dir> \"<request>\" first",
    }
    if args.json:
        print(json.dumps({"current": stage, "hint": hints.get(stage, "hand over")}, indent=2))
    else:
        print(f"current step: {stage}\nnext: {hints.get(stage, 'hand over')}")
    return EXIT_PASS


def _run_stage(args: argparse.Namespace) -> int:
    """Execute the current stage using Agent.chat() + call_llm_with_toolcall_retry."""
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
            f"Run: bgs init <dir> --adopt --template <name> --pack <look>\n"
            f"Pick a template that fits: {request}\n\n"
            f"After adopting, the game/index.html must contain the real game."
        ),
        "style": (
            f"Generate key art for this game.\n\n"
            f"Run: bgs art prompt <dir> keyart\n"
            f"Then: bgs art gen <dir> --as keyart\n"
            f"Based on the design: {request}"
        ),
        "slice": (
            f"Build or finish the playable game slice.\n\n"
            f"The game/index.html should be a complete, playable game. "
            f"Request: {request}\n\n"
            f"Read design/concept-scores.json and design/art-bible.json for the design."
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
    agent = agent_mod.Agent(args)
    answer = agent.chat(prompt_text, tools)

    # After running, re-check the stage status
    new_stage = _stage_status(root)
    print(f"\n▶ Stage {stage} → {new_stage}")
    print(answer)
    return EXIT_PASS


def _auto_hdl(args: argparse.Namespace) -> int:
    """Run the complete game creation pipeline automatically from start to deliver."""
    from ..agent import Agent
    from ..openai import ToolsMixin
    from ..subcommands.init import build_scaffold
    from ..subcommands.art import _art_bible, _art_gen, _art_make
    from ..subcommands.assets import _assets_gen
    from ..subcommands.verify import verify_hdl
    from ..subcommands.pack_publish_hub_mod import pack_hdl, publish_hdl

    # Parse arguments
    request = " ".join(args.request) if getattr(args, "request", None) else "a new game"
    if not args.dir:
        raise UsageError('bgs auto <dir> "<request>"')
    dest = Path(args.dir).resolve()
    slug = dest.name.lower()
    game_id = slug.replace("_", "-").replace(" ", "-") or "game"

    # Check if project already exists
    if (dest / "ga.json").exists():
        if args.again:
            flow = _read_json_opt(dest, "production/flow.json") or {}
            flow["request"] = request
            flow["current"] = "ask"
            _write_json(dest, "production/flow.json", flow)
            print(f"started a second round for {game_id}")
        else:
            current_step = _stage_status(dest)
            if current_step == "deliver":
                print(f"game already complete at {dest}")
                return EXIT_PASS
            print(f"existing project: current step {current_step}")
            print(f"continuing from step {current_step}...")
    else:
        # Create project skeleton
        _ensure_dirs(dest)
        sub_dir = dest / "game"
        sub_dir.mkdir(parents=True, exist_ok=True)
        (sub_dir / "index.html").write_text(
            "<!DOCTYPE html><html><head><title>Game</title>"
            "<body><p>Game under construction. Edit this file or run bgs next --run.</p>",
            encoding="utf-8",
        )
        (dest / "ga.json").write_text(json.dumps({
            "id": game_id, "title": dest.name.title(), "version": "0.1.0",
            "entry": "game/index.html",
        }, indent=2), encoding="utf-8")

        # Initialize flow
        _write_json(dest, "production/flow.json", {
            "version": FLOW_VERSION,
            "request": request,
            "lang": args.lang or "en",
            "created": datetime.now().isoformat(),
            "mode": "guided",
            "round": 0,
            "current": "ask",
        })
        _write_json(dest, "requirements.json", _initial_requirements(request))
        _write_json(dest, "design/kickoff.json", _initial_kickoff(request))

    # Handle reference material if provided (only on fresh start)
    if args.reference and not (dest / "design" / "art-bible.json").is_file():
        ref_path = Path(args.reference).expanduser()
        if not ref_path.is_file():
            raise UsageError(f"reference file not found: {args.reference}")
        ref_text = ref_path.read_text(encoding="utf-8", errors="replace")[:64000]
        from ..agent import Agent
        brief = Agent(args).design_brief(request, ref_text)
        out = dest / "design" / "llm-design.md"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(
            f"# LLM design brief\n\n**Request:** {request}\n\n"
            f"**Reference:** {ref_path.name}\n\n{brief}\n",
            encoding="utf-8",
        )
        print(f"✓ design brief written to {out}")

    # Run through all stages (from the project dir so stage helpers that use
    # ``dir="."`` resolve against the project, not the caller's CWD).
    prev_cwd = os.getcwd()
    os.chdir(dest)
    try:
        for stage in STEPS:
            print(f"\n{'='*50}")
            print(f"▶ Stage: {stage}")
            print(f"{'='*50}")
            status = _run_auto_stage(dest, args, stage, request)
            if status != EXIT_PASS:
                print(f"✗ Stage {stage} failed with code {status}")
                return status
            # Update flow.json with current stage
            flow = _read_json_opt(dest, "production/flow.json") or {}
            flow["current"] = stage
            _write_json(dest, "production/flow.json", flow)
    finally:
        os.chdir(prev_cwd)

    print(f"\n✅ Pipeline complete! Game ready at {dest}")
    print(f"Next: bgs pack {args.dir} && bgs publish {args.dir}")
    return EXIT_PASS


def _run_auto_stage(root: Path, args: argparse.Namespace, stage: str, request: str) -> int:
    """Execute a single stage automatically."""
    if stage == "ask":
        return _run_ask_stage(args)
    elif stage == "concept":
        return _run_concept_stage(root, args)
    elif stage == "pick":
        return _run_pick_stage(root, args)
    elif stage == "art":
        return _run_art_stage(root, args)
    elif stage == "template":
        return _run_template_stage(root, args)
    elif stage == "style":
        return _run_style_stage(root, args)
    elif stage == "slice":
        return _run_slice_stage(root, args)
    elif stage == "verify":
        return _run_verify_stage(root, args)
    elif stage == "deliver":
        return _run_deliver_stage(root, args)
    else:
        print(f"Unknown stage: {stage}")
        return 1


def _run_ask_stage(args: argparse.Namespace) -> int:
    """Auto-generate kickoff.json with a reasonable default."""
    dest = Path(args.dir).resolve()

    # Generate a reasonable kickoff based on the request
    flow = _read_json_opt(Path(args.dir).resolve(), "production/flow.json") or {}
    request = flow.get("request", "a game")

    kickoff = {
        "question": "What is the learning goal and core mechanic?",
        "answer": f"Learn {flow.get('request', 'the topic')} through interactive gameplay",
        "chosen": {
            "focus": "educational game",
            "audience": "students",
            "primaryDevice": "desktop",
            "length": "5min",
            "look": "cartoon",
            "musts": ["educational"]
        },
        "assumed": [],
        "optionMap": []
    }
    # Write kickoff.json
    write_json(dest / "design" / "kickoff.json", kickoff)
    print("✓ kickoff.json generated")
    return EXIT_PASS


def _run_concept_stage(root: Path, args: argparse.Namespace) -> int:
    """Generate concept-scores.json with at least 2 passing concepts.

    The Agent writes design/concept-scores.json through its tool_write_file
    tool during the chat loop; we then read and validate the file.
    """
    from ..agent import Agent
    flow = _read_json_opt(root, "production/flow.json") or {}
    request = flow.get("request", "a game")

    prompt = f"""Design 2-3 game concepts for: {request}

Use the tool_write_file tool to write design/concept-scores.json with this format:
{{
  "concepts": [
    {{
      "id": "c001",
      "title": "Concept Title",
      "card": {{
        "role": "player role",
        "decision": "core decision",
        "firstScreenshot": "description",
        "best10s": "first 10 seconds"
      }},
      "scores": [8 integers 0-2],
      "evidence": ["8 quotes"],
      "reviewer": "Auto Designer"
    }}
  ]
}}
At least 2 concepts must pass (total score >= 13, no 0 scores).
Read design/kickoff.json for the chosen focus/audience/look/musts.
"""

    from ..agent import Agent
    from ..openai import ToolsMixin
    try:
        agent = Agent(args)
        tools = ToolsMixin()
        tools.pj_dir = str(root)
        agent.chat(prompt, tools)
        # The agent writes design/concept-scores.json via tool_write_file; validate it.
        scores_path = root / "design" / "concept-scores.json"
        if not scores_path.is_file():
            print("Failed to generate concept: agent did not write design/concept-scores.json")
            return 1
        scores = json.loads(scores_path.read_text(encoding="utf-8"))
        concepts = scores.get("concepts", [])
        if not concepts or len(concepts) < 2:
            print("Failed to generate concept: need at least 2 concepts")
            return 1
        passing = [
            c for c in concepts
            if sum(c.get("scores", [])) >= 13 and all(s != 0 for s in c.get("scores", []))
        ]
        if len(passing) < 2:
            print(f"Failed to generate concept: need at least 2 passing concepts (got {len(passing)})")
            return 1
        print("✓ concept-scores.json generated")
        return EXIT_PASS
    except Exception as e:
        print(f"Failed to generate concept: {e}")
        return 1


def _run_pick_stage(root: Path, args: argparse.Namespace) -> int:
    """Auto-pick the best concept (highest score)."""
    try:
        scores = json.loads((root / "design" / "concept-scores.json").read_text(encoding="utf-8"))
        concepts = scores.get("concepts", [])
        if not concepts:
            raise ValueError("No concepts found")
        # Pick the one with highest total score
        best = max(concepts, key=lambda c: sum(c.get("scores", [])))
        pick = {"concept": best["id"], "answer": best["id"]}
        write_json(root / "design" / "concept-pick.json", pick)
        print(f"✓ Auto-picked concept: {best['id']} ({best['title']})")
        return EXIT_PASS
    except Exception as e:
        print(f"Failed to pick concept: {e}")
        return 1


def _run_art_stage(root: Path, args: argparse.Namespace) -> int:
    """Generate art bible and key art."""
    # Draft art bible
    import sys
    sys.argv = ["bgs", "art", "bible", "--draft"]
    from ..subcommands.art import _art_bible, _art_prompt
    from argparse import Namespace
    if _art_bible(Namespace(**{**vars(args), "dir": ".", "draft": True})) != 0:
        return 1
    # Build the key-art prompt from the drafted bible, then generate the image.
    sys.argv = ["bgs", "art", "prompt", "keyart"]
    if _art_prompt(Namespace(**{**vars(args), "dir": ".", "name": "keyart", "recipe": "keyart"})) != 0:
        return 1
    sys.argv = ["bgs", "art", "gen", "--as", "keyart"]
    from BookerGameStudio.subcommands.art import _art_gen
    if _art_gen(Namespace(**{**vars(args), "dir": ".", "as": "keyart"})) != 0:
        return 1
    return EXIT_PASS


def _run_template_stage(root: Path, args: argparse.Namespace) -> int:
    """Adopt a template."""
    from ..subcommands.init import init_hdl
    from argparse import Namespace
    # Pick a template that fits the game
    return init_hdl(Namespace(**{**vars(args), "dir": ".", "adopt": True, "template": "room-management",
                                 "pack": "cozy-pixel", "id": "game", "title": "Game", "engine": "plain",
                                 "json": True}))


def _run_style_stage(root: Path, args: argparse.Namespace) -> int:
    """Generate key art and style assets."""
    from ..subcommands.art import _art_gen
    from argparse import Namespace
    return _art_gen(Namespace(**{**vars(args), "dir": ".", "as": "keyart", "prompt": "key art for the game", "json": False}))


def _run_slice_stage(root: Path, args: argparse.Namespace) -> int:
    """Build the playable game slice."""
    # For now, just verify the game/index.html has been replaced
    idx = Path("game/index.html")
    if idx.is_file() and "Fox Bakery" not in idx.read_text(encoding="utf-8"):
        print("✓ Game slice appears to be built")
        return EXIT_PASS
    print("Slice stage: game/index.html still needs to be built")
    return 1


def _run_verify_stage(root: Path, args: argparse.Namespace) -> int:
    """Run verification."""
    from ..subcommands.verify import verify_hdl
    from argparse import Namespace
    return verify_hdl(Namespace(**{**vars(args), "dir": ".", "json": False, "only": None, "details": False,
                                 "profile": "default", "level": "reviewed",
                                 "standalone_root": None, "milestone": None,
                                 "firstlook_provider": None, "trusted_package": False,
                                 "evidence_dir": None, "experience_device": None,
                                 "experience_locale": None, "path_shots": False,
                                 "policy_concurrency": 1}))


def _run_deliver_stage(root: Path, args: argparse.Namespace) -> int:
    """Package and publish."""
    from ..subcommands.pack_publish_hub_mod import pack_hdl, publish_hdl
    from argparse import Namespace
    pack_hdl(Namespace(**{**vars(args), "dir": ".", "json": False, "gif": None, "from_": None, "to": None, "seed": None,
                       "lang": None, "size": None, "fps": None, "skip_covers": False,
                       "keyart": False, "no_run": False, "ref": None, "registry_cover": False}))
    publish_hdl(Namespace(**{**vars(args), "dir": ".", "registry": None, "level": "reviewed", "preview": False,
                          "standalone_root": None, "evidence_root": None, "json": False}))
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

    p = subparsers.add_parser("auto", help="全自动从需求到成品游戏")
    p.add_argument("dir")
    p.add_argument("request", nargs="*")
    p.add_argument("--lang")
    p.add_argument("--again", action="store_true")
    p.add_argument("--reference", "-rf", help="参考素材文件")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_auto_hdl)