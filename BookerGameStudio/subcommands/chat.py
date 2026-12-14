"""``bgs chat`` — an open LLM tool-calling loop via ``OpenAIClient`` (pattern b).

Runs ``OpenAIClient.call_llm_with_toolcall_retry`` with a :class:`ToolsMixin`
tool set (print / read file / list files / finish), so the model can inspect
and report on the current project. Model/key/sampling come from the global LLM
arguments (``-m``/``-k``/``-H``/``-tm`` …); the tool loop retries are real calls.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from ..util import EXIT_FAIL, EXIT_PASS, UsageError


def chat_hdl(args: argparse.Namespace) -> int:
    from ..agent import Agent
    from ..openai import ToolsMixin
    prompt = " ".join(getattr(args, "prompt", None) or []).strip()
    if not prompt:
        raise UsageError('bgs chat "<request>" [--dir DIR] [--json]')
    tools = ToolsMixin()
    tools.pj_dir = str(Path(args.dir).resolve()) if args.dir else "."
    answer = Agent(args).chat(prompt, tools)
    print(json.dumps({"project": tools.pj_dir, "answer": answer}, indent=2)
          if args.json else answer)
    return EXIT_PASS


def reg_subparser(subparsers: argparse._SubParsersAction) -> None:
    parser = subparsers.add_parser(
        "chat", help="经 OpenAIClient 运行开放式工具调用循环（真实调用）")
    parser.add_argument("prompt", nargs="*", help="请求内容（自然语言）")
    parser.add_argument("--dir", help="工具作用的项目目录（默认当前目录）")
    parser.add_argument("--json", action="store_true", help="机器可读输出")
    parser.set_defaults(func=chat_hdl)
