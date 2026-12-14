"""The check-and-review command family.

Functional in pure Python: ``spec-check``, ``build-id``, ``playtest-summary``,
``blind-pack``/``blind-import``, ``trust list``, and ``content check``.
The browser-driven actions (``validate``, ``playtest``, ``checkpoint``,
``shots``, ``record``, ``judge``, ``replay``, ``edit``, ``export``,
``showcase``) are reported as gated.
"""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

from ..runtime import gate_report, load_package, require_browser
from ..util import (
    EXIT_FAIL,
    EXIT_PASS,
    UsageError,
    now_iso,
    read_json_optional,
    safe_mkdir,
    write_json,
)


def _gate(args: argparse.Namespace, cmd: str, detail: str = "") -> int:
    gate = require_browser()
    report = gate_report(gate, cmd, detail=detail)
    print(json.dumps(report, indent=2) if getattr(args, "json", False)
          else f"{cmd}: {report['summary']} ({report['details']['reason']})")
    return EXIT_FAIL


def spec_check(args: argparse.Namespace) -> int:
    pkg = load_package(Path(args.dir).resolve())
    req = read_json_optional(pkg.root / "requirements.json")
    problems: list[str] = []
    if req is None:
        problems.append("requirements.json is missing")
    else:
        rows = req.get("requirements") if isinstance(req, dict) else None
        if not isinstance(rows, list) or not rows:
            problems.append("requirements.json has no requirements array")
        else:
            seen = set()
            for i, r in enumerate(rows):
                rid = r.get("id") if isinstance(r, dict) else None
                if not rid:
                    problems.append(f"requirements[{i}]: missing id")
                elif rid in seen:
                    problems.append(f"duplicate requirement id {rid}")
                else:
                    seen.add(rid)
    if args.json:
        print(json.dumps({"ok": not problems, "lint": problems}, indent=2))
    else:
        print("\n".join(f"✗ {p}" for p in problems) or "✓ contract is well formed")
    return EXIT_PASS if not problems else EXIT_FAIL


def build_id(args: argparse.Namespace) -> int:
    from ..runtime import playable_identity
    pkg = load_package(Path(args.dir).resolve())
    print(json.dumps(playable_identity(pkg.root, pkg.manifest), indent=2))
    return EXIT_PASS


def playtest_summary(args: argparse.Namespace) -> int:
    session = read_json_optional(Path(args.session).resolve())
    if session is None:
        raise UsageError(f"could not read playtest session: {args.session}")
    events = session.get("events", []) if isinstance(session, dict) else []
    summary = {
        "events": len(events),
        "firstAction": next((e.get("action") for e in events if e.get("kind") == "action"), None),
        "ended": any(e.get("kind") == "terminate" for e in events),
    }
    print(json.dumps(summary, indent=2) if args.json else json.dumps(summary))
    return EXIT_PASS


def blind_pack(args: argparse.Namespace) -> int:
    pkg = load_package(Path(args.dir).resolve())
    out = Path(args.out or pkg.root / "qa" / "blind-pack").resolve()
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(pkg.root, out, ignore=shutil.ignore_patterns(".git", "qa"))
    write_json(out / "blind.json", {"game": pkg.manifest["id"], "packedAt": now_iso()})
    print(f"blind pack → {out}")
    return EXIT_PASS


def blind_import(args: argparse.Namespace) -> int:
    pkg = load_package(Path(args.dir).resolve())
    pack = Path(args.pack).resolve()
    verdict = read_json_optional(pack / "blind.json")
    if verdict is None:
        raise UsageError(f"{pack} is not a blind pack")
    print(f"imported: verdict {verdict.get('game')} → {pkg.root / 'qa' / 'blind-import.json'}")
    write_json(pkg.root / "qa" / "blind-import.json", verdict)
    return EXIT_PASS


def trust(args: argparse.Namespace) -> int:
    pkg = load_package(Path(args.dir).resolve())
    approvals = read_json_optional(pkg.root / "qa" / "trusted-policies.json") or {"policies": []}
    if args.revoke:
        approvals["policies"] = [p for p in approvals["policies"] if p.get("policy") != args.policy]
        write_json(pkg.root / "qa" / "trusted-policies.json", approvals)
        print(f"revoked {args.policy}")
    elif args.list:
        print(json.dumps(approvals, indent=2))
    else:
        print(json.dumps(approvals, indent=2))
    return EXIT_PASS


