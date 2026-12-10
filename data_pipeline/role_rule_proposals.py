"""Proposed title metadata for human validation only; no source-record classifier."""

import json
import re
from dataclasses import dataclass
from pathlib import Path

from .errors import PipelineError
from .role_discovery import GROUPS

TYPES = {"POSITIVE", "NEGATIVE", "AMBIGUOUS", "ROLE_CONTEXT", "TITLE_SHAPE"}
EFFECTS = {"UNSCOPED_ACRONYM", "GROUP_CONTEXT", "OVERLAPPING_MENTION", "TITLE_CONTEXT", "OTHER_ROLE",
           "CONNECTOR", "HEADLINE_PREFIX", "HEADLINE_PLURAL"}


@dataclass(frozen=True)
class ProposedRule:
    rule_id: str
    group: str | None
    rule_type: str
    strength: str
    reason: str
    pattern: re.Pattern
    require: re.Pattern | None
    effect: str | None


def load_proposed_rules(path):
    try:
        config = json.loads(Path(path).read_text(encoding="utf-8"))
        if set(config) != {"version", "status", "selection", "rules"}:
            raise ValueError("invalid proposed config fields")
        if config["status"] != "PROPOSED_FOR_HUMAN_VALIDATION" or not config["version"]:
            raise ValueError("proposed version/status required")
        selection = config["selection"]
        if set(selection) != {"high_frequency_min", "tail_max", "examples_per_rule"}:
            raise ValueError("invalid selection fields")
        if selection["high_frequency_min"] != 5:
            raise ValueError("high-frequency threshold is locked at 5")
        for name, limit in (("tail_max", 300), ("examples_per_rule", 5)):
            if type(selection[name]) is not int or not 1 <= selection[name] <= limit:
                raise ValueError(f"{name} exceeds bounded review policy")
        rules, seen = [], set()
        for item in config["rules"]:
            if set(item) - {"rule_id", "role_group", "rule_type", "strength", "pattern", "reason", "effect", "require_pattern", "bounded"}:
                raise ValueError("unknown rule fields")
            rule_id = item["rule_id"]
            if not isinstance(rule_id, str) or not rule_id or rule_id in seen:
                raise ValueError("rule IDs must be nonempty and unique")
            seen.add(rule_id)
            if item["role_group"] not in (*GROUPS, None) or item["rule_type"] not in TYPES:
                raise ValueError("invalid role group/type")
            if item["strength"] not in {"STRONG", "POSSIBLE", "UNRESOLVED", "REVIEW"} or not isinstance(item["reason"], str) or not item["reason"]:
                raise ValueError("strength/reason required")
            effect = item.get("effect")
            if effect is not None and effect not in EFFECTS:
                raise ValueError("unknown effect")
            if item["rule_type"] in {"NEGATIVE", "TITLE_SHAPE"} and effect is None:
                raise ValueError("negative/shape rule requires an effect")
            pattern = item["pattern"]
            if not isinstance(pattern, str) or not pattern:
                raise ValueError("nonempty pattern required")
            if item.get("bounded", True):
                pattern = r"(?<!\w)(?:" + pattern + r")(?!\w)"
            require = item.get("require_pattern")
            rules.append(ProposedRule(rule_id, item["role_group"], item["rule_type"], item["strength"], item["reason"],
                                      re.compile(pattern), re.compile(r"(?<!\w)(?:" + require + r")(?!\w)") if require else None, effect))
        if not rules:
            raise ValueError("no proposed rules")
        return config, tuple(rules)
    except (OSError, ValueError, TypeError, KeyError, re.error) as exc:
        raise PipelineError(f"Invalid v2 proposed rules: {exc}") from exc


