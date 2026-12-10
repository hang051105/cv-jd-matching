import os
from pathlib import Path
from urllib.request import Request, urlopen

from .errors import PipelineError
from .hashing import file_sha256


def acquire(source, raw_root, *, offline=False, progress=lambda message: None, opener=urlopen):
    """Caller holds the single-writer lock. Return path plus verified digest."""
    path = Path(raw_root) / source.id / f"dataset.{source.format}"
    if path.exists():
        progress("cache found; verifying SHA-256...")
        actual = file_sha256(path, progress=progress)
        if actual != source.sha256:
            raise PipelineError(f"{source.id}: cached SHA-256 mismatch; expected {source.sha256}, actual {actual}; retained {path}")
        progress("SHA-256 verified; reusing cache")
        return path, actual
    if offline:
        raise PipelineError(f"{source.id}: cache missing in offline mode: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(path.suffix + ".part")
    if part.exists():
        raise PipelineError(f"{source.id}: pre-existing partial retained; inspect manually: {part}")
    created = False
    try:
        progress("downloading to .part...")
        with part.open("xb") as output:
            created = True
            total = 0
            with opener(Request(source.url, headers={"User-Agent": "CV-JD-SourceInspection/1"}), timeout=60) as response:
                for chunk in iter(lambda: response.read(1024 * 1024), b""):
                    output.write(chunk)
                    total += len(chunk)
                    if total // (32 * 1024 * 1024) != (total - len(chunk)) // (32 * 1024 * 1024):
                        progress(f"{total:,} bytes downloaded")
            output.flush()
            os.fsync(output.fileno())
        progress("download finished; verifying SHA-256...")
        actual = file_sha256(part, progress=progress)
        if actual != source.sha256:
            raise PipelineError(f"{source.id}: downloaded SHA-256 mismatch; expected {source.sha256}, actual {actual}")
        if path.exists():
            raise PipelineError(f"{source.id}: destination appeared; refusing overwrite: {path}")
        part.rename(path)
        progress("SHA-256 verified; raw cache published")
        return path, actual
    except (KeyboardInterrupt, SystemExit):
        raise
    except Exception as exc:
        if isinstance(exc, PipelineError):
            raise
        raise PipelineError(f"{source.id}: acquisition failed: {exc}") from exc
    finally:
        if created:
            part.unlink(missing_ok=True)
