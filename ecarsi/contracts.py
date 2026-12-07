"""The JSON files two subsystems share (decision 0004): the fields a writer must put in and a reader
may rely on -- only those; a field nobody else reads stays out, so older files keep passing. \
The writer checks before it writes and the reader after it reads, so a change on one side
fails at the other's door with the field named, not stages later as a KeyError.

A file names its version in `schema`; a file without one is version 1, as written before this module
existed. Publications are immutable and resumed runs rewrite them byte for byte, so they stay unstamped
version 1 until a version 2 is needed. To change a file's fields, add the next version here, make the
readers accept both, then make the writer stamp it.
"""
from numbers import Real as NUMBER

REF = dict  # {"path": ..., "sha256": ...}
COUNTS = {"n_input": int, "n_survived": int, "n_removed": int}
STATE = ("complete", "incomplete")
TURN_OUTCOMES = ("success", "timeout", "provider_error", "incomplete_submission", "worker_setup_timeout",
                 "local_error", "worker_lost")

KINDS = {
    # <display zone>/display.json: written by ecarsi.display.sync, read by Periscope's display-root scan
    "display/1": {"name": str, "collection": str, "dataset": str, "run": str, "source": str, "work": str},
    # <unit>/01-per-sample/publication.json: control/persample, read by cross-sample and release
    "per-sample/1": {"state": STATE, "samples": list, "failed_samples": list, "partition_exclusions": REF, **COUNTS},
    # <unit>/rounds/roundNN/{02-cross-sample,03-zoom-in}/publication.json: control/crosssample, control/zoomin
    "stage/1": {"state": STATE, "input": REF, "files": dict, "result": REF, **COUNTS},
    # <unit>/rounds/roundNN/publication.json: the round's decision (control/dataset), read by release
    "round/1": {"round": int, "stats": dict, "cross_sample": REF, "zoom_in": REF},
    # <unit>/publication.json: the released unit (control/dataset), read by release and the dataset step
    "unit/1": {"state": STATE, "unit": dict, "per_sample": REF, "rounds": list, "final": REF,
               "forced_release": bool, "reason": str, **COUNTS},
    # <run>/publication.json: the dataset (control/dataset)
    "dataset/1": {"state": STATE, "dataset_id": str, "units": list, "failed_units": list, "forced_release": bool, **COUNTS},
    # <pool>/requests/<id>/<attempt>/receipt.json: the pool worker, read by status() for control, agents and Periscope
    "receipt/1": {"state": ("succeeded", "failed", "cancelled"), "outputs": list},
    # <bridge>/turns/<turn>/result.json, or a pool turn attempt's result.json: ecarsi.agent.dispatch.perform and
    # ecarsi.agent.runner, read by ecarsi.agent.dispatch when it settles the attempt
    "turn/1": {"outcome": TURN_OUTCOMES, "worker": dict},
    # <pool>/requests/<id>/request.json: warm_pool.state.submit and retry, in whichever version submits; read by the
    # shared workers (decision 0019)
    "pool-request/1": {"spec": dict, "digest": str, "attempt_id": str, "runtime": dict, "runtime_digest": str,
                       "submitted_at": NUMBER},
    # <bridge>/requests/<id>/dispatch-<n>.json: the shared bridge (ecarsi.agent.dispatch); read by the runner or pool
    # task that runs the turn on the request's version
    "turn-plan/1": {"request": dict, "model": dict, "adapter_sha256": str, "timeout_seconds": NUMBER},
    # <run>/degraded/*.json: ecarsi.degraded, read by release and Periscope
    "degraded/1": {"what": str, "error": str, "at": int, "id": str},
    # <ECA-PP output>/identify_columns/result.json: eca-pp identify-columns (another repository), read by
    # stages.upstream; `sample_unit` (0.5.4) is checked against stages.upstream.SAMPLE_UNITS there
    "eca-pp-identify-columns/1": {"step": ("identify_columns",), "columns": dict},
}


def check(kind: str, record) -> dict:
    """`record` if it meets the version of `kind` it names (none: 1); otherwise ValueError naming every problem."""
    if not isinstance(record, dict):
        raise ValueError(f"{kind}: not a JSON object")
    version = record.get("schema", f"{kind}/1")
    if version.split("/")[0] != kind or version not in KINDS:
        raise ValueError(f"{kind}: unknown schema {version!r}")
    problems = []
    for field, expected in KINDS[version].items():
        value = record.get(field)
        if field not in record:
            problems.append(f"{field} missing")
        elif isinstance(expected, tuple) and value not in expected:
            problems.append(f"{field} is {value!r}, not one of {expected}")
        elif not isinstance(expected, tuple) and not isinstance(value, expected):
            problems.append(f"{field} is {type(value).__name__}, not {expected.__name__}")
    if problems:
        raise ValueError(f"{version}: " + "; ".join(problems))
    return record

# The files the shared components and the versions both write or read (decision 0019). Update the shared side
# first: a version may write a version above 1 of these only once the shared components know it.
SHARED = ("pool-request", "receipt", "turn", "turn-plan")


def unknown_to(shared_kinds, kinds=KINDS) -> list:
    """The versions of the shared files these contracts know that `shared_kinds` (the shared components' KINDS) do
    not. Version 1 always passes: a file without `schema` is version 1, and a reader older than its contract reads it
    as before."""
    return sorted(k for k in kinds if k.split("/")[0] in SHARED and not k.endswith("/1") and k not in shared_kinds)
