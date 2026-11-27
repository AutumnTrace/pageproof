"""Load and validate a rules file.

A rules file is YAML::

    version: 1
    max_gap_pt: 24          # optional default for every rule
    rules:
      - id: projects        # optional, defaults to rule-1, rule-2, ...
        heading: Projects
        body: Kestrel Replay
        max_gap_pt: 30      # optional, overrides the default

Each rule says: the heading text and the body text each occur exactly once,
on the same page, with the body below the heading and no more than
``max_gap_pt`` points between the heading's bottom edge and the body's top edge.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from .pdf import normalise_text

DEFAULT_MAX_GAP_PT = 24.0
SUPPORTED_VERSIONS = {1}
ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
TOP_LEVEL_KEYS = {"version", "max_gap_pt", "rules"}
RULE_KEYS = {"id", "heading", "body", "max_gap_pt"}


class RulesError(Exception):
    """The rules file is missing, is not valid YAML, or breaks the schema."""


@dataclass(frozen=True)
class Rule:
    id: str
    heading: str  # as written in the rules file
    body: str
    max_gap_pt: float

    @property
    def heading_needle(self) -> str:
        return normalise_text(self.heading)

    @property
    def body_needle(self) -> str:
        return normalise_text(self.body)


@dataclass(frozen=True)
class RuleSet:
    source: str
    rules: tuple[Rule, ...]


def load_rules(path: str | Path) -> RuleSet:
    path = Path(path)
    if not path.is_file():
        raise RulesError(f"{path}: rules file not found")
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise RulesError(f"{path}: cannot read rules file ({exc})") from exc
    return parse_rules(text, source=str(path))


def parse_rules(text: str, source: str = "<rules>") -> RuleSet:
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        where = ""
        mark = getattr(exc, "problem_mark", None)
        if mark is not None:
            where = f" at line {mark.line + 1}, column {mark.column + 1}"
        problem = getattr(exc, "problem", None) or str(exc)
        raise RulesError(f"{source}: invalid YAML{where}: {problem}") from exc

    if not isinstance(data, dict):
        raise RulesError(f"{source}: expected a mapping with 'version' and 'rules'")
    _reject_unknown(source, "", data, TOP_LEVEL_KEYS)

    version = data.get("version")
    if version not in SUPPORTED_VERSIONS or isinstance(version, bool):
        raise RulesError(f"{source}: version: expected 1, got {version!r}")

    default_gap = DEFAULT_MAX_GAP_PT
    if "max_gap_pt" in data:
        default_gap = _gap(source, "max_gap_pt", data["max_gap_pt"])

    raw_rules = data.get("rules")
    if not isinstance(raw_rules, list) or not raw_rules:
        raise RulesError(f"{source}: rules: expected a non-empty list")

    rules: list[Rule] = []
    seen: set[str] = set()
    for n, raw in enumerate(raw_rules, start=1):
        where = f"rules[{n}]"
        if not isinstance(raw, dict):
            raise RulesError(f"{source}: {where}: expected a mapping with 'heading' and 'body'")
        _reject_unknown(source, where, raw, RULE_KEYS)
        rule_id = raw.get("id", f"rule-{n}")
        if not isinstance(rule_id, str) or not ID_PATTERN.match(rule_id):
            raise RulesError(
                f"{source}: {where}.id: expected letters, digits, '.', '_' or '-', got {rule_id!r}"
            )
        if rule_id in seen:
            raise RulesError(f"{source}: {where}.id: duplicate id {rule_id!r}")
        seen.add(rule_id)
        heading = _anchor(source, f"{where}.heading", raw.get("heading"))
        body = _anchor(source, f"{where}.body", raw.get("body"))
        gap = _gap(source, f"{where}.max_gap_pt", raw["max_gap_pt"]) if "max_gap_pt" in raw else default_gap
        rules.append(Rule(rule_id, heading, body, gap))
    return RuleSet(source, tuple(rules))


def _reject_unknown(source: str, where: str, mapping: dict[Any, Any], allowed: set[str]) -> None:
    unknown = sorted(str(k) for k in mapping if k not in allowed)
    if unknown:
        prefix = f"{where}: " if where else ""
        raise RulesError(
            f"{source}: {prefix}unknown key {unknown[0]!r} (allowed: {', '.join(sorted(allowed))})"
        )


def _anchor(source: str, where: str, value: Any) -> str:
    if not isinstance(value, str) or not normalise_text(value):
        raise RulesError(f"{source}: {where}: expected a non-empty string, got {value!r}")
    return value


def _gap(source: str, where: str, value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise RulesError(f"{source}: {where}: expected a number of points, got {value!r}")
    if not math.isfinite(value) or value < 0:
        raise RulesError(f"{source}: {where}: expected a finite number >= 0, got {value!r}")
    return float(value)
