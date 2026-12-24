"""bgs / game-studio — the only entry point (``python -m BookerGameStudio`` or
the ``bgs`` / ``game-studio`` console scripts).

Mirrors the reference architecture: build the top-level parser, walk the
subcommand modules calling each module's ``reg_subparser(subparsers)``, then
dispatch to ``args.func(args)``.

Exit codes: 0 pass · 1 a check failed / NOT_RUN · 2 usage or setup error.
"""

from __future__ import annotations

import argparse
import os
import sys

from . import __version__
from .command_meta import render_help
from .subcommands import register_all
from .util import EXIT_USAGE, UsageError


def setup_debug_logging(args: argparse.Namespace) -> None:
    """若 ``args.debug``（``-D/--debug``）开启，把所有 BookerGameStudio 子模块的
    logger 都提到 DEBUG 级别，并在根日志器上挂一个 stderr 处理器，以便
    调试输出实际可见。每个子命令 handler 通过 main() 的分发点统一生效。
    """
    if not getattr(args, "debug", False):
        return

    import logging

    root = logging.getLogger()
    root.setLevel(logging.DEBUG)
    if not any(isinstance(h, logging.StreamHandler) for h in root.handlers):
        handler = logging.StreamHandler(sys.stderr)
        handler.setLevel(logging.DEBUG)
        handler.setFormatter(logging.Formatter("%(name)s:%(levelname)s: %(message)s"))
        root.addHandler(handler)

    prefix = "BookerGameStudio."
    for name, logger in logging.Logger.manager.loggerDict.items():
        if isinstance(logger, logging.Logger) and name.startswith(prefix):
            logger.setLevel(logging.DEBUG)
    logging.getLogger("BookerGameStudio").setLevel(logging.DEBUG)


def _add_global_llm_args(parser: argparse.ArgumentParser) -> None:
    """Global LLM arguments, aligned with BookerMarkdownTool's ``__main__``.

    These feed ``OpenAIClient.from_args`` / ``ask_chatgpt_retry`` and are read
    before the subcommand token, exactly like the reference tool.
    """
    openai_key = os.environ.get("OPENAI_API_KEY")
    openai_url = os.environ.get("OPENAI_BASE_URL")
    openai_model = os.environ.get("OPENAI_CHAT_MODEL", "gpt-3.5-turbo")
    openai_vmodel = os.environ.get("OPENAI_VIS_MODEL", "")
    tti_key = os.environ.get("TTI_API_KEY")
    tti_url = os.environ.get("TTI_BASE_URL")
    tti_model = os.environ.get("TTI_MODEL", "")
    tti_type = os.environ.get("TTI_API_TYPE", "openai")
    ttv_type = os.environ.get('TTV_API_TYPE', 'seedance')

    parser.add_argument("-v", "--version", action="version", version=f"bgs {__version__}")
    parser.add_argument("-om", "--oai-model", default=openai_model, help="模型名称")
    parser.add_argument("-ok", "--oai-key", default=openai_key, help="OpenAI API 密钥")
    parser.add_argument("-r", "--retry", type=int, default=1_000_000, help="重试次数")
    parser.add_argument("-tm", "--temp", type=float, default=1, help="温度")
    parser.add_argument("-tp", "--top-p", type=float, help="top-p")
    parser.add_argument("-fp", "--frequency-penalty", type=float, help="频率惩罚")
    parser.add_argument("-pp", "--presence-penalty", type=float, help="存在惩罚")
    parser.add_argument("-mt", "--max-tokens", type=int, default=None, help="最大 token 数")
    parser.add_argument("-oh", "--oai-host", default=openai_url, help="API 基础地址（覆盖 OPENAI_BASE_URL）")
    parser.add_argument("--emb", default=os.environ.get("EMB_MODEL_PATH", "moka-ai/m3e-base"),
                        help="嵌入模型路径")
    parser.add_argument("-ov", "--oai-vmodel", default=openai_vmodel, help="视觉模型名")
    parser.add_argument("-ik", "--tti-key", default=tti_key, help="文生图 API 密钥")
    parser.add_argument("-ih", "--tti-host", default=tti_url, help="文生图 API 地址")
    parser.add_argument("-im", "--tti-model", default=tti_model, help="文生图模型名")
    parser.add_argument("-ip", "--tti-type", default=tti_type,
                       help="文生图/图生图后端：seedance（方舟 Seedream）、minimax（MiniMax H3-Image）或 openai（默认；默认取环境变量 TTI_API_TYPE）")

    parser.add_argument('-vp', '--ttv-type', default=ttv_type,
                        help='图生视频后端：minimax（MiniMax H3 原生）或 seedance（Ark 兼容，默认；默认取环境变量 TTV_API_TYPE）')
    parser.add_argument("-ua", "--user-agent", default="claude-cli/2.1.41 (external, cli)",
                        help="HTTP User-Agent 请求头")
    parser.add_argument("-ST", "--no-stream", action="store_true", help="关闭流式输出")
    parser.add_argument("-eb", "--extra-body", help="额外请求体（JSON 字符串）")
    parser.add_argument("-ct", "--conn-timeout", type=int, default=60, help="连接超时（秒）")
    parser.add_argument("-rt", "--read-timeout", type=int, default=120, help="读取超时（秒）")
    parser.add_argument("-rr", "--repetition-regex", default="", help="复读检测正则")
    parser.add_argument("-TN", "--no-think", action="store_true", help="关闭思考模式")
    parser.add_argument("-D", "--debug", action="store_true", help="调试模式")


