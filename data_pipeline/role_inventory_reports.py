import csv

from .hashing import stable_json
from .role_discovery import GROUPS, STATUSES, discover

TOP_LIMIT = 100


def write_inventory_reports(stage, inventory, rules, *, progress=lambda message: None):
    progress("Building title inventory...")
    ordered = inventory.ordered()
    totals = inventory.statistics()
    statuses = {s: {"titles": 0, "source_rows": 0} for s in STATUSES}
    groups = {g: {"titles": 0, "source_rows": 0} for g in GROUPS}
    top = {g: [] for g in GROUPS}
    ambiguous, possible, conflicts = [], [], []
    distribution = {str(n): 0 for n in range(1, len(inventory.source_ids) + 1)}
    progress("Discovering candidate title signals...")
    with (stage / "title_inventory.jsonl").open("w", encoding="utf-8", newline="\n") as full, \
            (stage / "candidate_titles.jsonl").open("w", encoding="utf-8", newline="\n") as candidates, \
            (stage / "candidate_titles_review.csv").open("w", encoding="utf-8-sig", newline="") as review:
        writer = csv.writer(review)
        writer.writerow(["title_normalized", "total_count", *[f"{s}_count" for s in inventory.source_ids],
                         "candidate_status", "candidate_groups", "candidate_signals", "raw_title_examples"])
        for number, item in enumerate(ordered, 1):
            full.write(stable_json(item) + "\n")
            discovered = discover(item["title_normalized"], rules)
            status = discovered["candidate_status"]
            statuses[status]["titles"] += 1
            statuses[status]["source_rows"] += item["total_count"]
            distribution[str(sum(count > 0 for count in item["source_counts"].values()))] += 1
            candidate = {**item, **discovered}
            if status != "NONE":
                candidates.write(stable_json(candidate) + "\n")
                writer.writerow([item["title_normalized"], item["total_count"], *[item["source_counts"][s] for s in inventory.source_ids],
                                 status, stable_json(discovered["candidate_groups"]), stable_json(discovered["candidate_signals"]),
                                 stable_json(item["raw_title_examples"])])
            for group in discovered["candidate_groups"]:
                groups[group]["titles"] += 1
                groups[group]["source_rows"] += item["total_count"]
                if len(top[group]) < TOP_LIMIT:
                    top[group].append(candidate)
            for condition, target in ((status == "AMBIGUOUS", ambiguous), (status == "POSSIBLE", possible),
                                      (len(discovered["candidate_groups"]) > 1, conflicts)):
                if condition and len(target) < TOP_LIMIT:
                    target.append(candidate)
            if number % 10000 == 0:
                progress(f"  {number:,}/{len(ordered):,} unique titles processed")
    summary = {**totals, "candidate_status_counts": statuses, "candidate_group_counts": groups,
               "cross_source_title_distribution": distribution}
    progress("Writing reports...")
    lines = ["# Phase 4B.1 — Title inventory & candidate discovery", "",
             "**Candidate counts != final classified JD counts. No final KEEP/OUTSIDE decision.**", "",
             f"Total source rows: {totals['total_source_rows']:,}", f"Rows with title: {totals['rows_with_title']:,}",
             f"Missing-title rows: {totals['missing_title_rows']:,}",
             f"Unique nonmissing raw titles: {totals['unique_raw_titles']:,}",
             f"Unique normalized titles: {totals['unique_normalized_titles']:,}", "",
             "## Cross-source and missing-title summary", "",
             "| Source | Rows | With title | Missing | Unique raw | Unique normalized |", "|---|---:|---:|---:|---:|---:|"]
    for source, counts in totals["sources"].items():
        lines.append(f"| {source} | {counts['total_rows']} | {counts['rows_with_title']} | {counts['missing_title_rows']} | {counts['unique_raw_titles']} | {counts['unique_normalized_titles']} |")
    lines += ["", "Missing rows remain in title_records.parquet and missing_title_records.jsonl; no description fallback.", "",
              "| Number of sources sharing a normalized title | Unique titles |", "|---|---:|"]
    lines += [f"| {n} | {count} |" for n, count in distribution.items()]
    lines += ["", "## Discovery status counts", "", "| Status | Unique titles | Source rows |", "|---|---:|---:|"]
    lines += [f"| {s} | {v['titles']} | {v['source_rows']} |" for s, v in statuses.items()]
    lines += ["", "## Candidate group counts (overlapping, not final labels)", "",
              "| Candidate group | Unique titles | Source rows |", "|---|---:|---:|"]
    lines += [f"| {g} | {v['titles']} | {v['source_rows']} |" for g, v in groups.items()]
    lines += _table("Top normalized titles", ordered[:TOP_LIMIT])
    for group in GROUPS:
        lines += _table(f"Top candidate titles — {group}", top[group])
    lines += _table("Top possible / generic titles", possible)
    lines += _table("Top ambiguous titles", ambiguous)
    lines += _table("Multi-group conflicts", conflicts)
    lines += ["", "## Interpretation limits", "",
              "- Seed rules are incomplete and require human review; NONE does not mean outside scope.",
              "- Generic signals may have no candidate group. No role is inferred from programming language alone.",
              "- Explicit fullstack suppresses frontend/backend group suggestions only; signals remain auditable.",
              "- QA without software context is possible/ambiguous. Title-only discovery cannot resolve industry context.",
              "- Raw examples are the five lexicographically smallest distinct raw variants per normalized title.",
              "- Tables are capped at 100 titles each. JSONL/CSV contain the complete inventory/candidate set.",
              "- Review CSV preserves values; import title columns as text when opening in spreadsheet software."]
    (stage / "REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return summary


def _table(title, items):
    lines = ["", "## " + title, "", "| Normalized title | Count | Status | Candidate groups | Source counts |", "|---|---:|---|---|---|"]
    def cell(value):
        return str(value).replace("|", "\\|").replace("\r", " ").replace("\n", " ")
    for item in items:
        lines.append(f"| {cell(item['title_normalized'])} | {item['total_count']} | {item.get('candidate_status', '')} | {cell(', '.join(item.get('candidate_groups', [])))} | {cell(stable_json(item['source_counts']))} |")
    if not items:
        lines.append("| (none) | 0 | | | |")
    return lines
