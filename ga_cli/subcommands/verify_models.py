"""Result models for ``bgs verify`` (pattern a: orchestrator + agent + models).

The reference project models these with Pydantic; here they are plain
dataclasses so the CLI stays standard-library only. The shapes match the
JSON the original ``ga verify`` writes to ``qa/verification.json``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

STATUSES = ("PASS", "FAIL", "NOT_RUN", "NOT_APPLICABLE", "PENDING")


@dataclass
class SuiteResult:
    """The outcome of one check suite (launch, spec, assets, mastery, …)."""
    name: str
    status: str
    summary: str = ""
    details: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {"status": self.status, "summary": self.summary, "details": self.details}


@dataclass
class VerificationResult:
    """The full ``bgs verify`` report, written to ``qa/verification.json``."""
    game: str
    game_version: str
    at: str
    status: str
    suites: dict[str, SuiteResult] = field(default_factory=dict)
    scope: str = "full"
    digest: str | None = None
    build_digest: str | None = None
    infrastructure_error: str | None = None
    not_verified: str | None = None
    report_path: str = "qa/verification.json"

    def overall(self) -> str:
        for suite in self.suites.values():
            if suite.status == "FAIL":
                return "FAIL"
        if any(s.status == "NOT_RUN" for s in self.suites.values()):
            return "NOT_RUN"
        return "PASS"

    def as_dict(self) -> dict[str, Any]:
        return {
            "version": 1,
            "game": self.game,
            "gameVersion": self.game_version,
            "at": self.at,
            "scope": self.scope,
            "status": self.status,
            "suites": {n: s.as_dict() for n, s in self.suites.items()},
            **({"digest": self.digest} if self.digest else {}),
            **({"buildDigest": self.build_digest} if self.build_digest else {}),
            **({"infrastructureError": self.infrastructure_error} if self.infrastructure_error else {}),
            **({"notVerified": self.not_verified} if self.not_verified else {}),
            "reportFile": self.report_path,
        }
