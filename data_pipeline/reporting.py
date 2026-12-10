import base64
import json
import math
import os
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path


def recorded_at():
    return datetime.now(timezone.utc).isoformat()


def json_raw(value):
    """Tagged representations only for non-JSON raw sample values."""
    if isinstance(value, float) and not math.isfinite(value):
        return {"raw_type": "float", "value": repr(value)}
    if isinstance(value, (date, datetime)):
        return {"raw_type": type(value).__name__, "value": value.isoformat()}
    if isinstance(value, Decimal):
        return {"raw_type": "Decimal", "value": str(value)}
    if isinstance(value, bytes):
        return {"raw_type": "bytes", "base64": base64.b64encode(value).decode("ascii")}
    if isinstance(value, dict):
        return {key: json_raw(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [json_raw(item) for item in value]
    return value


def atomic_text(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    try:
        with temporary.open("w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def atomic_json(path, value):
    atomic_text(path, json.dumps(json_raw(value), ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def _cell(value):
    return str(value).replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def report(summary):
    lines = ["# Phase 4A — Source inspection", "", "Acquisition and schema inspection only.", "",
             "License notes are user supplied; not independently reverified.", ""]
    for source in summary["sources"]:
        lines += [f"## {source['id']}", "", f"- Rows: {source['row_count']:,}",
                  f"- Columns: {source['column_count']}", "- Hash verified: yes",
                  f"- Revision: `{source['revision']}`", f"- SHA-256: `{source['actual_sha256']}`",
                  f"- File: `{source['file']}` ({source['file_size']:,} bytes)",
                  f"- URL: {source['url']}", f"- License note (user supplied): {source['license_note']}",
                  "", "Configured fields: " + ", ".join(source["missing"]), "",
                  "### Full schema", "", "| Column | Native type |", "|---|---|"]
        lines += [f"| {_cell(c['name'])} | {_cell(c['type'])} |" for c in source["columns"]]
        lines += ["", "### Potential useful columns — user review needed", "",
                  "Unconfigured names/types only; no mapping or reliability inferred:", ""]
        lines += [f"- {_cell(c['name'])}: {_cell(c['type'])}" for c in source["unconfigured_columns_for_review"]] or ["- None"]
        lines += ["", "### Configured-field missingness", "", "| Field | Null | Blank | Missing ratio |", "|---|---:|---:|---:|"]
        lines += [f"| {_cell(name)} | {v['null_count']} | {v['blank_count']} | {v['missing_ratio']} |" for name, v in source["missing"].items()]
        lines += ["", f"Sampling: {source['sample_strategy']}. See samples.json (raw values).", ""]
    lines += ["## Limitations", ""] + ["- " + item for item in summary["limitations"]]
    return "\n".join(lines) + "\n"
