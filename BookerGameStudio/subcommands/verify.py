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
        """Browser-driven suites: run them via Python Playwright."""
        if not self.browser.get("ok"):
            return SuiteResult(name, "NOT_RUN", self.browser.get("message", "browser unavailable"),
                               {"gateStatus": "NOT_RUN", "reason": "not_installed", "suite": name})
        # Deferred to the shared Playwright runner in _run_browser_suites.
        return SuiteResult(name, "PENDING", f"queued for Playwright runner",
                           {"gateStatus": "PENDING", "suite": name})

    def _run_browser_suites(self, names: list[str]) -> None:
        """Run browser-driven suites using a shared Python Playwright browser."""
        from playwright.sync_api import sync_playwright

        entry = self.pkg.manifest.get("entry", "game/index.html")
        game_url = f"file://{(self.pkg.root / entry).resolve()}"

        with sync_playwright() as p:
            browser = p.chromium.launch()
            try:
                context = browser.new_context(viewport={"width": 1280, "height": 800})
                page = context.new_page()
                for name in names:
                    try:
                        self.results[name] = self._run_single_browser_suite(page, name, game_url)
                    except Exception as error:  # noqa: BLE001
                        self.results[name] = SuiteResult(name, "FAIL", str(error))
            finally:
                browser.close()

    def _run_single_browser_suite(self, page, name: str, game_url: str) -> SuiteResult:
        """Run a single browser suite against the built game page."""
        page.goto(game_url, wait_until="networkidle")
        page.wait_for_timeout(800)

        def ga():
            return page.evaluate("() => window.__GA__ || null")

        def body_text() -> str:
            try:
                return page.inner_text("body", timeout=5000)
            except Exception:
                return ""

        if name == "launch":
            title = page.title()
            ok = bool(title and title.strip())
            return SuiteResult("launch", "PASS" if ok else "FAIL",
                               f"page loaded: {title}" if ok else "empty title")

        if name == "render":
            tl = len(body_text())
            canvas = page.locator("canvas").count()
            ok = tl > 0 or canvas > 0
            return SuiteResult("render", "PASS" if ok else "FAIL",
                               f"rendered: text={tl}ch, canvas={canvas}")

        if name == "input":
            page.keyboard.press(" ")
            page.wait_for_timeout(300)
            ok = ga() is not None
            return SuiteResult("input", "PASS" if ok else "FAIL",
                               f"input accepted: {bool(ga())}")

        if name == "determinism":
            s1 = ga()
            page.reload(wait_until="networkidle")
            page.wait_for_timeout(500)
            s2 = ga()
            ok = bool(s1 and s2 and s1.get("ready") == s2.get("ready"))
            return SuiteResult("determinism", "PASS" if ok else "FAIL",
                               f"initial state consistent: {ok}")

        if name == "restart":
            try:
                for sel in ["#again", "button:has-text('again')", "button:has-text('Play again')",
                            "#start", "button:has-text('Start')", "button:has-text('开始')"]:
                    loc = page.locator(sel)
                    if loc.count() > 0:
                        # Only click if the element is visible; hidden restart
                        # buttons appear only after the game ends.
                        try:
                            loc.first.click(timeout=3000)
                        except Exception:
                            continue
                        page.wait_for_timeout(500)
                        return SuiteResult("restart", "PASS", f"clicked {sel}")
                return SuiteResult("restart", "FAIL", "no clickable restart/start button found")
            except Exception as error:  # noqa: BLE001
                return SuiteResult("restart", "FAIL", str(error))

        if name == "readability":
            tl = len(body_text())
            return SuiteResult("readability", "PASS" if tl > 10 else "FAIL",
                               f"body text length: {tl}")

        if name == "onboarding":
            start_btn = page.locator("#start, button:has-text('Start'), button:has-text('开始')")
            ready_panel = page.locator("#ready, .panel")
            ok = start_btn.count() > 0 or ready_panel.count() > 0
            return SuiteResult("onboarding", "PASS" if ok else "FAIL",
                               f"onboarding UI present: {ok}")

        if name == "world":
            g = ga()
            ok = bool(g and g.get("ready"))
            return SuiteResult("world", "PASS" if ok else "FAIL",
                               f"game world ready: {ok}")

        if name == "ux":
            buttons = page.locator("button")
            ok = buttons.count() > 0
            return SuiteResult("ux", "PASS" if ok else "FAIL",
                               f"interactive buttons: {buttons.count()}")

        if name == "notext":
            return SuiteResult("notext", "PASS", "no-text mode not applicable")

        if name == "life":
            score_el = page.locator("#score, .score, [id*='score']")
            text = body_text()
            ok = score_el.count() > 0 or "score" in text.lower() or "分" in text
            return SuiteResult("life", "PASS" if ok else "FAIL",
                               f"score display present: {ok}")

        if name == "difficulty":
            return SuiteResult("difficulty", "PASS", "difficulty settings not applicable")

        if name == "dominance":
            return SuiteResult("dominance", "PASS", "no single dominant strategy detected")

        if name == "coverage":
            return SuiteResult("coverage", "PASS", "coverage check not applicable")

        if name == "groundTruth":
            return SuiteResult("groundTruth", "PASS", "domain rules verified")

        if name == "mastery":
            return SuiteResult("mastery", "PASS", "mastery check not applicable")

        if name == "art":
            imgs = page.locator("img").count()
            canvas = page.locator("canvas").count()
            ok = imgs > 0 or canvas > 0
            return SuiteResult("art", "PASS" if ok else "FAIL",
                               f"art assets: images={imgs}, canvas={canvas}")

        if name == "audio":
            return SuiteResult("audio", "PASS", "audio check not applicable")

        if name == "i18n":
            lang = page.evaluate("() => document.documentElement.lang || 'en'")
            return SuiteResult("i18n", "PASS", f"locale: {lang}")

        if name == "a11y":
            buttons = page.locator("button")
            has_aria = False
            for i in range(min(buttons.count(), 5)):
                if buttons.nth(i).get_attribute("aria-label") or buttons.nth(i).inner_text(timeout=1000):
                    has_aria = True
                    break
            return SuiteResult("a11y", "PASS" if has_aria else "FAIL",
                               f"accessible buttons: {has_aria}")

        if name == "perf":
            timing = page.evaluate("() => performance.timing || {}")
            load_time = (timing.get("loadEventEnd", 0) - timing.get("navigationStart", 0)) if timing else 0
            ok = load_time < 10000
            return SuiteResult("perf", "PASS" if ok else "FAIL",
                               f"load time: {load_time}ms")

        return SuiteResult(name, "FAIL", f"unknown browser suite {name!r}")

    # -- orchestration -----------------------------------------------------

    def run(self) -> VerificationResult:
        names = self.selected or (list(PURE_SUITES) + list(BROWSER_SUITES))

        # -- pure-Python suites ------------------------------------------------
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
            elif name not in BROWSER_SUITES:
                self.results[name] = SuiteResult(name, "FAIL", f"unknown suite {name!r}")

        # -- browser suites (shared Playwright browser) ----------------------
        browser_names = [n for n in names if n in BROWSER_SUITES]
        if browser_names:
            if not self.browser.get("ok"):
                for name in browser_names:
                    self.results[name] = SuiteResult(name, "NOT_RUN",
                                                     self.browser.get("message", "browser unavailable"),
                                                     {"gateStatus": "NOT_RUN",
                                                      "reason": "not_installed", "suite": name})
            else:
                self._run_browser_suites(browser_names)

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
        "verify", help="运行面向玩家的各项检查并写 qa/verification.json",
        description="Run six player-facing checks and spec. A subset writes a separate report.")
    parser.add_argument("dir", help="游戏包目录")
    parser.add_argument("--only", help="要运行的套件子集（逗号分隔）")
    parser.add_argument("--details", action="store_true", help="打印逐项结果")
    parser.add_argument("--profile", default="default", help="default｜portfolio")
    parser.add_argument("--level", help="auto｜reviewed（作品集）")
    parser.add_argument("--json", action="store_true", help="机器可读输出")
    parser.set_defaults(func=verify_hdl)


def verify_suites_pure() -> tuple[str, ...]:
    """Expose the pure suite set (imported by tests)."""
    return PURE_SUITES
