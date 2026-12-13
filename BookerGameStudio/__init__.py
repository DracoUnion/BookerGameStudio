"""BookerGameStudio / bgs (alias game-studio) — a Python port of the
Game-Anything ``ga`` gate CLI.

Turn any knowledge into a game. Players and AI agents share the same rules,
seeds and rewards.

This package mirrors the command surface of the original Node.js ``ga``
(``harness/cli/ga.mjs`` in HKUDS/Game-Anything) but is written in Python and
organised after the BookerMarkdownTool module architecture:

* :mod:`BookerGameStudio.__main__` is the only entry point. It builds the
  top-level argparse parser, registers every subcommand by calling each
  module's ``reg_subparser(subparsers)``, then dispatches to ``args.func(args)``.
* :mod:`BookerGameStudio.util` holds the generic, command-agnostic helpers.
* :mod:`BookerGameStudio.runtime` holds the Game-Anything-specific shared
  infrastructure (package loading, the local preview server, host roster,
  runtime gates).
* each subcommand is one module under :mod:`BookerGameStudio.subcommands`
  exposing ``reg_subparser(subparsers)`` plus its ``xxx_hdl`` entry functions.

Exit-code contract (same as the original ``ga``):

* ``0`` — the command passed,
* ``1`` — a check failed / a gate reported NOT_RUN,
* ``2`` — usage or setup error.
"""

__version__ = "0.1.1"
__author__ = "wizardforcel"
__license__ = "MIT"

from pathlib import Path

# The installed harness root is the package's parent; used by ``bgs where``.
HARNESS_DIR = Path(__file__).resolve().parent.parent
