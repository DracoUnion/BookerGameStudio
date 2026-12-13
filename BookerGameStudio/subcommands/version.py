"""``bgs version`` — print the bgs version."""

from __future__ import annotations

import argparse

from .. import __version__


def version_hdl(args: argparse.Namespace) -> int:
    print(f"bgs {__version__}")
    return 0


def reg_subparser(subparsers: argparse._SubParsersAction) -> None:
    parser = subparsers.add_parser(
        "version", help="Print the bgs version.",
        description="Print the bgs version and harness path.")
    parser.set_defaults(func=version_hdl)
