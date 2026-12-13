"""``bgs where`` — print the installed harness directory."""

from __future__ import annotations

import argparse

from .. import HARNESS_DIR


def where_hdl(args: argparse.Namespace) -> int:
    print(HARNESS_DIR)
    return 0


def reg_subparser(subparsers: argparse._SubParsersAction) -> None:
    parser = subparsers.add_parser(
        "where", help="Print the installed harness directory.",
        description="Print the installed harness directory.")
    parser.set_defaults(func=where_hdl)
