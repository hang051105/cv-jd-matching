"""Bounded deterministic review selection; mandatory inclusions are never capped."""

from collections import Counter

from .hashing import digest, stable_json


def sample_key(row):
    return digest(["title-validation-v2", row["title_normalized"]]), row["title_normalized"]


def tail_strata(row):
    presence = tuple(sorted(source for source, count in row["source_counts"].items() if count))
    groups = row["current_candidate_groups"] or ["UNASSIGNED"]
    rules = sorted({signal["rule_id"] for signal in row["current_candidate_signals"]}) or ["NO_RULE"]
    return [stable_json([rule, row["current_candidate_status"], group, presence]) for rule in rules for group in groups]


class ValidationSelector:
    def __init__(self, selection, rule_ids):
        self.selection = selection
        self.rule_ids = tuple(sorted(rule_ids))
        self.mandatory = {}
        self.reasons = {}
        self.tail = {}
        self.examples = {rule_id: [] for rule_id in self.rule_ids}
        self.high_frequency = set()
        self.ambiguous = set()
        self.candidate_count = 0

    def add(self, row):
        title = row["title_normalized"]
        is_candidate = row["current_candidate_status"] != "NONE"
        reasons = []
        if is_candidate:
            self.candidate_count += 1
            if row["total_count"] >= self.selection["high_frequency_min"]:
                self.high_frequency.add(title)
                reasons.append("HIGH_FREQUENCY")
            if row["current_candidate_status"] == "AMBIGUOUS":
                self.ambiguous.add(title)
                reasons.append("ALL_AMBIGUOUS")
        if reasons:
            self.mandatory[title] = row
            self.reasons[title] = set(reasons)
        elif is_candidate:
            for stratum in tail_strata(row):
                if stratum not in self.tail or sample_key(row) < sample_key(self.tail[stratum]):
                    self.tail[stratum] = row
        for rule_id in row["proposed_rule_ids"]:
            pool = self.examples[rule_id]
            pool.append(row)
            pool.sort(key=sample_key)
            del pool[self.selection["examples_per_rule"]:]

    def finish(self):
        chosen = dict(self.mandatory)
        reasons = {title: set(values) for title, values in self.reasons.items()}
        def include(row, reason):
            title = row["title_normalized"]
            chosen[title] = row
            reasons.setdefault(title, set()).add(reason)
        for rule_id, rows in self.examples.items():
            for row in rows:
                include(row, "RULE_EXAMPLE:" + rule_id)
        covered = {stratum for row in chosen.values()
                   if row["current_candidate_status"] not in {"NONE", "AMBIGUOUS"}
                   and row["total_count"] < self.selection["high_frequency_min"] for stratum in tail_strata(row)}
        tail_added = 0
        for stratum in sorted(self.tail, key=lambda value: (digest(["stratum-v2", value]), value)):
            if stratum in covered:
                continue
            row = self.tail[stratum]
            if row["title_normalized"] not in chosen:
                if tail_added >= self.selection["tail_max"]:
                    continue
                tail_added += 1
            include(row, "TAIL:" + stratum)
            covered.update(tail_strata(row))
        rows = []
        for title in sorted(chosen, key=lambda t: (-chosen[t]["total_count"], t)):
            row = {**chosen[title], "selection_stratum": sorted(reasons[title])}
            row["review_reason"] = sorted(set(row["issue_categories"] + [r.split(":", 1)[0] for r in reasons[title]]))
            rows.append(row)
        strata_counts = Counter(reason for row in rows for reason in row["selection_stratum"])
        role_counts = Counter(group for row in rows for group in row["proposed_groups"])
        rule_counts = Counter(rule for row in rows for rule in row["proposed_rule_ids"])
        return rows, {
            "total_validation_titles": len(rows), "current_candidate_titles": self.candidate_count,
            "high_frequency_titles": len(self.high_frequency), "ambiguous_titles": len(self.ambiguous),
            "mandatory_unique_titles": len(self.mandatory), "tail_added_titles": tail_added,
            "upper_bound": len(self.mandatory) + len(self.rule_ids) * self.selection["examples_per_rule"] + self.selection["tail_max"],
            "selection_strata_counts": dict(sorted(strata_counts.items())),
            "role_group_counts": dict(sorted(role_counts.items())), "rule_id_sample_counts": dict(sorted(rule_counts.items())),
            "rules_without_inventory_examples": [rule for rule, pool in self.examples.items() if not pool],
            "tail_strata_available": len(self.tail), "tail_strata_covered": len(set(self.tail) & covered),
            "uncovered_tail_strata": sorted(set(self.tail) - covered),
            "source_coverage": {s: sum(row["source_counts"][s] > 0 for row in rows) for s in ("vietjobs", "it_job_posting", "tinix")},
            "known_issue_categories": dict(sorted(Counter(issue for row in rows for issue in row["issue_categories"]).items())),
        }
