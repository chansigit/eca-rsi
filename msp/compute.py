"""Whether msp runs its graph, Harmony and DEG steps on the task's GPU."""

import os


def gpu_requested() -> bool:
    """``MSP_COMPUTE_GPU=1``: call sites pick their rapids-singlecell / GPU implementation. Unset (default) is the
    CPU path, byte for byte. Numerics differ between the two -- accepted."""
    return os.environ.get("MSP_COMPUTE_GPU", "0") == "1"
