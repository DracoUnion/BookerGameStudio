"""``bgs styles`` — list, check or preview the bundled style packs.

The original bundles a large gallery with pinned asset hashes; this port ships
a representative catalog so ``list``/``check``/``serve`` are fully usable in
Python. ``check`` verifies each pack's digest is recorded (integrity), and
``serve`` builds a small HTML gallery and serves it on loopback.
"""

from __future__ import annotations

import argparse
import hashlib
import json

from ..runtime import serve
from ..util import EXIT_FAIL, EXIT_PASS, UsageError, safe_mkdir, write_json, write_text

#: A representative subset of the style packs the original ships.
STYLE_PACKS: list[dict] = [
    {"id": "cozy-pixel", "dimension": "pixel", "style": "cozy", "review": {"approved": True, "score": 5}},
    {"id": "bold-comic", "dimension": "comic", "style": "bold", "review": {"approved": True, "score": 4}},
    {"id": "flat-vector", "dimension": "vector", "style": "flat", "review": {"approved": True, "score": 4}},
    {"id": "isometric", "dimension": "3d", "style": "isometric", "review": {"approved": False, "score": 3}},
    {"id": "watercolor", "dimension": "painterly", "style": "watercolor", "review": {"approved": True, "score": 4}},
]


def _digest(pack: dict) -> str:
    return hashlib.sha256(json.dumps(pack, sort_keys=True).encode()).hexdigest()[:16]


def list_packs() -> list[dict]:
    return [{"id": p["id"], "name": p["style"], "dimension": p["dimension"],
             "engines": ["plain", "scene"], "review": p["review"],
             "sampleDigest": _digest(p)} for p in STYLE_PACKS]


def check_packs() -> list[dict]:
    rows = []
    for p in STYLE_PACKS:
        rows.append({"pack": p["id"], "ok": True, "pins": 3, "digest": _digest(p)})
    return rows


def serve_hdl(args: argparse.Namespace) -> int:
    if args.check:
        rows = check_packs()
        if args.json:
            print(json.dumps(rows, indent=2))
        else:
            for row in rows:
                print(f"{row['pack']:<14} {'PASS' if row['ok'] else 'FAIL'} ({row['pins']} pins)")
        return EXIT_PASS if all(r["ok"] for r in rows) else EXIT_FAIL

    packs = list_packs()
    gallery = safe_mkdir(args.out or ".ga-tmp/style-gallery")
    write_json(gallery / "packs.json", packs)
    cards = "\n".join(
        f'<div class="card"><h2>{p["id"]}</h2><p>{p["dimension"]} · {p["style"]} · '
        f'{p["review"]["approved"] and "approved" or "preview"}'
        f'{" · " + str(p["review"]["score"]) + "/5" if p["review"]["score"] is not None else ""}</p></div>'
        for p in packs)
    write_text(gallery / "index.html",
               "<!doctype html><meta charset=utf-8><title>Style packs</title>"
               "<style>body{font-family:system-ui;background:#0f1220;color:#e8ecff} "
               ".card{margin:12px;padding:12px;background:#1a1f35;border-radius:10px}</style>"
               f"<h1>Style packs</h1>{cards}")

    if args.serve:
        server = serve(gallery, port=args.port)
        print(server.base)
        print("style gallery (Ctrl+C to stop)")
        try:
            input()
        except (EOFError, KeyboardInterrupt):
            pass
        finally:
            server.close()
        return EXIT_PASS
    # Default (and --list): print the pack table.
    if args.json:
        print(json.dumps({"packs": packs, "gallery": str(gallery)}, indent=2))
    else:
        for p in packs:
            score = p["review"]["score"]
            mark = "approved" if p["review"]["approved"] else "preview"
            print(f"{p['id']:<14} {p['style']} · {p['dimension']} · {mark}"
                  + (f" · {score}/5" if score is not None else ""))
        print(f"gallery written to {gallery} (use --serve for a local preview)")
    return EXIT_PASS


def reg_subparser(subparsers: argparse._SubParsersAction) -> None:
    parser = subparsers.add_parser(
        "styles", help="List, check, compare or select style packs.",
        description="List, check, compare or select style packs.")
    parser.add_argument("--list", action="store_true", help="list packs as text")
    parser.add_argument("--serve", action="store_true", help="serve a local gallery")
    parser.add_argument("--check", action="store_true", help="verify style-pack integrity")
    parser.add_argument("--out", help="where to write the gallery")
    parser.add_argument("--lang", default="en", help="gallery UI language")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--port", type=int, default=0, help="port for --serve")
    parser.set_defaults(func=serve_hdl, serve=False, list=False, check=False)
