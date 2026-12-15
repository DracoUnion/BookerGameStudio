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
    "env": "以 JSON Lines 或环回 HTTP 伺服环境。",
    "arena": "在固定种子或指定 split 上评估策略。",
    "window": "找出成功率落在 20–80%% 区间的任务。",
    "evolve": "用不相交的训练集与选择集修订策略。",
    "wrap": "探测现有浏览器游戏，或为智能体做适配。",
}

_AGENT_FLAG_HELP = {
    "policies": "策略（逗号分隔）",
    "seeds": "种子（逗号分隔）",
    "n": "每个策略的运行次数",
    "split": "数据划分名（train/val/test）",
    "scenario": "场景名",
    "difficulty": "难度档",
    "out": "输出文件路径",
    "http": "HTTP 端口（0 为自动挑选）",
    "champion": "优胜策略",
    "reviser": "修订器",
    "generations": "世代数",
    "adapter": "适配器文件",
    "probe": "仅探测、不启动",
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
        p.add_argument("dir", help="游戏包目录")
        for flag, help_text in _AGENT_FLAG_HELP.items():
            p.add_argument(f"--{flag}", help=help_text)
        p.add_argument("--json", action="store_true", help="机器可读输出")
        p.set_defaults(func=agents_hdl(cmd))
    p = subparsers.add_parser("runcard", help="导出行卡与评测证据")
    p.add_argument("dir", nargs="?", help="游戏包目录")
    p.add_argument("--out", help="输出文件路径"); p.add_argument("--policies", help="策略（逗号分隔）"); p.add_argument("--seeds", help="种子（逗号分隔）")
    p.add_argument("--capability", help="能力描述"); p.add_argument("--json", action="store_true", help="机器可读输出")
    p.set_defaults(func=agents_hdl("runcard"))
