"""The memory this process may actually use: inside a Slurm allocation the
node's total is a lie (psutil sees 250 GB while --mem was 48G). It comes from
the enforced cgroup limit, walking up the hierarchy and taking the tightest
bound (Slurm's step cgroup can be tighter than the job's), and falls back to
the machine's RAM outside one. The warm pool checks a worker's memory budget
against it (warm_pool/allocation.py, warm_pool/slurm.py)."""

from __future__ import annotations

import contextlib
import os

_UNLIMITED = 1 << 60  # cgroup v1 reports ~9.2e18 for "no limit"


def _cgroup_memory_limits(proc_cgroup: str = "/proc/self/cgroup", sysfs: str = "/sys/fs/cgroup") -> list[int]:
    """Every memory limit that applies to this process, from its own cgroup up
    to the root (cgroup v1 `memory.limit_in_bytes`, v2 `memory.max`). Works
    for Slurm (path /slurm/uid_N/job_N/...), docker (/docker/<id> or v2
    "0::/"), plain VMs (no limit → empty list); a container that namespaces
    /sys/fs/cgroup so the listed path doesn't exist just yields nothing.
    ``proc_cgroup`` and ``sysfs`` exist so tests can point at fixture trees."""
    limits: list[int] = []
    try:
        with open(proc_cgroup) as fh:
            lines = fh.read().splitlines()
    except Exception:
        return limits
    for line in lines:
        parts = line.split(":", 2)
        if len(parts) != 3:
            continue
        controllers, path = parts[1], parts[2]
        if controllers == "":  # cgroup v2 unified
            roots, fname = [sysfs], "memory.max"
        elif "memory" in controllers.split(","):
            roots, fname = [os.path.join(sysfs, "memory")], "memory.limit_in_bytes"
        else:
            continue
        for root in roots:
            p = path.rstrip("/")
            while True:
                try:
                    with open(os.path.join(root + p, fname)) as fh:
                        raw = fh.read().strip()
                    if raw != "max":
                        v = int(float(raw))
                        if 0 < v < _UNLIMITED:
                            limits.append(v)
                except (OSError, ValueError):
                    pass
                if not p:
                    break
                p = p.rsplit("/", 1)[0]
    return limits


def available_memory_bytes() -> int:
    """Tightest enforced memory limit, else physical RAM, else (nothing
    readable at all — never an exception) a conservative 8 GiB."""
    try:
        limits = _cgroup_memory_limits()
    except Exception:
        limits = []
    phys = 0
    with contextlib.suppress(Exception):
        phys = int(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES"))
    candidates = [v for v in [*limits, phys] if v > 0]
    return min(candidates) if candidates else 8 << 30
