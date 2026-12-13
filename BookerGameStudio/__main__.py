"""bgs / game-studio — the only entry point (``python -m BookerGameStudio`` or
the ``bgs`` / ``game-studio`` console scripts).

Mirrors the reference architecture: build the top-level parser, walk the
subcommand modules calling each module's ``reg_subparser(subparsers)``, then
dispatch to ``args.func(args)``.

Exit codes: 0 pass · 1 a check failed / NOT_RUN · 2 usage or setup error.
"""

from __future__ import annotations

import argparse
import sys

from . import __version__
from .command_meta import render_help
from .subcommands import register_all
from .util import EXIT_USAGE, UsageError


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bgs",
        description="bgs: the Game-Anything gate CLI (Python port).",
        epilog=render_help(all=False),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"bgs {__version__}")
    subparsers = parser.add_subparsers(dest="command")
    register_all(subparsers)
    help_parser = subparsers.add_parser("help", help="Show commands and usage.")
    help_parser.add_argument("--all", action="store_true")

    def _help_hdl(a: argparse.Namespace) -> int:
        print(render_help(a.all))
        return 0

    help_parser.set_defaults(func=_help_hdl)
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
    try:
        return int(func(args))
    except UsageError as error:
        print(f"bgs: {error}", file=sys.stderr)
        return EXIT_USAGE


if __name__ == "__main__":
    sys.exit(main())
