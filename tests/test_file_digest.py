"""file_digest keeps a digest per process only for files whose mtime is old enough that a later write must change it
(mtimes in whole seconds on Lustre); references() hashes side by side and agrees with reference()."""
import hashlib
import os
import time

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
