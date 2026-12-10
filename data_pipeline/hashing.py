import hashlib
import json
from pathlib import Path


def stable_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(stable_json(value).encode("utf-8")).hexdigest()


def file_sha256(path, *, progress=lambda message: None):
    hasher = hashlib.sha256()
    total = 0
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            hasher.update(chunk)
            total += len(chunk)
            if total // (64 * 1024 * 1024) != (total - len(chunk)) // (64 * 1024 * 1024):
                progress(f"{total:,} bytes hashed")
    return hasher.hexdigest()


def code_fingerprint():
    root = Path(__file__).resolve().parent
    files = {p.name: file_sha256(p) for p in sorted(root.glob("*.py"))}
    for name in ("requirements-data.txt", "requirements-dev.txt", "requirements.txt"):
        files["../" + name] = file_sha256(root.parent / name)
    return {"sha256": digest(files), "files": files}