def propose_title(title, rules):
    hits = []
    for rule in rules:
        if rule.require and not rule.require.search(title):
            continue
        for match in rule.pattern.finditer(title):
            hits.append({"rule_id": rule.rule_id, "role_group": rule.group, "rule_type": rule.rule_type,
                         "strength": rule.strength, "reason": rule.reason, "effect": rule.effect,
                         "matched_text": match.group(), "start": match.start(), "end": match.end()})
    positive = [h for h in hits if h["rule_type"] in {"POSITIVE", "ROLE_CONTEXT"}]
    contextual_groups = {h["role_group"] for h in positive}
    hits = [h for h in hits if h["effect"] != "UNSCOPED_ACRONYM" or h["role_group"] not in contextual_groups]
    negatives = [h for h in hits if h["rule_type"] == "NEGATIVE"]
    mentions = [h for h in hits if h["rule_type"] in {"POSITIVE", "ROLE_CONTEXT", "AMBIGUOUS"}]
    for mention in mentions:
        mention["blocked_by"] = sorted({h["rule_id"] for h in negatives if
            h["effect"] == "TITLE_CONTEXT" or
            (h["effect"] in {"GROUP_CONTEXT", "UNSCOPED_ACRONYM"} and h["role_group"] == mention["role_group"]) or
            (h["effect"] == "OVERLAPPING_MENTION" and h["start"] < mention["end"] and mention["start"] < h["end"])})
    active = [h for h in mentions if not h["blocked_by"]]
    proposed = {h["role_group"] for h in active if h["role_group"]}
    software = any(h["rule_id"] == "v2_software_testing" for h in hits)
    industrial = any(h["effect"] == "GROUP_CONTEXT" and h["role_group"] == "QA_QC_TEST" for h in hits)
    qa_context = ("CONFLICTING_CONTEXT" if software and industrial else "INDUSTRIAL_NON_SOFTWARE" if industrial else
                  "SOFTWARE_STRONG" if any(h["rule_id"] == "v2_software_testing" for h in active) else
                  "UNRESOLVED_QA_QC" if any(h["rule_id"] == "v2_generic_qa" for h in hits) else "NOT_APPLICABLE")
    # Distinct role mentions, not slash counts; QA/QC and language stacks aren't roles.
    units = [(h["role_group"], h["start"], h["end"]) for h in active if h["role_group"]]
    units += [(h["rule_id"], h["start"], h["end"]) for h in negatives if h["effect"] == "OTHER_ROLE"]
    units.sort(key=lambda u: (u[1], u[2], u[0]))
    connectors = [h for h in hits if h["effect"] == "CONNECTOR"]
    multi = any(a[0] != b[0] and a[2] <= b[1] and any(a[2] <= c["start"] and c["end"] <= b[1] for c in connectors)
                for a, b in zip(units, units[1:]))
    if "FULLSTACK" in proposed and proposed <= {"BACKEND", "FRONTEND", "FULLSTACK"} and not any(h["effect"] == "OTHER_ROLE" for h in hits):
        multi = False
        proposed = {"FULLSTACK"}
    headline = any(h["effect"] == "HEADLINE_PLURAL" for h in hits) or (multi and any(h["effect"] == "HEADLINE_PREFIX" for h in hits))
    shape = "RECRUITMENT_HEADLINE" if headline else "MULTI_ROLE" if multi else "SINGLE_ROLE" if units or active else "UNCLEAR"
    blocked = any(h.get("blocked_by") for h in mentions)
    strength = ("REVIEW" if shape in {"MULTI_ROLE", "RECRUITMENT_HEADLINE"} or blocked else
                "STRONG" if any(h["strength"] == "STRONG" for h in active) else
                "POSSIBLE" if any(h["strength"] == "POSSIBLE" for h in active) else "UNRESOLVED")
    issues = sorted({h["rule_id"] for h in hits if h["rule_type"] in {"NEGATIVE", "AMBIGUOUS", "TITLE_SHAPE"} and h["effect"] != "CONNECTOR"})
    if multi:
        issues.append("MULTI_ROLE")
    if headline:
        issues.append("RECRUITMENT_HEADLINE")
    # Connector-only matches are not important rule evidence without multiple roles.
    if not multi:
        hits = [h for h in hits if h["effect"] != "CONNECTOR"]
    return {"proposed_title_shape": shape, "proposed_groups": [g for g in GROUPS if g in proposed],
            "proposed_strength": strength, "qa_context": qa_context,
            "proposed_rule_ids": sorted({h["rule_id"] for h in hits}), "proposed_signals": hits,
            "issue_categories": sorted(set(issues))}
