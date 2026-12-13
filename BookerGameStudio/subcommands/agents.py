"""Agent-environment and training commands.

``env``, ``arena``, ``window``, ``evolve`` and ``wrap`` drive the headless
game rules and policy runners that live in the original Node harness, so they
are gated: the CLI reports the exact dependency instead of pretending a
simulation ran. ``runcard`` still exports a skeleton card from ``ga.json``.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from ..runtime import gate_report, load_package, require_agents
from ..util import EXIT_FAIL, EXIT_PASS, UsageError, write_json

_AGENT_CMDS = {
    "env": "Serve the environment over JSON Lines or loopback HTTP.",
    "arena": "Evaluate policies on fixed seeds or a named split.",
    "window": "Find tasks within the 20–80% success window.",
    "evolve": "Revise policies against disjoint training and selection tasks.",
    "wrap": "Probe an existing browser game or adapt it for agents.",
}


def _gated(cmd: str, dir_arg: str | None, json_out: bool) -> int:
    gate = require_agents()
    report = gate_report(gate, cmd,
                         detail=f"bgs {cmd} needs Node.js and the headless game rules in the original harness")
    print(json.dumps(report, indent=2) if json_out else f"{cmd}: {report['summary']} ({report['details']['reason']})")
    return EXIT_FAIL


def _runcard(args: argparse.Namespace) -> int:
    if not args.dir:
        raise UsageError("bgs runcard [dir] [--out <file>]")
    pkg = load_package(Path(args.dir).resolve())
    m = pkg.manifest
    card = {
        "id": m["id"], "title": m.get("title"), "version": m.get("version"),
        "capability": m.get("playerCapability"),
        "environment": m.get("env", {}),
        "splits": m.get("env", {}).get("splits", []),
        "policies": list(getattr(args, "policies", None) or ["random", "greedy"]),
        "note": "skeleton card: run bgs arena in the Node harness to fill in results",
    }
    out = Path(args.out or pkg.root / "env-card.md").resolve()
    write_json(out, card)
    print(f"wrote {out}")
    return EXIT_PASS


def agents_hdl(cmd: str):
    """Return the handler bound to one agent command."""

    def hdl(args: argparse.Namespace) -> int:
        json_out = getattr(args, "json", False)
        if cmd == "runcard":
            return _runcard(args)
        return _gated(cmd, getattr(args, "dir", None), json_out)

    hdl.__name__ = f"{cmd}_hdl"
    return hdl


def reg_subparser(subparsers: argparse._SubParsersAction) -> None:
    for cmd in ("env", "arena", "window", "evolve", "wrap"):
        p = subparsers.add_parser(cmd, help=_AGENT_CMDS[cmd])
        p.add_argument("dir", help="the game package directory")
        for flag in ("policies", "seeds", "n", "split", "scenario", "difficulty",
                     "out", "http", "champion", "reviser", "generations", "adapter", "probe"):
            p.add_argument(f"--{flag}")
        p.add_argument("--json", action="store_true")
        p.set_defaults(func=agents_hdl(cmd))
    p = subparsers.add_parser("runcard", help="Export the run card and evaluation evidence.")
    p.add_argument("dir", nargs="?", help="the game package directory")
    p.add_argument("--out"); p.add_argument("--policies"); p.add_argument("--seeds")
    p.add_argument("--capability"); p.add_argument("--json", action="store_true")
    p.set_defaults(func=agents_hdl("runcard"))
