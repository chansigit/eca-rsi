"""Whether msp runs its graph, Harmony and DEG steps on the task's GPU."""

import os


def gpu_requested() -> bool:
    """``MSP_COMPUTE_GPU=1``: call sites pick their GPU implementation (Harmony; the graph is cellgraph's either way
    since 2026-12-08). Unset (default) is the CPU path, byte for byte. Numerics differ between the two -- accepted."""
    return os.environ.get("MSP_COMPUTE_GPU", "0") == "1"
