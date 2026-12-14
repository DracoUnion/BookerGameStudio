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
        "chat", help="Run an open LLM tool-calling loop via OpenAIClient (real call).")
    parser.add_argument("prompt", nargs="*", help="the request, in words")
    parser.add_argument("--dir", help="project directory the tools act on (default cwd)")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.set_defaults(func=chat_hdl)
