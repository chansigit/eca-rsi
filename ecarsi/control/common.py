"""What the stage workflows share: activity calls, waiting on pool requests, the stage query, the history
budget and the DEG fan-out of cross-sample and zoom-in. Workflows import from here, never from each other."""
import asyncio

from temporalio import workflow
from temporalio.exceptions import ApplicationError

SKIPPED_CELL_LIMIT = 0.10  # a stage whose skipped samples or lineages hold more of its input cells fails instead
# Continue as new past this many history events, at a point with nothing in flight. A Zoomin round
# reached 20-38k events; replaying that after a coordinator restart took 15-60 s against a 10 s
# workflow task timeout (63 zoom-ins stuck on 2026-09-23), and the cached copy of every such
# workflow is what filled the coordinators' memory (~50 MB each). Everything a stage does is
# idempotent -- content-addressed pool requests, saved session turns -- so a continued execution
# re-drives finished steps in a handful of events each.
HISTORY_LIMIT = 5000
def deg_batches(n):
    """The DEG requests of n comparisons: one request for all of them (decision 0031). eca-deg computes every
    comparison of a resolution in one pass over the matrix (seconds at 400,000 cells), so a second request would
    only pay a second process start and a second SHA pass over the shared buffers. Until 0.4.29 a request ran 8
    comparisons, fewer above 50,000 cells, with max_in_flight_deg of them in flight; that limit now has nothing
    to hold back."""
    return [list(range(n))] if n else []


async def run_degs(count, start, limit):
    """Cross-sample's and zoom-in's DEG fan-out: start(k) for k < count in order with at most limit()
    in flight (read at every start, so set_deg_limit applies at once); the results in k order."""
    pending, results, next_index = {}, {}, 0
    while next_index < count or pending:
        while next_index < count and len(pending) < limit():
            pending[asyncio.create_task(start(next_index))] = next_index
            next_index += 1
        done, _ = await workflow.wait(pending, return_when=asyncio.FIRST_COMPLETED)
        for task in sorted(done, key=lambda t: pending[t]):
            index = pending.pop(task)
            results[index] = await task
    return [results[i] for i in sorted(results)]


def handoff(path):
    """A stage document as a workflow may hold it: without the per-sample manifest.

    `read` used to return the whole file, and Temporal keeps every activity result in the
    workflow history and ships it again on every replay. inspected.json carries one entry
    per sample -- its QC summary and its full annotation proposal -- plus a reference to
    every figure, so it grows with the sample count: 2 KB for 14 Tabula Sapiens samples,
    4.3 MB for a 215-sample PanSci dataset. That is over Temporal's payload limit, and two
    mouse datasets failed at cross-sample on 2026-09-21 with PayloadsTooLarge.

    The workflows never needed any of it. They count the samples and branch on
    previous_round; every activity that wants the content reads the file itself, by path.
    So what enters history keeps each sample's name and size and drops the rest. Old
    histories hold the full document, which is a superset, so replay is unaffected."""
    from ..files import reference, verified
    doc = verified(reference(path))
    if isinstance(doc.get('samples'), list):
        doc['samples'] = [{k: s[k] for k in ('sample', 'n_cells') if k in s} if isinstance(s, dict) else s
                          for s in doc['samples']]
    doc.pop('files', None)
    return doc


async def call(fn, *args):
    from .coordinator import SHORT, activity_retry
    return await workflow.execute_activity(fn, args=args, start_to_close_timeout=SHORT, retry_policy=activity_retry(fn))


async def brake_if_asked(control):
    """The step brake (0022): `brake: step` in <unit>/loop_control.json ends the unit before its next child
    workflow or release, the way `pause_after_stage` ends it after a stage; nothing that runs is interrupted."""
    from .coordinator import before_child
    answer = await call(before_child, control)
    if answer.get('brake') == 'step':
        raise ApplicationError('PAUSED: loop_control brake step stopped the unit before its next step; '
                               'clear the brake and resume the dataset to continue', non_retryable=True)
    return answer


async def start_child(run, args, id, control=None):
    """Start a child workflow on the current version's queue (0022): `before_child` names it when that
    version's coordinators poll, else the child inherits this execution's queue as Temporal does by default.
    `control` is the unit directory whose loop_control.json may hold the step brake."""
    answer = await brake_if_asked(control)
    options = dict(id=id)
    if answer.get('task_queue'):
        options['task_queue'] = answer['task_queue']
    return await workflow.start_child_workflow(run, args=args, **options)


def stage_with_waits(owner):
    """A workflow's stage query: its stage plus why its pool requests wait (#18), e.g. 'DEG comparisons;
    waiting: infeasible: no worker that holds 4 cpus / 12288 MB has 7230 s left'."""
    waits = sorted(set(getattr(owner, '_waits', {}).values()))
    return '; '.join([getattr(owner, '_stage', 'created')] + ['waiting: ' + why for why in waits])


async def await_pool(spec, request):
    from .coordinator import check_pool
    waits = workflow.instance().__dict__.setdefault('_waits', {})
    try:
        while True:
            result = await call(check_pool, spec["pool_root"], request["id"], request["output"])
            if result["state"] == "ready":
                return result["path"]
            if result["state"] != "waiting":
                raise ApplicationError(f"{request['id']}: {result['state']}: {result.get('detail')}", non_retryable=True)
            if result.get("detail"):
                waits[request["id"]] = result["detail"]
            else:
                waits.pop(request["id"], None)
            await workflow.sleep(2)
    finally:
        waits.pop(request["id"], None)
