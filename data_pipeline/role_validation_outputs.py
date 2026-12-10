import csv

from .hashing import stable_json
from .role_discovery import GROUPS

HUMAN_FIELDS = ("human_decision", "human_role_group", "human_notes")
COLUMNS = ("title_normalized", "total_count", "vietjobs_count", "it_job_posting_count", "tinix_count",
           "current_candidate_status", "current_candidate_groups", "current_candidate_signals",
           "proposed_title_shape", "proposed_groups", "proposed_rule_ids", "proposed_strength", "qa_context",
           "review_reason", "selection_stratum", "raw_title_examples", "proposed_signals", *HUMAN_FIELDS)


def write_review(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=COLUMNS)
        writer.writeheader()
        for row in rows:
            values = {name: row[name] for name in COLUMNS if name in row}
            values.update({source + "_count": row["source_counts"][source] for source in ("vietjobs", "it_job_posting", "tinix")})
            values.update(dict.fromkeys(HUMAN_FIELDS, ""))
            writer.writerow({name: stable_json(value) if isinstance(value, (list, dict)) else value for name, value in values.items()})


def review_report(statistics, config, rules):
    lines = ["# Phase 4B.2 — Proposed title rules / human validation", "",
             "No precision/recall is available until USER labels validation rows.", "",
             "Proposals and title-shape metadata are not final role classification.", "",
             f"Total validation titles: {statistics['total_validation_titles']}",
             f"High-frequency candidate titles (source-row count >= 5): {statistics['high_frequency_titles']}",
             f"All current ambiguous titles: {statistics['ambiguous_titles']}",
             f"Mandatory unique titles: {statistics['mandatory_unique_titles']}",
             f"New tail titles: {statistics['tail_added_titles']}",
             f"Configured upper bound including mandatory titles: {statistics['upper_bound']}", "",
             "## Human labels", "",
             "Leave a row undecided until reviewed. Allowed human_decision values:",
             "TARGET, NON_TARGET, NEED_DESCRIPTION, MULTI_ROLE, BAD_OR_AGGREGATED_TITLE.",
             "For TARGET, human_role_group must be exactly one of: " + ", ".join(GROUPS) + ".",
             "For other decisions leave human_role_group blank; use human_notes for rationale.",
             "Do not resolve uncertain cases by reading source descriptions in this phase.", "",
             "All human fields are initially blank. Import CSV text columns as text in Excel.", "",
             "## Selection interpretation", "",
             "Mandatory inclusions are never capped. Remaining low-frequency candidates are stratified jointly by",
             "v1 rule ID, status, group and exact source-presence combination. Stable SHA-256 selects examples.",
             "Rule-level examples also search NONE titles in the full frozen title inventory to cover v2 additions.",
             "Overlapping reasons/strata count a title more than once; the CSV has one row per title.",
             "This deliberately stratified set is not an unbiased corpus evaluation set.", ""]
    for heading, key in (("Selection strata", "selection_strata_counts"), ("Proposed role groups", "role_group_counts"),
                         ("Rule sample counts", "rule_id_sample_counts"), ("Source coverage (titles)", "source_coverage"),
                         ("Known issue categories", "known_issue_categories")):
        lines += ["## " + heading, "", "| Item | Titles |", "|---|---:|"]
        lines += [f"| {name.replace('|', '/')} | {count} |" for name, count in statistics[key].items()]
        lines.append("")
    lines += ["## Uncovered strata/rules", "", f"Tail strata covered: {statistics['tail_strata_covered']}/{statistics['tail_strata_available']}",
              "Uncovered tail strata: " + stable_json(statistics["uncovered_tail_strata"]),
              "Rules without matching inventory examples: " + stable_json(statistics["rules_without_inventory_examples"]), "",
              "## Proposed rules (not validated)", ""]
    lines += [f"- {rule.rule_id} ({rule.rule_type}, {rule.group or 'context'}): {rule.reason}" for rule in rules]
    lines += ["", "Only direct negation, explicit teaching/industrial context and conservative role-context/title-shape patterns are proposed.",
              "No place-name blacklist, no generic language-to-role mapping, no seventh target group, no automatic human labels."]
    return "\n".join(lines) + "\n"
