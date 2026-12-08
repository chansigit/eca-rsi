"""file_digest keeps a digest per process only for files whose mtime is old enough that a later write must change it
(mtimes in whole seconds on Lustre), and with keep=True for large files also on disk beside them, for the next
process; references() hashes side by side and agrees with reference()."""
import hashlib
import json
import os
import time

from ecarsi import files
from ecarsi.files import _kept_digest, file_digest, reference, references


def test_fresh_files_are_hashed_every_time(tmp_path):
    path = tmp_path / "a.bin"
    path.write_bytes(b"x" * 4096)
    first = file_digest(path)
    path.write_bytes(b"y" * 4096)  # same size, likely the same mtime second
    assert first == hashlib.sha256(b"x" * 4096).hexdigest()
    assert file_digest(path) == hashlib.sha256(b"y" * 4096).hexdigest()


def test_old_files_are_hashed_once_until_written(tmp_path):
    path = tmp_path / "b.bin"
    path.write_bytes(b"x" * 4096)
    old = time.time() - 60
    os.utime(path, (old, old))
    misses = _kept_digest.cache_info().misses
    assert file_digest(path) == file_digest(path) == hashlib.sha256(b"x" * 4096).hexdigest()
    assert _kept_digest.cache_info().misses == misses + 1
    path.write_bytes(b"y" * 4096)  # a write sets the mtime to now: another key
    assert file_digest(path) == hashlib.sha256(b"y" * 4096).hexdigest()


def test_references_match_reference(tmp_path):
    paths = []
    for i in range(5):
        paths.append(tmp_path / f"{i}.bin")
        paths[-1].write_bytes(os.urandom(3 * 1024 * 1024 + i))
    assert references(paths) == [reference(p) for p in paths]


def test_large_files_keep_their_digest_beside_them_when_asked(tmp_path, monkeypatch):
    monkeypatch.setattr(files, "KEPT_BYTES", 4096)
    path, kept = tmp_path / "c.h5ad", tmp_path / ".c.h5ad.sha256"
    path.write_bytes(b"x" * 8192)
    old = time.time() - 60
    os.utime(path, (old, old))
    real = hashlib.sha256(b"x" * 8192).hexdigest()
    assert file_digest(path) == real and not kept.exists()  # inputs, images, binaries: nothing beside them
    assert reference(path, keep=True)["sha256"] == real
    record = json.loads(kept.read_text())
    assert record["sha256"] == real
    kept.write_text(json.dumps({**record, "sha256": "from-disk"}))  # a new process reads the record, not the file
    _kept_digest.cache_clear()
    assert file_digest(path, keep=True) == "from-disk"
    path.write_bytes(b"y" * 8192)  # a rewrite, its mtime then set to another old time: another key
    os.utime(path, (old - 10, old - 10))  # (the same mtime set back would differ only in the ctime, which two calls
                                          # inside one tick of the kernel's coarse clock share; found under xdist)
    _kept_digest.cache_clear()
    assert file_digest(path, keep=True) == hashlib.sha256(b"y" * 8192).hexdigest()
    assert json.loads(kept.read_text())["sha256"] == hashlib.sha256(b"y" * 8192).hexdigest()


def test_an_unwritable_directory_only_costs_a_hash(tmp_path, monkeypatch):
    monkeypatch.setattr(files, "KEPT_BYTES", 4096)
    def refuse(*args, **kwargs):
        raise PermissionError("read-only")
    monkeypatch.setattr(files, "save", refuse)
    path = tmp_path / "d.h5ad"
    path.write_bytes(b"z" * 8192)
    old = time.time() - 60
    os.utime(path, (old, old))
    assert file_digest(path, keep=True) == hashlib.sha256(b"z" * 8192).hexdigest()
    assert not (tmp_path / ".d.h5ad.sha256").exists()


def test_artifact_keeps_the_digest_of_a_large_bundle_file(tmp_path, monkeypatch):
    from ecarsi.stages.common import artifact
    monkeypatch.setattr(files, "KEPT_BYTES", 4096)
    path, kept = tmp_path / "integrated.h5ad", tmp_path / ".integrated.h5ad.sha256"
    path.write_bytes(b"x" * 8192)
    old = time.time() - 60
    os.utime(path, (old, old))
    bundle = {"files": {"integrated.h5ad": {"path": str(path), "sha256": hashlib.sha256(b"x" * 8192).hexdigest()}}}
    assert artifact(bundle, "integrated.h5ad") == path
    assert json.loads(kept.read_text())["sha256"] == bundle["files"]["integrated.h5ad"]["sha256"]
    path.write_bytes(b"y" * 8192)
    os.utime(path, (old - 10, old - 10))  # another old mtime, not the same one (see above)
    try:
        artifact(bundle, "integrated.h5ad")
    except ValueError:
        pass
    else:
        raise AssertionError("a rewritten artifact passed its check")
