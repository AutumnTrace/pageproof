from __future__ import annotations

import pytest

from pageproof.rules import DEFAULT_MAX_GAP_PT, RulesError, load_rules, parse_rules

from .conftest import RULES


def test_example_rules_load():
    rs = load_rules(RULES)
    assert [r.id for r in rs.rules] == ["summary", "experience", "projects", "education", "skills"]
    projects = rs.rules[2]
    assert (projects.heading, projects.body, projects.max_gap_pt) == ("Projects", "Kestrel Replay", 24.0)


def test_defaults_and_overrides():
    rs = parse_rules(
        """
version: 1
max_gap_pt: 30
rules:
  - heading: A
    body: B
  - heading: C
    body: D
    max_gap_pt: 12.5
"""
    )
    assert [(r.id, r.max_gap_pt) for r in rs.rules] == [("rule-1", 30.0), ("rule-2", 12.5)]


def test_default_gap_without_top_level_value():
    rs = parse_rules("version: 1\nrules:\n  - {heading: A, body: B}\n")
    assert rs.rules[0].max_gap_pt == DEFAULT_MAX_GAP_PT


def test_anchor_whitespace_is_normalised_for_search():
    rs = parse_rules('version: 1\nrules:\n  - {heading: "  Work\\n  history ", body: "x\\u00a0y"}\n')
    assert rs.rules[0].heading_needle == "Work history"
    assert rs.rules[0].body_needle == "x y"


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("rules: []", "version: expected 1"),
        ("version: 2\nrules: [{heading: A, body: B}]", "version: expected 1, got 2"),
        ("version: true\nrules: [{heading: A, body: B}]", "version: expected 1"),
        ("version: 1\nrules: []", "rules: expected a non-empty list"),
        ("version: 1", "rules: expected a non-empty list"),
        ("- just a list", "expected a mapping"),
        ("version: 1\nrule: []", "unknown key 'rule'"),
        ("version: 1\nrules: [{heading: A, body: B, gap: 3}]", "rules[1]: unknown key 'gap'"),
        ("version: 1\nrules: [{heading: A}]", "rules[1].body: expected a non-empty string"),
        ("version: 1\nrules: [{heading: '  ', body: B}]", "rules[1].heading: expected a non-empty string"),
        ("version: 1\nrules: [{heading: 12, body: B}]", "rules[1].heading: expected a non-empty string"),
        ("version: 1\nrules: [{heading: A, body: B, max_gap_pt: -1}]", "expected a finite number >= 0"),
        ("version: 1\nrules: [{heading: A, body: B, max_gap_pt: .nan}]", "expected a finite number >= 0"),
        ("version: 1\nrules: [{heading: A, body: B, max_gap_pt: yes}]", "expected a number of points"),
        ("version: 1\nrules: [{heading: A, body: B, max_gap_pt: '10'}]", "expected a number of points"),
        (
            "version: 1\nrules: [{id: a, heading: A, body: B}, {id: a, heading: C, body: D}]",
            "rules[2].id: duplicate id 'a'",
        ),
        ("version: 1\nrules: [{id: 'has space', heading: A, body: B}]", "rules[1].id: expected letters"),
        ("version: 1\nrules: [oops]", "rules[1]: expected a mapping"),
    ],
)
def test_invalid_rules_are_rejected_with_a_location(text, message):
    with pytest.raises(RulesError) as err:
        parse_rules(text, source="r.yml")
    assert message in str(err.value)
    assert str(err.value).startswith("r.yml: ")


def test_yaml_syntax_error_reports_line_and_column():
    with pytest.raises(RulesError, match=r"invalid YAML at line 3, column 1: .*'\\t'"):
        parse_rules("version: 1\nrules:\n\t- heading: A\n", source="r.yml")


def test_missing_rules_file(tmp_path):
    with pytest.raises(RulesError, match="rules file not found"):
        load_rules(tmp_path / "nope.yml")
