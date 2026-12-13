"""``ga version`` — print the ga version."""

from __future__ import annotations

import argparse

from .. import __version__


def version_hdl(args: argparse.Namespace) -> int:
    print(f"ga {__version__}")
    return 0


def reg_subparser(subparsers: argparse._SubParsersAction) -> None:
    parser = subparsers.add_parser(
        "version", help="Print the ga version.",
        description="Print the ga version and harness path.")
    parser.set_defaults(func=version_hdl)
