"""Durable JSON records on a shared filesystem: atomic publish, flock, content references.

Every part of eca-rsi hands its results over as files (decision 0004); these are the primitives they all use.
`save` publishes only after the contents and the directory are synced; `immutable` writes a record once;
`reference` / `verified` name a file by content. (`run_state` keeps the older, byte-different JSON format of
the organize manifests; their identities depend on it.)
"""
from contextlib import contextmanager
import fcntl
import functools
import hashlib
import json
import os
from pathlib import Path
import tempfile
import time


def read(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default

def save(path, value):
    """Publish only after file contents and the containing directory are synced."""
    path = Path(path)
    fd, temporary = tempfile.mkstemp(prefix="." + path.name, dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(value, stream, sort_keys=True, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        sync_directory(path.parent)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)

def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)

@contextmanager
def lock(path, blocking=True):
    """flock on the file at path, creating it, or on the directory itself when path is one.

    A directory lock costs no inode, but Lustre only enforces it within a node (measured
    2026-09-24: a directory flock held on one node was granted again on another, a file
    flock was not), so it fits only same-node arbitration such as an attempt's execution lock.
    """
    path = Path(path)
    if path.is_dir():
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
            yield _Fd(fd)
        finally:
            os.close(fd)
        return
    with path.open("a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
        yield stream

class _Fd:
    def __init__(self, fd):
        self._fd = fd

    def fileno(self):
        return self._fd

def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()

KEPT_BYTES = 8 << 20  # a file this big keeps its digest on disk beside it, for the next process (owner 2026-12-08)


def file_digest(path, keep=False):
    """SHA-256 of a file. A file is hashed once: the digest is kept under the file's inode, size, mtime and ctime when
    the mtime is over 3 s old, so a later write changes the key even where mtimes keep whole seconds (Lustre) and
    the writer's clock is a second off. Within a process in memory; with `keep` and a file of KEPT_BYTES or more also
    on disk, in `.<name>.sha256` beside it (a dot name, so no bundle lists it), for the processes after: each
    per-sample agent tool call re-hashed its whole sample, 0.65-2.1 s a call (docs/history/PERF_20261208.md). Only
    the bundles ask for `keep` (stages/common.py: sealed, publish_bundle, check_bundle, artifact), all alike, since
    the in-process memo keys on it: their files are ours, in the pool's request folders; inputs, images and
    binaries get no file beside them. A write changes the mtime or the ctime (which no user can set back) or the
    inode; what it no longer sees is bytes changed by the storage itself with the metadata unchanged."""
    s = os.stat(path)
    if time.time() - s.st_mtime <= 3:
        return _sha256(path)
    return _kept_digest(str(path), s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns,
                        bool(keep) and s.st_size >= KEPT_BYTES)


@functools.lru_cache(maxsize=4096)
def _kept_digest(path, dev, ino, size, mtime_ns, ctime_ns, keep):
    if not keep:
        return _sha256(path)
    key = [ino, size, mtime_ns, ctime_ns]  # not dev: a Lustre client may number the mount its own way
    kept = Path(path).with_name("." + Path(path).name + ".sha256")
    try:
        record = json.loads(kept.read_text())
        if record["stat"] == key:
            return record["sha256"]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    digest = _sha256(path)
    try:
        save(kept, {"stat": key, "sha256": digest})
    except OSError:  # a read-only directory (a published version, a display zone): hashed again next time
        pass
    return digest


def _sha256(path):
    result = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()

def reference(path, keep=False):
    path = Path(path).resolve(strict=True)
    return {"path": str(path), "sha256": file_digest(path, keep)}

def references(paths, keep=False):
    """reference() of several files, hashed side by side on the task's CPUs (reads and hashlib release the GIL)."""
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(len(os.sched_getaffinity(0))) as pool:
        return list(pool.map(lambda path: reference(path, keep), paths))

def verified(ref):
    if set(ref) != {"path", "sha256"} or not Path(ref["path"]).is_absolute():
        raise ValueError("Expected absolute artifact reference")
    if file_digest(ref["path"]) != ref["sha256"]:
        raise ValueError("Artifact changed: " + ref["path"])
    return read(ref["path"])

def immutable(path, value):
    """Write a record once; a later call must carry the same content.

    The lock only arbitrates the first write, so it is unlinked once the record is published
    (it used to stay: ~40 % of a run's files were empty locks). Whoever still holds or waits
    on the unlinked lock, and whoever creates a new one, reads the published record and only
    compares. The lock stays if the write fails, so no record-less lock is ever removed."""
    path = Path(path)
    old = read(path)  # published by atomic rename: complete or absent
    if old is None:
        guard = path.with_suffix(path.suffix + ".lock")
        with lock(guard):
            old = read(path)
            if old is None:
                save(path, value)
            guard.unlink(missing_ok=True)
    if old is not None and digest(old) != digest(value):
        raise ValueError("Conflicting durable content: " + str(path))
    return reference(path)
