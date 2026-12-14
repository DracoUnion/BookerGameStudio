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
        "serve", help="在本地地址伺服冻结的可玩构建",
        description="Serve a game at a stable local loopback address. Use --raw to serve a directory as-is.")
    parser.add_argument("dir", nargs="?", help="游戏包目录")
    parser.add_argument("--raw", action="store_true", help="原样伺服该目录（无需 ga.json）")
    parser.add_argument("--lang", help="打开时使用的随附语言")
    parser.add_argument("--port", type=int, default=0, help="端口（0 为自动挑选）")
    parser.add_argument("--json", action="store_true", help="机器可读输出")
    parser.set_defaults(func=serve_hdl)
