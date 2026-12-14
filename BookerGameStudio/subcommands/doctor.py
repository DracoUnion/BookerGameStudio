"""``bgs doctor`` — check the workspace, package browser and installed hosts."""

from __future__ import annotations

import argparse
import json
import sys

from ..runtime import HOSTS, require_browser, require_node
from ..util import which


def _host_report(host_id: str | None) -> dict:
    """Availability for every host, or a single requested host."""
    from ..util import UsageError
    available: dict[str, dict] = {}
    for host in HOSTS:
        found = any(which(c) for c in host["cli"])
        available[host["id"]] = {
            "name": host["name"],
            "cli": host["cli"][0],
            "review": host["review"],
            "model": host["model"],
            "installed": bool(found),
        }
    if host_id:
        if host_id not in available:
            raise UsageError(f"unknown host {host_id}; available: "
                             f"{', '.join(h['id'] for h in HOSTS)}")
        return {"selected": host_id, **available[host_id]}
    return available


def doctor_hdl(args: argparse.Namespace) -> int:
    report: dict = {"python": sys.version.split()[0]}

    node = require_node()
    report["node"] = {"ok": node["ok"], "detail": node["message"]}

    browser = require_browser()
    report["browser"] = {"ok": browser["ok"], "detail": browser["message"]}

    all_hosts = _host_report(None)  # availability for every host
    reviewer_ok = any(h["review"] and h["installed"] for h in all_hosts.values())
    report["hosts"] = _host_report(args.host_id)

    report["ok"] = (not args.require_browser or report["browser"]["ok"]) and \
                   (not args.require_cli_reviewer or reviewer_ok)

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"Python:   {report['python']}")
        print(f"Node.js:  {'PASS' if report['node']['ok'] else 'FAIL'} · {report['node']['detail']}")
        print(f"Browser:  {'PASS' if report['browser']['ok'] else 'FAIL'} · {report['browser']['detail']}")
        print("Hosts:")
        for h in HOSTS:
            row = report["hosts"].get(h["id"], {})
            mark = "✓" if row.get("installed") else "·"
            print(f"  {mark} {h['name']:<20} {h['cli'][0]:<12} review={str(h['review']):<5} model={str(h['model'])}")
    return 0 if report["ok"] else 1


def reg_subparser(subparsers: argparse._SubParsersAction) -> None:
    parser = subparsers.add_parser(
        "doctor", help="Check the workspace, package browser and installed hosts.",
        description="Check the current workspace, the package browser and installed host entries.")
    parser.add_argument("dir", nargs="?", help="an optional package directory to inspect")
    parser.add_argument("--host", dest="host_id", help="require this review host id")
    parser.add_argument("--require-browser", action="store_true", help="require the browser gate to pass")
    parser.add_argument("--require-cli-reviewer", action="store_true", help="require an automated reviewer")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.set_defaults(func=doctor_hdl)
