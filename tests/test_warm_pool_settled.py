"""The scheduler's settled set survives a restart."""
import json
import os
from pathlib import Path


def request(root, name, run, state="succeeded"):
    folder = root / "requests" / name
    attempt = folder / "a1"
    (attempt / "outputs").mkdir(parents=True)
    (folder / "request.json").write_text(json.dumps(dict(
        attempt_id="a1", submitted_at=0.0,
        spec=dict(request_id=name, operation_id="op", trace=dict(workflow_id="dataset/" + run)))))
    (attempt / "accepted.json").write_text(json.dumps(dict(started_at=0.0)))
    if state:
        (attempt / "receipt.json").write_text(json.dumps(dict(state=state, outputs=[])))
    return folder


def pool(tmp_path):
    root = tmp_path / "pool"
    (root / "requests").mkdir(parents=True, mode=0o700)
    os.chmod(root, 0o700)
    (root / "config.json").write_text("{}")
    return root


def test_settled_requests_survive_a_scheduler_restart(tmp_path, monkeypatch):
    """The set is a durable fact -- a receipt cannot be taken back -- so a fresh scheduler
    should not have to stat every folder in the pool before it can dispatch. The 2026-09-20
    handover paid 33 minutes and 1061 s of task delay for exactly that."""
    from ecarsi.warm_pool import backend
    root = pool(tmp_path)
    request(root, "a-1.prepare-x", "swahn")
    from ecarsi.warm_pool import state as pool_state
    plain = pool_state.read
    monkeypatch.setattr(backend, "read", lambda path, default=None: (
        {"hq": "hq", "executor": "py"} if Path(path).name == "config.json" else plain(path, default)))
    queue = backend.HyperQueue(root)
    assert queue.settled == set()
    queue.settled.add(("a-1.prepare-x", 12345))
    queue._persist_settled()
    assert backend.HyperQueue(root).settled == {("a-1.prepare-x", 12345)}
