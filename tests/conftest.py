from __future__ import annotations

from pathlib import Path

import pytest

from pageproof.rules import RuleSet, load_rules, parse_rules

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"
FIXTURES = Path(__file__).resolve().parent / "fixtures"

BROKEN = EXAMPLES / "resume-broken-a4.pdf"
FIXED = EXAMPLES / "resume-fixed-a4.pdf"
LETTER = EXAMPLES / "resume-letter.pdf"
RULES = EXAMPLES / "rules.yml"
DUPLICATE = FIXTURES / "duplicate-heading-a4.pdf"
CROPPED = FIXTURES / "cropped-a4.pdf"
SCANNED = FIXTURES / "scanned-a4.pdf"


@pytest.fixture(scope="session")
def resume_rules() -> RuleSet:
    return load_rules(RULES)


def one_rule(heading: str, body: str, max_gap_pt: float | None = None, rule_id: str = "r") -> RuleSet:
    gap = "" if max_gap_pt is None else f"\n    max_gap_pt: {max_gap_pt}"
    text = f'version: 1\nrules:\n  - id: {rule_id}\n    heading: "{heading}"\n    body: "{body}"{gap}\n'
    return parse_rules(text)
