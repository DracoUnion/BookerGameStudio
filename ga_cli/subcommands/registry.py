"""``bgs registry check`` — validate a community or local preview listing."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from ..util import EXIT_FAIL, EXIT_PASS, UsageError, read_json, safe_mkdir, write_json

_REGISTRY_NAMES = ("registry.json", "registry.preview.json")


def _entry_problems(entry: dict, index: int) -> list[str]:
    problems: list[str] = []
    where = f"games[{index}]"
    if not entry.get("id"):
        problems.append(f"{where}: missing id")
    if not entry.get("title"):
        problems.append(f"{where}: missing title")
    if entry.get("preview") is True and "path" in entry and "entry" not in entry:
        problems.append(f"{where}: preview entry needs an entry path")
    for field in ("path", "entry"):
        value = entry.get(field)
        if value is not None and ("../" in str(value) or str(value).startswith("/")):
            problems.append(f"{where}: {field} must be a package-relative path")
    return problems


def check_registry(root: str | Path, *, name: str = "registry.json",
                   preview: bool | None = None, json_out: bool = False) -> int:
    root = Path(root).resolve()
    file = root / name
    if not file.is_file():
        if name in _REGISTRY_NAMES and not preview:
            safe_mkdir(root)
            write_json(file, {"version": 1, "games": []})
            print(f"created empty {name} at {file}")
            return 0
        raise UsageError(f"registry file not found: {file}")

    reg = read_json(file)
    problems: list[str] = []
    if reg.get("version") != 1 or not isinstance(reg.get("games"), list):
        problems.append("expected a version 1 registry with a games array")
    else:
        if (preview or name.endswith(".preview.json")):
            bad = [i for i, g in enumerate(reg["games"]) if g.get("preview") is not True]
            problems += [f"games[{i}]: preview registry entries must set preview:true" for i in bad]
        else:
            bad = [i for i, g in enumerate(reg["games"]) if g.get("preview") is True]
            problems += [f"games[{i}]: a release registry cannot contain preview entries" for i in bad]
        for i, entry in enumerate(reg["games"]):
            problems += _entry_problems(entry, i)

    ok = not problems
    payload = {"ok": ok, "count": len(reg.get("games", [])), "problems": problems}
    if json_out:
        print(json.dumps(payload, indent=1))
    else:
        if ok:
            print(f"✓ registry ok ({len(reg.get('games', []))} entries checked)")
        else:
            for p in problems:
                print(f"✗ {p if isinstance(p, str) else json.dumps(p)}")
    return EXIT_PASS if ok else EXIT_FAIL


def registry_hdl(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve() if args.root else Path(".").resolve()
    name = Path(args.registry).name if args.registry else (
        "registry.preview.json" if args.preview else "registry.json")
    return check_registry(root, name=name, preview=args.preview, json_out=args.json)


def reg_subparser(subparsers: argparse._SubParsersAction) -> None:
    parser = subparsers.add_parser(
        "registry", help="Validate community or local preview listings.",
        description="bgs registry check [root] [--registry <file>] [--preview] [--json]")
    parser.add_argument("sub", nargs="?", default="check", choices=["check"], help="operation")
    parser.add_argument("root", nargs="?", help="root directory holding the registry")
    parser.add_argument("--registry", help="explicit registry file name or path")
    parser.add_argument("--preview", action="store_true", help="check a preview registry")
    parser.add_argument("--standalone-root", help="root of pinned standalone sources")
    parser.add_argument("--evidence-root", help="release evidence root")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.set_defaults(func=registry_hdl)