def content_check(args: argparse.Namespace) -> int:
    pkg = load_package(Path(args.dir).resolve())
    levels = read_json_optional(pkg.root / "design" / "levels.json")
    problems: list[str] = []
    if levels is None:
        problems.append("design/levels.json is missing")
    elif not levels.get("structure"):
        problems.append("levels.json has no structure block")
    report = {"ok": not problems, "scope": "authored levels", "problems": problems}
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        for p in problems:
            print(f"FAIL {p}")
        if not problems:
            print("PASS design/levels.json")
    return EXIT_PASS if report["ok"] else EXIT_FAIL


def _simple(cmd: str, detail: str = ""):
    def hdl(args: argparse.Namespace) -> int:
        if not getattr(args, "dir", None):
            raise UsageError(f"bgs {cmd} <dir>")
        return _gate(args, cmd, detail)
    return hdl


def _judge(args: argparse.Namespace) -> int:
    """Score a build's stills via the vision model (real call)."""
    pkg = load_package(Path(args.dir).resolve())
    images = list(getattr(args, "image", None) or [])
    if not images:
        images = [str(s) for s in sorted((pkg.root / "qa" / "shots").glob("*.png"))]
    if not images:
        raise UsageError("bgs judge <dir> --image <still.png> ... (or run `bgs shots` first)")
    prompt = (getattr(args, "prompt", None) or "").strip()
    raws = []
    for p in images:
        blob = Path(p).read_bytes()
        if blob:
            raws.append(blob)
    if not raws:
        raise UsageError("no non-empty stills to judge")
    from ..agent import Agent
    model = getattr(args, "vmodel", None) or getattr(args, "model", None)
    verdict = Agent(args).judge(raws, prompt or None)
    out = pkg.root / "qa" / "visual-judge.txt"
    safe_mkdir(out.parent)
    out.write_text(verdict + "\n", encoding="utf-8")
    print(json.dumps({"model": model, "verdict": verdict, "report": str(out)}, indent=2)
          if args.json else verdict)
    return EXIT_PASS


def reg_subparser(subparsers: argparse._SubParsersAction) -> None:
    spec = subparsers.add_parser("spec-check", help="Check the requirements contract.")
    spec.add_argument("dir"); spec.add_argument("--lint", action="store_true"); spec.add_argument("--json", action="store_true")
    spec.set_defaults(func=spec_check)

    bid = subparsers.add_parser("build-id", help="Print playable identity for an evidence record.")
    bid.add_argument("dir"); bid.add_argument("--json", action="store_true")
    bid.set_defaults(func=build_id)

    psum = subparsers.add_parser("playtest-summary", help="Summarize a first-play diagnostic session.")
    psum.add_argument("session"); psum.add_argument("--json", action="store_true")
    psum.set_defaults(func=playtest_summary)

    bp = subparsers.add_parser("blind-pack", help="Prepare an isolated normal-play review.")
    bp.add_argument("dir"); bp.add_argument("--out"); bp.set_defaults(func=blind_pack)

    bi = subparsers.add_parser("blind-import", help="Import the bound playtest and screenshots.")
    bi.add_argument("pack"); bi.add_argument("dir"); bi.set_defaults(func=blind_import)

    tr = subparsers.add_parser("trust", help="Approve reviewed local policies for verification.")
    tr.add_argument("dir"); tr.add_argument("--policy"); tr.add_argument("--list", action="store_true")
    tr.add_argument("--revoke", action="store_true"); tr.add_argument("--json", action="store_true")
    tr.set_defaults(func=trust)

    content = subparsers.add_parser("content", help="Validate authored levels and content packs.")
    content.add_argument("sub", nargs="?", default="check", choices=["check"])
    content.add_argument("dir"); content.add_argument("--json", action="store_true")
    content.set_defaults(func=content_check)

    jg = subparsers.add_parser("judge", help="Score a build's stills vs a question via OpenAIClient (real call).")
    jg.add_argument("dir"); jg.add_argument("--image", action="append")
    jg.add_argument("--prompt"); jg.add_argument("--json", action="store_true")
    jg.set_defaults(func=_judge)

    for cmd in ("validate", "playtest", "checkpoint", "shots", "record", "replay", "export", "showcase", "edit"):
        p = subparsers.add_parser(cmd, help=f"Browser-gated action: {cmd}.")
        p.add_argument("dir", nargs="?")
        p.add_argument("extra", nargs="?", help="second positional (e.g. checkpoint target, replay file)")
        for flag in ("only", "json", "details", "opening", "art", "round", "seed", "outcome", "lang", "format", "out", "level", "preview", "target", "greybox"):
            p.add_argument(f"--{flag}")
        p.set_defaults(func=_simple(cmd, f"bgs {cmd} needs the package's browser"))
