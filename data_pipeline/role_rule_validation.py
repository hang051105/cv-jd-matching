"""Build a bounded, initially unlabelled review set from frozen title aggregates."""

import csv
import os
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from .errors import PipelineError
from .hashing import code_fingerprint, file_sha256
from .reporting import atomic_json, atomic_text, recorded_at
from .role_rule_proposals import load_proposed_rules, propose_title
from .role_validation_inputs import jsonl, load_inputs, validate_aggregate
from .role_validation_outputs import HUMAN_FIELDS, review_report, write_review
from .role_validation_sampling import ValidationSelector


@contextmanager
def validation_lock(data):
    data.mkdir(parents=True, exist_ok=True)
    lock = data / ".phase4b2.lock"
    try:
        stream = lock.open("x", encoding="utf-8")
    except FileExistsError as exc:
        raise PipelineError(f"Validation lock exists: {lock}; do not delete another process's lock") from exc
    try:
        with stream:
            stream.write(f"pid={os.getpid()} started={recorded_at()}\n")
        yield
    finally:
        lock.unlink(missing_ok=True)


def protect_human_review(path):
    if not path.exists():
        return
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not set(HUMAN_FIELDS) <= set(reader.fieldnames or []):
            raise PipelineError("Existing review CSV has an unknown schema; refusing to overwrite")
        if any(any((row.get(field) or "").strip() for field in HUMAN_FIELDS) for row in reader):
            raise PipelineError("Human labels/notes already exist; refusing to overwrite the review CSV")


def run_role_rule_validation(data, *, progress=lambda message: None):
    data = Path(data).resolve()
    folder = data / "role_filter"
    destination = folder / "validation"
    summary_path = destination / "summary.json"
    with validation_lock(data):
        # A rerun must never erase user labels or its existing audit marker.
        protect_human_review(destination / "title_rule_validation.csv")
        try:
            atomic_json(summary_path, {"status": "running", "step": "phase4b.2", "recorded_at": recorded_at()})
            progress("[4B.2] loading Phase 4B.1 inventory...")
            manifest, hashes, candidates = load_inputs(folder)
            config_path = data / "config/role_title_rules_v2.json"
            config, rules = load_proposed_rules(config_path)
            config_hash = file_sha256(config_path)
            progress("[4B.2] analyzing known rule conflicts...")
            selector = ValidationSelector(config["selection"], [rule.rule_id for rule in rules])
            progress("[4B.2] applying proposed title-rule v2 metadata...")
            seen, matched_candidates, row_count = set(), set(), 0
            for item in jsonl(folder / "title_inventory.jsonl"):
                validate_aggregate(item)
                title = item["title_normalized"]
                if title in seen:
                    raise PipelineError("Duplicate normalized title in frozen inventory")
                seen.add(title)
                row_count += item["total_count"]
                current = candidates.get(title)
                if current:
                    for name in ("total_count", "source_counts", "raw_title_examples"):
                        if item[name] != current[name]:
                            raise PipelineError(f"Candidate/inventory mismatch: {title}")
                    matched_candidates.add(title)
                enriched = {**item, "current_candidate_status": current["candidate_status"] if current else "NONE",
                            "current_candidate_groups": current["candidate_groups"] if current else [],
                            "current_candidate_signals": current["candidate_signals"] if current else [],
                            **propose_title(title, rules)}
                selector.add(enriched)
                if len(seen) % 10000 == 0:
                    progress(f"[4B.2] {len(seen):,} unique titles examined (no source records)")
            if len(seen) != manifest["unique_normalized_titles"] or row_count != manifest["rows_with_title"] or matched_candidates != set(candidates):
                raise PipelineError("Frozen inventory totals/candidate coverage differ from manifest")
            progress("[4B.2] selecting high-frequency validation titles...")
            progress("[4B.2] selecting ambiguous titles...")
            progress("[4B.2] deterministic stratified tail sampling...")
            rows, statistics = selector.finish()
            for name, expected in hashes.items():
                if file_sha256(folder / name) != expected:
                    raise PipelineError(f"Frozen input changed during validation: {name}")
            if file_sha256(config_path) != config_hash:
                raise PipelineError("Proposed rules changed during validation")
            with TemporaryDirectory(prefix=".title-validation-", dir=destination) as temporary:
                stage = Path(temporary)
                progress("[4B.2] writing human review CSV...")
                write_review(stage / "title_rule_validation.csv", rows)
                atomic_text(stage / "REPORT.md", review_report(statistics, config, rules))
                names = ("title_rule_validation.csv", "REPORT.md")
                output_hashes = {name: file_sha256(stage / name) for name in names}
                protect_human_review(destination / "title_rule_validation.csv")
                for name in names:
                    os.replace(stage / name, destination / name)
                summary = {"status": "completed", "step": "phase4b.2", "recorded_at": recorded_at(),
                           "phase4b1_input_hashes": hashes,
                           "phase4b1_manifest_output_references": manifest["output_hashes"],
                           "rule_config_sha256": config_hash, "rule_version": config["version"],
                           "code_fingerprint": code_fingerprint(), "output_hashes": output_hashes,
                           "selection_policy": config["selection"], "selection_statistics": statistics,
                           "limitations": ["Proposed title metadata only, not final classification.",
                                           "Only title_inventory.jsonl, candidate_titles.jsonl and their manifest are read; other v1 hashes are references only.",
                                           "No precision/recall before human labels. Deliberately stratified review is not unbiased evaluation.",
                                           "V2 rules need validation; no full general NLP negation or industrial ontology.",
                                           "Mandatory inclusions are uncapped; uncovered optional strata/rules are reported.",
                                           "CSV and report deterministic for fixed inputs/config/code; recorded_at is run-specific."]}
                atomic_json(summary_path, summary)
        except BaseException as exc:
            atomic_json(summary_path, {"status": "interrupted" if isinstance(exc, (KeyboardInterrupt, SystemExit)) else "failed",
                                       "step": "phase4b.2", "recorded_at": recorded_at(), "error": f"{type(exc).__name__}: {exc}"})
            raise
    progress("[4B.2] completed")
    return summary
