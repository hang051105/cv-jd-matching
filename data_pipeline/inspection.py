import os
from contextlib import contextmanager
from pathlib import Path

from .acquisition import acquire
from .config import load_sources
from .errors import PipelineError
from .hashing import code_fingerprint, file_sha256
from .readers import inspect_source
from .reporting import atomic_json, atomic_text, recorded_at, report

LIMITATIONS = [
    "No corpus cleaning, content hashes, frequency tables, deduplication, unified corpus, role filtering or mining.",
    "Only configured fields are scanned for missingness and sampled; other fields expose schema metadata only.",
    "Unconfigured columns require user review before future mapping; LLM-derived annotations are not ground truth.",
    "CSV empty/whitespace cells count as blank; literal NA/null strings are not inferred nulls.",
    "Parquet nulls include NaN; string blankness uses Arrow Unicode whitespace trimming. No text is rewritten.",
    "Samples are deterministic manual inspection examples, not an accuracy/evaluation dataset.",
    "Raw files must not be modified concurrently. Size/mtime checks guard changes during inspection.",
    "Only a completed summary with matching output hashes identifies a valid set of reports.",
    "License notes are supplied by the user, not independently reverified.",
]


@contextmanager
def inspection_lock(data):
    data.mkdir(parents=True, exist_ok=True)
    lock = data / ".phase4a.lock"
    try:
        stream = lock.open("x", encoding="utf-8")
    except FileExistsError as exc:
        raise PipelineError(f"Lock exists: {lock}. Do not delete until you confirm no old inspection process is running.") from exc
    try:
        with stream:
            stream.write(f"pid={os.getpid()} started={recorded_at()}\n")
        yield
    finally:
        lock.unlink(missing_ok=True)


def run_inspection(data, *, offline=False, progress=lambda message: None):
    data = Path(data).resolve()
    destination = data / "inspection"
    summary_path = destination / "summary.json"
    with inspection_lock(data):
        try:
            atomic_json(summary_path, {"status": "running", "step": "phase4a", "recorded_at": recorded_at()})
            config = data / "config/sources.json"
            sources = load_sources(config)
            summary = {"status": "completed", "step": "phase4a", "config_sha256": file_sha256(config),
                       "code_fingerprint": code_fingerprint(), "sources": [], "limitations": LIMITATIONS}
            samples = {}
            for index, source in enumerate(sources, 1):
                progress(f"[{index}/{len(sources)}] {source.id}")
                def detail(message):
                    progress("  " + message)
                path, actual = acquire(source, data / "raw", offline=offline, progress=detail)
                before = path.stat()
                profile, selected = inspect_source(path, source, progress=detail)
                after = path.stat()
                if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                    raise PipelineError(f"{source.id}: raw file changed during inspection")
                summary["sources"].append({"id": source.id, "revision": source.revision,
                                           "expected_sha256": source.sha256, "actual_sha256": actual,
                                           "file": path.relative_to(data).as_posix(), "file_size": after.st_size,
                                           "url": source.url, "license_note": source.license_note, **profile})
                samples[source.id] = selected
            progress("Writing inspection report...")
            atomic_json(destination / "samples.json", samples)
            atomic_text(destination / "REPORT.md", report(summary))
            summary["output_hashes"] = {name: file_sha256(destination / name) for name in ("REPORT.md", "samples.json")}
            summary["recorded_at"] = recorded_at()
            atomic_json(summary_path, summary)
        except BaseException as exc:
            status = "interrupted" if isinstance(exc, (KeyboardInterrupt, SystemExit)) else "failed"
            atomic_json(summary_path, {"status": status, "step": "phase4a", "recorded_at": recorded_at(),
                                       "error": f"{type(exc).__name__}: {exc}"})
            raise
    progress("Completed.")
    return summary
