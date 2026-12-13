"""``bgs verify`` — run the player-facing checks and write ``qa/verification.json``.

Pattern (a) from the reference project: an orchestrator whose workflow steps
are ``step_*`` methods, a thin agent layer that runs each check, and result
models in :mod:`verify_models`.

The pure-Python suites (spec lint, asset provenance, production record, build
identity) run fully. The browser-driven suites need the original Node/
Playwright harness, so when that harness is not installed they are reported as
``NOT_RUN`` with an actionable gate reason rather than faked.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from ..runtime import (
    Package,
    load_package,
    require_browser,
)
from ..util import (
    UsageError,
    now_iso,
    read_json_optional,
    safe_mkdir,
    suite_not_run,
    write_json,
)
from .verify_models import SuiteResult, VerificationResult

#: The pure-Python suites this port implements end to end.
PURE_SUITES = ("spec", "assets", "production", "build")
#: Browser-driven suites that need the Node/Playwright harness.
BROWSER_SUITES = (
    "launch", "render", "input", "determinism", "restart", "readability",
    "onboarding", "world", "ux", "notext", "life", "difficulty", "dominance",
    "coverage", "groundTruth", "mastery", "art", "audio", "i18n", "a11y",
    "perf", "mastery",
)


class VerifyOrchestrator:
    """Runs the six checks, one step per suite, then writes the report."""

    def __init__(self, pkg: Package, *, selected: list[str] | None = None,
                 details: bool = False) -> None:
        self.pkg = pkg
        self.selected = selected
        self.details = details
        self.browser = require_browser()
        self.results: dict[str, SuiteResult] = {}

    # -- individual steps (one per suite) ---------------------------------

    def step_spec(self) -> SuiteResult:
        requirements = read_json_optional(self.pkg.root / "requirements.json")
        if requirements is None:
            return SuiteResult("spec", "FAIL", "requirements.json is missing")
        rows = requirements.get("requirements") if isinstance(requirements, dict) else None
        if not isinstance(rows, list) or not rows:
            return SuiteResult("spec", "FAIL", "requirements.json has no requirements array")
        seen: set[str] = set()
        for i, row in enumerate(rows):
            rid = row.get("id") if isinstance(row, dict) else None
            if not rid or rid in seen:
                return SuiteResult("spec", "FAIL", f"requirements[{i}] has no unique id")
            seen.add(rid)
            if not row.get("text"):
                return SuiteResult("spec", "FAIL", f"{rid}: empty requirement text")
        return SuiteResult("spec", "PASS", f"{len(rows)} requirements are well formed",
                           {"requirementCount": len(rows)})

    def step_assets(self) -> SuiteResult:
        ledger = read_json_optional(self.pkg.root / "game" / "assets" / "manifest.json")
        assets = (ledger or {}).get("assets", [])
        problems = []
        for i, a in enumerate(assets):
            src = a.get("source") or {}
            if not a.get("path"):
                problems.append(f"assets[{i}]: missing path")
            if src and not src.get("license") and src.get("kind") != "generated":
                problems.append(f"{a.get('path', f'assets[{i}]')}: no provenance licence")
        if problems:
            return SuiteResult("assets", "FAIL", "; ".join(problems[:3]), {"problems": problems})
        return SuiteResult("assets", "PASS", f"{len(assets)} ledger entries checked",
                           {"stats": {"assetFiles": len(assets)}})

    def step_production(self) -> SuiteResult:
        flow = read_json_optional(self.pkg.root / "production" / "flow.json")
        if flow is None:
            return SuiteResult("production", "NOT_RUN", "no production/flow.json milestone record")
        return SuiteResult("production", "PASS", f"milestone {flow.get('current', 'n/a')}",
                           {"mode": flow.get("mode")})

    def step_build(self) -> SuiteResult:
        from ..runtime import playable_identity
        ident = playable_identity(self.pkg.root, self.pkg.manifest)
        return SuiteResult("build", "PASS", f"playable identity {ident['digest'][:12]}",
                           {"digest": ident["digest"], "files": len(ident["files"])})

    def step_browser(self, name: str) -> SuiteResult:
        """Browser-driven suites: run them if the harness is present, else NOT_RUN."""
        if self.browser.get("ok"):
            # Even with Node present, browser automation itself lives in the
            # Node harness; this Python port does not drive Playwright.
            return SuiteResult(name, "NOT_RUN", f"{name} needs the Node/Playwright harness",
                               {"gateStatus": "NOT_RUN", "reason": "node_harness", "suite": name})
        return SuiteResult(name, "NOT_RUN", self.browser.get("message", "browser unavailable"),
                           {"gateStatus": "NOT_RUN", "reason": "not_installed", "suite": name})

    # -- orchestration -----------------------------------------------------

    def run(self) -> VerificationResult:
        names = self.selected or (list(PURE_SUITES) + list(BROWSER_SUITES))
        step_map = {
            "spec": self.step_spec, "assets": self.step_assets,
            "production": self.step_production, "build": self.step_build,
        }
        for name in names:
            if name in step_map:
                try:
                    self.results[name] = step_map[name]()
                except UsageError as error:
                    self.results[name] = SuiteResult(name, "FAIL", str(error))
            elif name in BROWSER_SUITES:
                self.results[name] = self.step_browser(name)
            else:
                self.results[name] = SuiteResult(name, "FAIL", f"unknown suite {name!r}")

        version = self.pkg.manifest.get("version", "0")
        result = VerificationResult(
            game=self.pkg.manifest["id"], game_version=version, at=now_iso(),
            status="", suites=self.results,
            scope="subset" if self.selected else "full",
        )
        result.status = result.overall()
        if result.status == "NOT_RUN":
            result.not_verified = (
                "Browser suites are pending the Node/Playwright harness. The pure "
                "checks above (spec, assets, production, build) already ran.")
        return result


def verify_hdl(args: argparse.Namespace) -> int:
    if not args.dir:
        raise UsageError("bgs verify <dir> [--only a,b] [--details] [--json] [--profile default|portfolio]")
    if args.profile and args.profile not in ("default", "portfolio"):
        raise UsageError(f"unknown --profile {args.profile}")
    pkg = load_package(args.dir)
    selected = args.only.split(",") if args.only else None
    orch = VerifyOrchestrator(pkg, selected=selected, details=args.details)
    result = orch.run()

    safe_mkdir(pkg.root / "qa")
    write_json(pkg.root / "qa" / "verification.json", result.as_dict())

    if args.json:
        print(json.dumps(result.as_dict(), indent=1))
    else:
        for name, suite in result.suites.items():
            from ..util import status_icon
            print(f"{status_icon(suite.status)} {name:<12} {suite.status:<7} {suite.summary}")
        print(f"\n{result.status}")
        print(f"Report: {result.report_path}")
        if result.not_verified:
            print(f"\n{result.not_verified}")
    return 0 if result.status in ("PASS",) else 1


def reg_subparser(subparsers: argparse._SubParsersAction) -> None:
    parser = subparsers.add_parser(
        "verify", help="Run the player-facing checks and write qa/verification.json.",
        description="Run six player-facing checks and spec. A subset writes a separate report.")
    parser.add_argument("dir", help="the game package directory")
    parser.add_argument("--only", help="comma-separated subset of suites to run")
    parser.add_argument("--details", action="store_true", help="print individual results")
    parser.add_argument("--profile", default="default", help="default or portfolio")
    parser.add_argument("--level", help="auto | reviewed (portfolio)")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.set_defaults(func=verify_hdl)


def verify_suites_pure() -> tuple[str, ...]:
    """Expose the pure suite set (imported by tests)."""
    return PURE_SUITES
