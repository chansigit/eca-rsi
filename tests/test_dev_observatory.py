import json
from pathlib import Path
import tempfile
import unittest

from ecarsi.observatory import resource_history, snapshot, summarize_resources, task_timeline, worker_inventory


def put(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))


class ObservatoryTest(unittest.TestCase):
    def test_every_attempt_of_a_retried_task_is_kept_in_order(self):
        """The journal is append-only, so a retry does not replace its failure: both lines stay, and
        the monitor shows the failure that happened as well as the success that followed it."""
        with tempfile.TemporaryDirectory() as directory:
            pool = Path(directory) / "pool"
            worker = pool / "workers" / "w-1"
            worker.mkdir(parents=True)
            import time as _t
            from datetime import datetime, timezone
            now = _t.time()
            day = datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%d")
            lines = [
                {"request_id": "r", "attempt_id": "a1", "operation": "osp.compute", "state": "failed",
                 "submitted_at": now - 300, "started_at": now - 290, "finished_at": now - 280,
                 "error": "MemoryError: RSS", "worker_id": "w-1", "dataset_id": "d"},
                {"request_id": "r", "attempt_id": "a2", "operation": "osp.compute", "state": "succeeded",
                 "submitted_at": now - 200, "started_at": now - 190, "finished_at": now - 100,
                 "worker_id": "w-1", "dataset_id": "d"},
            ]
            (worker / f"tasks-{day}.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines))

            rows = snapshot(Path(directory), temporal_port=0)["pool_requests"]
            self.assertEqual(sorted(r["state"] for r in rows), ["failed", "succeeded"])
            self.assertEqual({r["id"] for r in rows}, {"r"})

    def test_dataset_pages_cover_history_before_task_limit(self):
        rows = [dict(id=f"d{d}-t{t}", operation="organize.prepare", state="succeeded",
                     submitted_at=d * 30 + t + 1, started_at=d * 30 + t + 1,
                     finished_at=d * 30 + t + 2,
                     trace=dict(dataset_id=f"dataset-{d}", workflow_id=f"run-{d}", unit_id="organize.prepare"))
                for d in range(100) for t in range(30)]
        seen = set()
        for page in range(10):
            result = task_timeline(rows, [], 0, 4000, dataset_page=page)
            self.assertEqual(result["dataset_total"], 100)
            self.assertFalse(result["truncated"])
            names = {t["trace"]["dataset_id"] for t in result["tasks"]}
            self.assertEqual(len(names), 10)
            self.assertFalse(seen & names)
            seen.update(names)
        self.assertEqual(len(seen), 100)
        limited = task_timeline(rows, [], 0, 4000, limit=20, dataset_page=0)
        self.assertTrue(limited["truncated"])
        self.assertEqual(len({t["trace"]["dataset_id"] for t in limited["tasks"]}), 10)
        self.assertEqual(task_timeline(rows, [], 0, 4000, dataset="dataset-99", dataset_page=9)["dataset_page"], 0)

    def test_inventory_retains_departed_workers_and_distinguishes_same_host_budgets(self):
        with tempfile.TemporaryDirectory() as directory:
            pool = Path(directory)
            for worker, job, times in (("a", "11", [950, 980]), ("b", "12", [975]),
                                       ("old", "10", [50])):
                folder = pool / "workers" / worker
                put(folder / "identity.json", dict(worker_id=worker, host="shared-host",
                    slurm_job_id=job, cpu_ids=[0, 1], memory_mb=1024))
                samples = [dict(worker_id=worker, host="shared-host", observed_at=t,
                    cpu_ids=[0, 1], cpu_percent=20 + i * 40, memory_used_bytes=2**30,
                    memory_total_bytes=4 * 2**30, gpus=[]) for i, t in enumerate(times)]
                (folder / "1970-01-01.jsonl").write_text(
                    "".join(json.dumps(s) + "\n" for s in samples) + '{"observed_at":')
            tasks = [dict(id="active", worker_id="a", state="cancel_requested", cpus=1,
                          memory_mb=512, started_at=940, finished_at=None),
                     dict(id="done", worker_id="a", cpus=2, memory_mb=1024,
                          started_at=920, finished_at=930)]
            cache = {}
            workers = worker_inventory(pool, tasks, 1000, cache)
            a, b, old = workers
            self.assertTrue(a["reporting"] and b["reporting"])
            self.assertFalse(old["reporting"])
            self.assertEqual(old["last_seen"], 50)
            self.assertEqual(a["mean_5m"]["cpu_percent"], 40)
            self.assertEqual(a["current"]["cpu_percent"], 60)
            self.assertIsNone(a["current"]["gpu_percent"])
            self.assertEqual(a["reserved_cpus"], 1)
            self.assertEqual(a["reserved_memory_mb"], 512)
            self.assertEqual([w["slurm_job_id"] for w in workers], ["11", "12", "10"])
            self.assertEqual(worker_inventory(pool, tasks, 1000, cache), workers)
            legacy = worker_inventory(pool, tasks + [dict(id="legacy", host="old-host",
                worker_id=None, submitted_at=1, started_at=2, finished_at=3)], 1000, cache)[-1]
            self.assertTrue(legacy["history_only"])
            self.assertEqual(legacy["last_activity"], 3)
            self.assertIsNone(legacy["last_seen"])

    def test_gpu_registration_is_distinct_from_detection_and_usage(self):
        with tempfile.TemporaryDirectory() as directory:
            pool = Path(directory)
            folder = pool / "workers/a"
            put(folder / "identity.json", dict(worker_id="a", host="gpu-host", cpu_ids=[0],
                gpu_ids=["GPU-a"], allocation={"allocated_tres": "cpu=1,gres/gpu=1"}))
            device = dict(uuid="GPU-a", name="Test GPU", memory_total_mb=24576,
                          memory_used_mb=6144, utilization_percent=80)
            (folder / "1970-01-01.jsonl").write_text(json.dumps(dict(worker_id="a", host="gpu-host",
                observed_at=980, cpu_ids=[0], gpus=[device])) + "\n")
            task = dict(worker_id="a", started_at=975, gpu_ids=["GPU-a"])
            worker = worker_inventory(pool, [task], 1000, {})[0]
            self.assertEqual(worker["gpu_ids"], ["GPU-a"])
            self.assertEqual(worker["gpu_devices"], [device])
            self.assertEqual(worker["reserved_gpus"], 1)
            self.assertEqual(worker["current"]["gpu_memory_percent"], 25)

    def test_generic_timeline_window_filter_limit_and_resources(self):
        pool = [{"id": f"task-{i}", "operation": "per-sample.compute", "state": "succeeded",
                 "trace": {"workflow_id": f"osp/{i}", "dataset_id": f"dataset-{i}",
                           "unit_id": "per-sample.compute"},
                 "submitted_at": i + 1, "started_at": i + 2, "finished_at": i + 3,
                "host": "node-a", "worker_id": "worker-a", "cpu_ids": [7]}
                for i in range(300)]
        pool[42]["trace"]["depends_on"] = ["task-41"]
        timeline = task_timeline(pool, [], 0, 400, limit=2000)
        self.assertEqual(timeline["total"], 300)
        self.assertFalse(timeline["truncated"])
        self.assertEqual(timeline["tasks"][42]["trace"]["dataset_id"], "dataset-42")
        self.assertEqual(timeline["tasks"][42]["trace"]["depends_on"], ["task-41"])
        self.assertEqual(timeline["tasks"][42]["worker_id"], "worker-a")
        self.assertEqual(task_timeline(pool, [], 0, 400, "dataset-42")["total"], 1)
        self.assertTrue(task_timeline(pool, [], 0, 400, limit=20)["truncated"])
        self.assertEqual(task_timeline(pool, [], 100, 110)["total"], 13)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "workers/worker-a/1970-01-01.jsonl"
            path.parent.mkdir(parents=True)
            path.write_text('{"observed_at": 2, "host": "node-a", "worker_id": "worker-a", "cpu_percent": 25, '
                            '"memory_used_bytes": 50, "memory_total_bytes": 100, '
                            '"gpus": [{"utilization_percent": 40, "memory_used_mb": 30, "memory_total_mb": 100}]}\n')
            rows = resource_history(Path(directory), 0, 10)
            self.assertEqual(rows[0]["cpu_percent"], 25)
            summary = summarize_resources(rows, 0, 10)[0]
            self.assertEqual((summary["memory_percent"], summary["gpu_percent"],
                              summary["gpu_memory_percent"]), (50, 40, 30))
            with path.open("a") as stream:
                stream.write('{"observed_at": 4')
            cache = {}
            self.assertEqual(len(resource_history(Path(directory), 0, 10, cache)), 1)
            with path.open("a") as stream:
                stream.write(', "host": "node-a", "worker_id": "worker-a"}\n')
            self.assertEqual(len(resource_history(Path(directory), 0, 10, cache)), 2)

    def test_the_monitor_reads_journals_and_never_the_request_tree(self):
        """The rule, at the place it is most tempting to break: everything the status shows comes
        from a record its owner wrote, so `requests/` is never *listed*. (The active index names the few
        attempts in flight, and those folders are read directly -- bounded by what is running, not by
        what has ever run.) Listing it cost 142,258 stat calls to find the recent few, 83 seconds on
        a cold process, on the metadata server the coordinators poll. A prompt in an unlisted tree
        also cannot leak."""
        import os as _os
        import time as _t
        from datetime import datetime, timezone

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pool, bridge = root / "pool", root / "bridge"
            put(pool / "scheduler.json", {"state": "stopped", "observed_at": 1})
            put(bridge / "summary.json", {"counts": {"reply_saved": 3}})
            # A request tree that must never be touched, holding something that must never be shown.
            put(pool / "requests/sample.prepare/request.json",
                {"attempt_id": "a", "submitted_at": 2, "spec": {"brief": "private prompt"}})
            put(bridge / "requests/sample.plan/result.json", {"transcript": "private transcript"})

            now = _t.time()
            day = datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%d")
            worker = pool / "workers" / "w-1"
            worker.mkdir(parents=True)
            (worker / f"tasks-{day}.jsonl").write_text(json.dumps(
                {"request_id": "sample.prepare", "operation": "organize.prepare", "state": "succeeded",
                 "submitted_at": now - 60, "started_at": now - 50, "finished_at": now - 40,
                 "worker_id": "w-1", "host": "node", "dataset_id": "d", "peak_rss_bytes": 42}) + "\n")

            real = _os.scandir
            walked = []

            def watched(path=".", *args, **kwargs):
                if "requests" in Path(path).parts:
                    walked.append(str(path))
                return real(path, *args, **kwargs)

            _os.scandir = watched
            try:
                result = snapshot(root, temporal_port=0)
            finally:
                _os.scandir = real

            self.assertEqual(walked, [], f"the request tree was walked: {walked}")
            self.assertEqual(result["pool_requests"][0]["state"], "succeeded")
            self.assertEqual(result["pool_requests"][0]["peak_rss_bytes"], 42)
            self.assertNotIn("private prompt", json.dumps(result))
            self.assertNotIn("private transcript", json.dumps(result))


if __name__ == "__main__":
    unittest.main()


def test_release_rows_read_a_batch_directory(tmp_path):
    from ecarsi.observatory import release_rows, render_releases
    dataset = tmp_path / "Organ"
    unit = dataset / "units" / "organ"
    put(unit / "per-sample.json", {"n_input": 100, "n_removed": 30, "n_survived": 70})
    put(unit / "rounds/round01/publication.json", {"stats": {"removed": 7, "n_in": 70, "frac": 0.1}})
    put(unit / "release/needs_review.json", [{"kind": "removed"}, {"kind": "low_confidence"}, {"kind": "removed"}])
    put(unit / "publication.json", {"n_input": 100, "n_survived": 63, "forced_release": False, "reason": "converged",
                                     "per_sample": {"path": str(unit / "per-sample.json")},
                                     "rounds": [{"path": str(unit / "rounds/round01/publication.json")}]})
    put(dataset / "publication.json", {"dataset_id": "TS / Organ", "state": "complete", "units": [{"path": str(unit / "publication.json")}]})
    rows = release_rows([tmp_path])
    assert rows[0]["osp_removed"] == 30 and rows[0]["rounds"][0]["frac"] == 0.1 and rows[0]["review"] == {"removed": 2, "low_confidence": 1}
    assert "TS / Organ" in render_releases(rows) and "30%" in render_releases(rows)


def test_token_rows_sum_saved_replies_per_dataset(tmp_path):
    from ecarsi.observatory import token_rows, render_tokens
    bridge = tmp_path / "bridge"
    def turn(name, dataset, tokens_in, tokens_out, state="reply_saved"):
        put(bridge / "requests" / name / "request.json", {"spec": {"trace": {"dataset_id": dataset,
            "workflow_id": ("persample/run-" + dataset[-1].lower() + "-" + "0" * 20)}}})
        put(bridge / "requests" / name / "result.json", {"state": state, "response": {
            "usage": {"tokens_in": tokens_in, "tokens_out": tokens_out}, "model": {"model": "m"}}})

    turn("osp-a.turn-0", "TS / A", 100, 10)
    turn("cross-a.turn-0", "TS / A", 50, 5)
    turn("osp-b.turn-0", "TS / B", 30, 3)
    turn("osp-b.turn-1", "TS / B", 999, 99, state="failed")
    rows = token_rows(bridge)
    assert [(r["run"], r["dataset"], r["turns"], r["tokens_in"], r["tokens_out"]) for r in rows] == [
        ("run-a", "TS / A", 2, 150, 15), ("run-b", "TS / B", 1, 30, 3)]
    assert rows[0]["kinds"] == {"osp": 1, "cross": 1} and "TOTAL" in render_tokens(rows) and "180" in render_tokens(rows)

    def test_a_capped_worker_view_drops_tasks_but_never_a_worker(self):
        """A global cap cuts the oldest tasks, and with them whole lanes: a worker that finished its
        last task early in the window vanishes from a page whose only job is to show every worker.
        Each lane keeps its own most recent share instead."""
        def task(request_id, worker, start):
            return {"id": request_id, "operation": "compute", "state": "succeeded", "worker_id": worker,
                    "host": "node", "submitted_at": start, "started_at": start, "finished_at": start + 1,
                    "trace": {"workflow_id": "w", "dataset_id": "d", "unit_id": "u"}}
        rows = [task(f"early-{i}", "quiet", 100 + i) for i in range(2)]
        rows += [task(f"late-{i}", "busy", 500 + i) for i in range(50)]

        result = task_timeline(rows, [], 0, 1000, limit=10)
        lanes = {t["worker_id"] for t in result["tasks"]}
        self.assertEqual(lanes, {"quiet", "busy"})       # the quiet worker survived the cap
        self.assertEqual(result["total"], 52)
        self.assertTrue(result["truncated"])
        self.assertEqual(result["per_lane"], 5)
        self.assertEqual(sum(t["worker_id"] == "busy" for t in result["tasks"]), 5)
        self.assertEqual([t["id"] for t in result["tasks"] if t["worker_id"] == "busy"],
                         [f"late-{i}" for i in range(45, 50)])   # the most recent, not the oldest


def test_node_productivity_is_standard_work_from_the_journals():
    from ecarsi.ui.control import productivity
    now = 10_000.0
    def job(host, secs):
        return dict(host=host, operation="deg", trace={"dataset_id": "d"}, cpus=1, state="succeeded",
                    started_at=now - 300 - secs, finished_at=now - 300)
    tasks = [job("fast", 60)] * 4 + [job("slow", 180)] * 2   # same work, slow takes 3x as long
    tasks.append(dict(job("fast", 60), operation="agent.call"))
    fast, slow = productivity(tasks, {"fast": 2, "slow": 2}, now)
    # standard cost = mean of 4x60 and 2x180 = 100 core-s per task
    assert (fast["tasks_done_15m"], fast["earned_core_hours_15m"] * 3600) == (4, 400)
    assert round(fast["speed_15m"], 2) == 1.67 and round(slow["speed_15m"], 2) == 0.56


def test_productivity_and_timeline_reports_read_the_journals_on_the_command_line(tmp_path):
    import json, time
    from ecarsi.observatory import productivity_rows, render_productivity, timeline_rows, render_timeline
    now = time.time()
    journal = tmp_path / "pool" / "workers" / "w1"
    journal.mkdir(parents=True)
    line = dict(request_id="ds-aaaa.deg-1", attempt_id="a", operation="zoom-in.deg", state="succeeded",
                dataset_id="ds", workflow_id="zoom-in/ds-aaaa", unit_id="zoom-in.deg", worker_id="w1", host="node1",
                submitted_at=now - 100, started_at=now - 90, finished_at=now - 30, duration_s=60, cpus=2, memory_mb=64)
    (journal / time.strftime("tasks-%Y-%m-%d.jsonl", time.gmtime(now))).write_text(json.dumps(line) + "\n")
    rows = timeline_rows(tmp_path, hours=1)
    assert [r["id"] for r in rows] == ["ds-aaaa.deg-1"] and rows[0]["host"] == "node1"
    assert not timeline_rows(tmp_path, hours=1, host="other") and timeline_rows(tmp_path, hours=1, dataset="ds")
    text = render_timeline(rows)
    assert "node1" in text and "zoom-in.deg" in text and "    60" in text
    prod = productivity_rows(tmp_path)
    assert prod[-1]["host"] == "POOL" and prod[-1]["tasks_done_15m"] == 1
    assert "node1" in render_productivity(prod) and "POOL" in render_productivity(prod)


def test_a_retried_budget_kill_is_not_a_failed_task_on_the_node_table():
    import time
    from ecarsi.ui.control import productivity
    now = time.time()
    def row(rid, state, t):
        return {"id": rid, "operation": "zoom-in.deg", "state": state, "host": "n1", "cpus": 1,
                "started_at": t - 10, "finished_at": t, "trace": {"dataset_id": "ds"}}
    tasks = [row("deg-1", "failed", now - 300), row("deg-1", "succeeded", now - 100),   # killed, retried, done
             row("deg-2", "failed", now - 200)]                                          # failed for good
    table = {r["host"]: r for r in productivity(tasks, {"n1": 8}, now)}
    assert table["n1"]["tasks_failed_4h"] == 1 and table["n1"]["tasks_done_4h"] == 1
