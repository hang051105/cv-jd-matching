"""Read only frozen title aggregates. Never open raw data or record Parquet."""

import json
from collections import Counter

from .errors import PipelineError
from .hashing import file_sha256
from .role_discovery import GROUPS

INPUT_NAMES = ("title_inventory.jsonl", "candidate_titles.jsonl")
SOURCES = ("vietjobs", "it_job_posting", "tinix")


def jsonl(path):
    with path.open(encoding="utf-8") as stream:
        for index, line in enumerate(stream, 1):
            try:
                value = json.loads(line)
                if not isinstance(value, dict):
                    raise ValueError("expected object")
                yield value
            except (ValueError, TypeError) as exc:
                raise PipelineError(f"{path.name} line {index}: {exc}") from exc


def validate_aggregate(row):
    if not isinstance(row.get("title_normalized"), str) or not row["title_normalized"]:
        raise PipelineError("Inventory title must be a nonempty string")
    counts = row.get("source_counts")
    if not isinstance(counts, dict) or set(counts) != set(SOURCES) or any(type(c) is not int or c < 0 for c in counts.values()):
        raise PipelineError("Invalid source counts")
    if type(row.get("total_count")) is not int or row["total_count"] < 1 or sum(counts.values()) != row["total_count"]:
        raise PipelineError("Invalid total title frequency")
    if not isinstance(row.get("raw_title_examples"), list) or any(not isinstance(v, str) for v in row["raw_title_examples"]):
        raise PipelineError("Invalid raw title examples")


def load_inputs(folder):
    manifest_path = folder / "summary.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (ValueError, OSError) as exc:
        raise PipelineError(f"Cannot read frozen Phase 4B.1 manifest: {exc}") from exc
    if not isinstance(manifest, dict):
        raise PipelineError("Phase 4B.1 manifest must be an object")
    if manifest.get("status") != "completed" or manifest.get("step") != "phase4b.1":
        raise PipelineError("A completed Phase 4B.1 manifest is required")
    hashes = {"summary.json": file_sha256(manifest_path)}
    for name in INPUT_NAMES:
        actual = file_sha256(folder / name)
        if actual != manifest.get("output_hashes", {}).get(name):
            raise PipelineError(f"Frozen Phase 4B.1 input hash mismatch: {name}; do not overwrite or silently repair it")
        hashes[name] = actual
    candidates = {}
    for row in jsonl(folder / "candidate_titles.jsonl"):
        validate_aggregate(row)
        title = row["title_normalized"]
        if title in candidates or row.get("candidate_status") not in {"STRONG", "POSSIBLE", "AMBIGUOUS"}:
            raise PipelineError("Duplicate candidate or invalid candidate status")
        if not isinstance(row.get("candidate_groups"), list) or not isinstance(row.get("candidate_signals"), list):
            raise PipelineError("Invalid candidate signals/groups")
        if any(group not in GROUPS for group in row["candidate_groups"]) or any(
                not isinstance(signal, dict) or not isinstance(signal.get("rule_id"), str) or not signal["rule_id"]
                for signal in row["candidate_signals"]):
            raise PipelineError("Invalid candidate group or rule ID")
        candidates[title] = row
    expected = sum(manifest["candidate_status_counts"][status]["titles"] for status in ("STRONG", "POSSIBLE", "AMBIGUOUS"))
    if len(candidates) != expected:
        raise PipelineError("Candidate count differs from frozen manifest")
    counts = Counter(row["candidate_status"] for row in candidates.values())
    if any(counts[s] != manifest["candidate_status_counts"][s]["titles"] for s in ("STRONG", "POSSIBLE", "AMBIGUOUS")):
        raise PipelineError("Candidate status counts differ from frozen manifest")
    return manifest, hashes, candidates
