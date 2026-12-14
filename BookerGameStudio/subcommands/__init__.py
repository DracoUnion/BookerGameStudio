"""Subcommand modules for ``ga``.

Each module follows the reference project's convention: it exposes
``reg_subparser(subparsers)`` to register its command(s) on the top-level
argparse subparsers and an ``xxx_hdl`` handler reachable through
``args.func``.

``MODULES`` is the ordered list ``__main__`` walks to register everything.
Modules that group nested commands (``assets``, ``art``, ``mod``, ``session``,
``registry``, ``style``, ``content``) register the parent and its children in a
single call, mirroring the original CLI's nested invocations.
"""

from __future__ import annotations

import argparse
from importlib import import_module

MODULES: list[str] = [
    "where", "version", "doctor", "registry", "init", "serve", "flow",
    "verify", "styles", "assets", "art", "agents", "session", "review", "chat",
    "pack_publish_hub_mod",
]


def register_all(subparsers: argparse._SubParsersAction) -> None:
    """Register every subcommand module on *subparsers*."""
    for name in MODULES:
        module = import_module(f"{__package__}.{name}")
        module.reg_subparser(subparsers)
