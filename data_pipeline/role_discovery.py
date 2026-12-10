"""Auditable seed discovery, without final role decisions or description access."""

import json
import re
from dataclasses import dataclass
from pathlib import Path

from .errors import PipelineError

GROUPS = ("BACKEND", "FRONTEND", "FULLSTACK", "BUSINESS_ANALYST", "DATA_ANALYST", "QA_QC_TEST")
STATUSES = ("STRONG", "POSSIBLE", "AMBIGUOUS", "NONE")


def bounded(pattern):
    return re.compile(r"(?<!\w)(?:" + pattern + r")(?!\w)")


@dataclass(frozen=True)
class Rule:
    rule_id: str
    group: str | None
    strength: str
    match: re.Pattern
    exclude: re.Pattern | None
    require: re.Pattern | None


def load_rules(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if set(data) != {"version", "rules"} or not isinstance(data["version"], str) or not data["version"]:
            raise ValueError("version/rules required")
        rules, seen = [], set()
        for item in data["rules"]:
            if set(item) - {"rule_id", "candidate_group", "strength", "phrases", "pattern", "exclude_pattern", "require_pattern"}:
                raise ValueError("unknown rule fields")
            rule_id, group, strength = item["rule_id"], item["candidate_group"], item["strength"]
            if not isinstance(rule_id, str) or not rule_id or rule_id in seen:
                raise ValueError("rule IDs must be nonempty and unique")
            seen.add(rule_id)
            if group not in (*GROUPS, None) or strength not in STATUSES[:-1]:
                raise ValueError(f"invalid group/strength for {rule_id}")
            if ("phrases" in item) == ("pattern" in item):
                raise ValueError("exactly one of phrases/pattern required")
            if "phrases" in item:
                phrases = item["phrases"]
                if not isinstance(phrases, list) or not phrases or any(not isinstance(p, str) or not p for p in phrases):
                    raise ValueError("phrases must be nonempty strings")
                pattern = "|".join(re.escape(p) for p in sorted(set(phrases), key=lambda p: (-len(p), p)))
            else:
                pattern = item["pattern"]
                if not isinstance(pattern, str) or not pattern:
                    raise ValueError("pattern must be nonempty")
            rules.append(Rule(rule_id, group, strength, bounded(pattern),
                              bounded(item["exclude_pattern"]) if item.get("exclude_pattern") else None,
                              bounded(item["require_pattern"]) if item.get("require_pattern") else None))
        if not rules:
            raise ValueError("empty discovery rule set")
        return data["version"], tuple(rules)
    except (OSError, ValueError, TypeError, KeyError, re.error) as exc:
        raise PipelineError(f"Invalid title discovery config: {exc}") from exc


def discover(title_normalized, rules):
    signals = []
    groups = set()
    for rule in rules:
        if rule.exclude and rule.exclude.search(title_normalized):
            continue
        if rule.require and not rule.require.search(title_normalized):
            continue
        for match in rule.match.finditer(title_normalized):
            signals.append({"rule_id": rule.rule_id, "matched_text": match.group(),
                            "candidate_group": rule.group, "strength": rule.strength})
            if rule.group:
                groups.add(rule.group)
    # Only the explicitly authorized fullstack exception; other conflicts remain.
    if "FULLSTACK" in groups:
        groups.difference_update(("BACKEND", "FRONTEND"))
    if len(groups) > 1 or any(s["strength"] == "AMBIGUOUS" for s in signals):
        status = "AMBIGUOUS"
    elif any(s["strength"] == "STRONG" for s in signals):
        status = "STRONG"
    elif signals:
        status = "POSSIBLE"
    else:
        status = "NONE"
    return {"candidate_status": status, "candidate_groups": [g for g in GROUPS if g in groups],
            "candidate_signals": signals}


IT_SCOPE_GROUPS = GROUPS + ("AI_ML", "DATA_ENGINEERING", "DEVOPS_CLOUD_SRE", "MOBILE",
                           "CYBERSECURITY", "INFRA_NETWORK_SUPPORT", "GAME", "UI_UX")

def scope_groups(manifest):
    groups = tuple(manifest.get("role_scope_groups", GROUPS))
    if groups not in (GROUPS, IT_SCOPE_GROUPS):
        raise PipelineError("Unknown or inconsistent occupational scope")
    return groups
