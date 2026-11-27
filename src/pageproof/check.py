"""Evaluate heading/body rules against a PDF's text geometry.

Outcomes are kept apart on purpose:

* ``fail``: both strings were found once, and the layout is wrong
  (different pages, body not below the heading, or the gap is too large).
* ``missing`` / ``ambiguous``: a string occurs zero times or more than once,
  so the rule cannot say anything about layout.
* ``unsupported``: the document has a page pageproof cannot read reliably
  (no text layer, a rotated page) or an anchor sits on rotated text.

Exit codes: 0 when every rule passes, 1 when at least one rule fails on layout
and all rules could be evaluated, 2 when the input is invalid or any rule could
not be evaluated. 2 wins over 1.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from .pdf import Document, Match
from .rules import Rule, RuleSet

EXIT_PASS = 0
EXIT_LAYOUT = 1
EXIT_INVALID = 2

# Loose character boxes of two adjacent lines can touch or overlap slightly when
# line-height is tight. Up to this much overlap still counts as "below".
OVERLAP_TOLERANCE_PT = 2.0
# Text turned by more than this (radians, about 0.6 degrees) is treated as rotated.
ANGLE_TOLERANCE = 0.01


class Status(StrEnum):
    PASS = "pass"
    FAIL = "fail"
    MISSING = "missing"
    AMBIGUOUS = "ambiguous"
    UNSUPPORTED = "unsupported"

    @property
    def evaluable(self) -> bool:
        return self in (Status.PASS, Status.FAIL)


@dataclass(frozen=True)
class AnchorResult:
    role: str  # "heading" or "body"
    text: str
    matches: tuple[Match, ...]

    @property
    def status(self) -> str:
        if not self.matches:
            return "missing"
        if len(self.matches) > 1:
            return "ambiguous"
        if self.matches[0].angle > ANGLE_TOLERANCE:
            return "rotated"
        return "found"

    @property
    def match(self) -> Match | None:
        return self.matches[0] if self.status == "found" else None

    def describe(self) -> str:
        quoted = f'{self.role} "{self.text}"'
        if self.status == "missing":
            return f"{quoted} not found"
        if self.status == "ambiguous":
            pages = sorted({m.page for m in self.matches})
            noun = "page" if len(pages) == 1 else "pages"
            return f"{quoted} occurs {len(self.matches)} times ({noun} {', '.join(map(str, pages))})"
        if self.status == "rotated":
            return f"{quoted} is on rotated text on page {self.matches[0].page}"
        return f"{quoted} on page {self.matches[0].page}"


@dataclass(frozen=True)
class RuleResult:
    rule: Rule
    status: Status
    message: str
    heading: AnchorResult
    body: AnchorResult
    gap_pt: float | None = None


@dataclass(frozen=True)
class PageIssue:
    page: int
    reason: str


@dataclass
class CheckResult:
    results: list[RuleResult]
    page_issues: list[PageIssue] = field(default_factory=list)

    @property
    def exit_code(self) -> int:
        if self.page_issues or any(not r.status.evaluable for r in self.results):
            return EXIT_INVALID
        if any(r.status is Status.FAIL for r in self.results):
            return EXIT_LAYOUT
        return EXIT_PASS

    def count(self, status: Status) -> int:
        return sum(1 for r in self.results if r.status is status)


def check_document(doc: Document, ruleset: RuleSet) -> CheckResult:
    issues = [PageIssue(p.number, p.unsupported_reason) for p in doc.pages if p.unsupported_reason]
    results = [evaluate_rule(doc, rule, issues) for rule in ruleset.rules]
    return CheckResult(results, issues)


def evaluate_rule(doc: Document, rule: Rule, issues: list[PageIssue] | None = None) -> RuleResult:
    heading = AnchorResult("heading", rule.heading, tuple(doc.find(rule.heading_needle)))
    body = AnchorResult("body", rule.body, tuple(doc.find(rule.body_needle)))

    if issues:
        return RuleResult(
            rule, Status.UNSUPPORTED, f"not evaluated: {describe_issues(issues)}", heading, body
        )

    statuses = {heading.status, body.status}
    if statuses != {"found"}:
        problems = "; ".join(a.describe() for a in (heading, body) if a.status != "found")
        if "rotated" in statuses:
            status = Status.UNSUPPORTED
        elif "ambiguous" in statuses:
            status = Status.AMBIGUOUS
        else:
            status = Status.MISSING
        return RuleResult(rule, status, problems, heading, body)

    h, b = heading.match, body.match
    assert h is not None and b is not None
    if h.page != b.page:
        message = f"heading is on page {h.page}, its first body line is on page {b.page}"
        return RuleResult(rule, Status.FAIL, message, heading, body)

    gap = h.rect.bottom - b.rect.top
    if gap < -OVERLAP_TOLERANCE_PT:
        message = (
            f"body is not below the heading on page {h.page} "
            f"(body top {b.rect.top:.1f} pt, heading bottom {h.rect.bottom:.1f} pt)"
        )
        return RuleResult(rule, Status.FAIL, message, heading, body, gap)
    if gap > rule.max_gap_pt:
        message = f"gap of {gap:.1f} pt on page {h.page} is more than the {rule.max_gap_pt:g} pt allowed"
        return RuleResult(rule, Status.FAIL, message, heading, body, gap)
    message = f"page {h.page}, gap {gap:.1f} pt (max {rule.max_gap_pt:g} pt)"
    return RuleResult(rule, Status.PASS, message, heading, body, gap)


def describe_issues(issues: list[PageIssue]) -> str:
    """Group page issues by reason: 'no text layer (...) on pages 1, 2'."""
    by_reason: dict[str, list[int]] = {}
    for issue in issues:
        by_reason.setdefault(issue.reason, []).append(issue.page)
    parts = []
    for reason, pages in by_reason.items():
        noun = "page" if len(pages) == 1 else "pages"
        parts.append(f"{reason} on {noun} {', '.join(map(str, pages))}")
    return "; ".join(parts)
