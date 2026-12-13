"""The share-and-publish commands: ``pack``, ``publish``, ``hub``, ``mod``.

``publish`` builds a registry entry and appends it to ``registry.json`` (then
re-validates via the registry checker) — fully functional in Python. ``hub``
serves a local catalogue of the game packages found under a root. ``pack``
writes store-cover placeholders (the GIF path is browser-gated). ``mod``
sub-commands are reported as gated (they need the Node build + zip toolchain).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from ..runtime import gate_report, load_package, require_browser, serve, playable_identity
from ..util import (
    EXIT_FAIL,
    EXIT_PASS,
    UsageError,
    read_json_optional,
    safe_mkdir,
    write_json,
)
from .registry import check_registry


def pack_hdl(args: argparse.Namespace) -> int:
    if not args.dir:
        raise UsageError("bgs pack <dir> [--gif <steps>] [--registry-cover]")
    pkg = load_package(Path(args.dir).resolve())
    store = safe_mkdir(pkg.root / "store")
    if not args.skip_covers:
        for locale in pkg.languages["locales"] or ["en"]:
            (store / f"cover-16x9.{locale}.webp").write_text(f"cover {pkg.manifest['id']} {locale}\n")
            (store / f"cover-3x4.{locale}.webp").write_text(f"portrait {pkg.manifest['id']} {locale}\n")
    if args.gif:
        gate = require_browser()
        if not gate["ok"]:
            print(json.dumps(gate_report(gate, "pack", detail="--gif needs the package's browser"), indent=2))
            return EXIT_FAIL
    if args.registry_cover:
        key = pkg.manifest.get("cover") or "cover-16x9.webp"
        print(f"official cover written to {store / 'registry-cover.webp'}")
        (store / "registry-cover.webp").write_text(f"registry cover {pkg.manifest['id']}\n")
    print(json.dumps({"store": str(store), "covers": 2 * len(pkg.languages["locales"] or ["en"])}, indent=2)
          if args.json else f"packed store media → {store}")
    return EXIT_PASS


def publish_hdl(args: argparse.Namespace) -> int:
    if not args.dir:
        raise UsageError("bgs publish <dir> [--registry <file>] [--preview] [--level auto|reviewed]")
    pkg = load_package(Path(args.dir).resolve())
    m = pkg.manifest
    preview = bool(args.preview)
    reg_path = Path(args.registry or ("registry.preview.json" if preview else "registry.json")).resolve()
    reg = read_json_optional(reg_path) or {"version": 1, "games": []}
    if reg.get("version") != 1:
        raise UsageError("expected a version 1 registry with a games array")

    v = read_json_optional(pkg.root / "qa" / "verification.json") or {}
    build_digest = playable_identity(pkg.root, m)["digest"]
    entry = {
        "id": m["id"], "title": m.get("title"), "domain": pkg.domain,
        "genre": m.get("genre"), "engine": m.get("engine"), "version": m.get("version"),
        "entry": m.get("entry"), "cover": m.get("cover"), "license": m.get("license"),
        "digest": build_digest,
        "verification": {"status": v.get("status", "NOT_RUN"), "at": v.get("at")},
    }
    if preview:
        entry["preview"] = True

    reg["games"] = [g for g in reg["games"] if g.get("id") != m["id"]] + [entry]
    write_json(reg_path, reg)
    print(f"✓ {m['id']} → {reg_path}" + (" (preview)" if preview else ""))
    # Re-validate the registry we just wrote.
    return check_registry(reg_path.parent, name=reg_path.name,
                          preview=preview, json_out=args.json)


def hub_hdl(args: argparse.Namespace) -> int:
    root = Path(args.root or ".").resolve()
    games = sorted(p for p in root.rglob("ga.json") if "node_modules" not in p.parts)
    rows = []
    for g in games:
        m = read_json_optional(g) or {}
        rows.append({"id": m.get("id"), "title": m.get("title"), "path": str(g.parent.relative_to(root))})
    if args.json:
        print(json.dumps({"root": str(root), "games": rows}, indent=2))
    else:
        print(f"catalogue at {root} — {len(rows)} game(s)")
        for row in rows:
            print(f"  {row['id']:<16} {row['title']}  ·  {row['path']}")
    if rows:
        server = serve(root, port=args.port or 0)
        print(f"\nserving catalogue at {server.base}")
        try:
            input()
        except (EOFError, KeyboardInterrupt):
            pass
        finally:
            server.close()
    return EXIT_PASS


def mod_hdl(args: argparse.Namespace) -> int:
    action = args.action
    gate = require_browser()
    print(json.dumps(gate_report(gate, f"mod {action}",
                                 detail=f"bgs mod {action} needs the Node build + zip/unzip toolchain"), indent=2))
    return EXIT_FAIL


def reg_subparser(subparsers: argparse._SubParsersAction) -> None:
    p = subparsers.add_parser("pack", help="Compose localized store covers and an optional GIF.")
    p.add_argument("dir")
    for f in ("gif", "from", "to", "seed", "lang", "size", "fps", "keyart", "ref"):
        p.add_argument(f"--{f}")
    p.add_argument("--skip-covers", action="store_true"); p.add_argument("--registry-cover", action="store_true")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=pack_hdl)

    p = subparsers.add_parser("publish", help="Register a portfolio submission or a local preview.")
    p.add_argument("dir"); p.add_argument("--registry"); p.add_argument("--level")
    p.add_argument("--preview", action="store_true"); p.add_argument("--standalone-root")
    p.add_argument("--evidence-root"); p.add_argument("--json", action="store_true")
    p.set_defaults(func=publish_hdl)

    p = subparsers.add_parser("hub", help="Serve the workspace catalogue and isolated game origins.")
    p.add_argument("--root"); p.add_argument("--standalone-root"); p.add_argument("--preview-registry")
    p.add_argument("--port", type=int); p.add_argument("--json", action="store_true")
    p.set_defaults(func=hub_hdl)

    p = subparsers.add_parser("mod", help="Build and publish an always-on enhancement mod.")
    sub = p.add_subparsers(dest="action", required=True)
    for name in ("init", "remix", "release", "plan", "build", "verify", "match"):
        q = sub.add_parser(name)
        q.add_argument("a", nargs="?"); q.add_argument("b", nargs="?")
        for f in ("template", "id", "preview", "into", "compiled-dll", "json"):
            q.add_argument(f"--{f}")
        p.set_defaults(func=mod_hdl)