def _add_global_seedance_args(parser: argparse.ArgumentParser) -> None:
    """Global Seedance arguments, aligned with BookerAutoVideo's ``__main__``.

    Feed ``seedance.create_client_from_args`` for the image-to-video calls.
    ``--poll-timeout`` backs ``args.poll_timeout``.
    """
    seed_key = os.environ.get("TTV_API_KEY")
    seed_url = os.environ.get("TTV_BASE_URL")
    seed_model = os.environ.get("TTV_MODEL", "")
    parser.add_argument("-vk", "--ttv-key", default=seed_key,
                        help="Seedance API 密钥（环境变量 SEEDANCE_API_KEY）")
    parser.add_argument("-vh", "--ttv-host", default=seed_url,
                        help="Seedance API 地址（环境变量 SEEDANCE_BASE_URL）")
    parser.add_argument("-vm", "--ttv-model", default=seed_model,
                        help="图生视频模型名（环境变量 SEEDANCE_MODEL）")
    parser.add_argument("--poll-timeout", type=int, default=600,
                        help="Seedance 轮询总超时（秒）")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bgs",
        description="bgs: the Game-Anything gate CLI (Python port).",
        epilog=render_help(all=False),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        add_help=False,  # Disable default --help to avoid conflict
    )
    _add_global_llm_args(parser)
    _add_global_seedance_args(parser)
    subparsers = parser.add_subparsers(dest="command")
    register_all(subparsers)
    # Use "help_cmd" instead of "help" to avoid conflict with --help
    help_parser = subparsers.add_parser("help_cmd", help="显示命令与用法")
    help_parser.add_argument("--all", action="store_true")

    def _help_hdl(a: argparse.Namespace) -> int:
        print(render_help(a.all))
        return 0

    help_parser.set_defaults(func=_help_hdl)

    # Add explicit --help flag to the main parser
    parser.add_argument("-h", "--help", action="help", help="显示帮助信息")
    return parser


def main(argv: list[str] | None = None) -> int:
    # The CLI prints ✓/✗/· status glyphs; force UTF-8 so Windows GBK consoles
    # don't raise UnicodeEncodeError (best-effort, older runtimes skip it).
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure:
            try:
                reconfigure(encoding="utf-8")
            except (ValueError, OSError):
                pass

    argv = argv if argv is not None else sys.argv[1:]
    parser = build_parser()
    args = parser.parse_args(argv)

    func = getattr(args, "func", None)
    if func is None:
        print(render_help(False))
        return EXIT_USAGE

    # 若开启 --debug，所有子命令 handler 进入前先把子模块 logger 调至 DEBUG。
    setup_debug_logging(args)

    try:
        return int(func(args))
    except UsageError as error:
        print(f"bgs: {error}", file=sys.stderr)
        return EXIT_USAGE


if __name__ == "__main__":
    sys.exit(main())
