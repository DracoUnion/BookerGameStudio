"""``bgs serve`` — serve a frozen playable build at a local loopback address."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from ..runtime import load_package, playable_identity, serve
from ..util import EXIT_USAGE, UsageError, read_json_optional


def serve_hdl(args: argparse.Namespace) -> int:
    if not args.dir:
        raise UsageError("bgs serve <dir> | bgs serve --raw <dir>")

    if args.raw:
        root = Path(args.dir).resolve()
        if not root.is_dir():
            raise UsageError(f"directory does not exist: {root}")
        server = serve(root, port=args.port)
        print(server.base)
        print("serving raw (Ctrl+C to stop)")
        try:
            input()
        except (EOFError, KeyboardInterrupt):
            pass
        finally:
            server.close()
        return 0

    pkg = load_package(args.dir)
    entry = pkg.manifest.get("entry", "game/index.html")
    server = serve(pkg.root, port=args.port)
    url = server.base + entry
    info = {"url": url, "access": "private", "localUrl": url,
            "entry": entry, "buildDigest": playable_identity(pkg.root, pkg.manifest)["digest"]}
    if args.lang:
        info["url"] = f"{url}?lang={args.lang}"
    if args.json:
        print(json.dumps(info, indent=2))
    else:
        print(info["url"])
        print(f"This device · {info['localUrl']} (Ctrl+C to stop)")
    try:
        input()
    except (EOFError, KeyboardInterrupt):
        pass
    finally:
        server.close()
    return 0


def reg_subparser(subparsers: argparse._SubParsersAction) -> None:
    parser = subparsers.add_parser(
        "serve", help="Serve a frozen playable build at a local address.",
        description="Serve a game at a stable local loopback address. Use --raw to serve a directory as-is.")
    parser.add_argument("dir", nargs="?", help="the game package directory")
    parser.add_argument("--raw", action="store_true", help="serve the directory as-is (no ga.json needed)")
    parser.add_argument("--lang", help="shipped locale to open in")
    parser.add_argument("--port", type=int, default=0, help="port (0 picks one)")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.set_defaults(func=serve_hdl)
