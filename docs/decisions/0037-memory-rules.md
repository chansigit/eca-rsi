# 0037 Memory rules size the compute steps; the spec's memory is no floor

Decided 2026-12-06 by the owner ("同意你推荐由规则决定内存", of two options: rules decide, or the spec stays a floor and
only the template's numbers shrink).

**Context.** Every pool request holds its memory from start to end, and memory a task holds without using it keeps
queued tasks out. The spec's budgets (8 GiB per sample, 12 GiB for cross-sample and zoom-in compute, finalize, merge,
subset, partition) were floors: the code only raised them. Replayed on the new code (docs/history/MEMORY_20261206.md),
most requests used a tenth to a half of them (a 893-cell lineage 596 MiB of 12 GiB), while four inputs came within
5 % of them or over (the 411,827-cell DEG was killed every time). Cell counts do not tell: PBMC68k's 67,588 cells
integrate in 2.0 GiB, TS Blood's 74,916 in 6.5 GiB.

**Decision.**
- **One rule per operation**, fixed MiB + MiB per unit of an input size the control side knows when it builds the
  request (`MEMORY_RULES`, `by_rule` in `ecarsi/stages/resources.py`): the sample's cells and bundle bytes, the sum of
  cells x median genes over the samples, the cell count in later rounds, the size of the file the step loads, the DEG
  buffers. Fitted so that every measured peak is at most 80 % of the rule.
- **The rule sets the memory**, below or above the spec. The budgets whose every operation has a rule may leave out
  `memory_mb` (`RULED_BUDGETS` in `ecarsi/control/dataset.py`), and the template does; a given value is ignored.
- **A request that asks for a GPU gets 1,280 MiB more** (the CUDA context and RAPIDS' libraries in host memory).
- **Unchanged:** tool calls (measured ceilings), osp finalize (twice the compute peak + 1 GiB), apply, the agents'
  preparations, release and ledger, organize; their budgets keep `memory_mb`. A request killed above its memory is
  retried at twice the memory. A request the pool already holds is replayed as saved.

**Consequences.**
- On the measured inputs the computes reserve about half as much (zoom-in compute 168 -> 66 GiB, per-sample 110 ->
  58 GiB, cross-sample 188 -> 118 GiB); the four tight ones get more.
- A dataset unlike the measured ones (deeper, larger) can be killed once and retried at twice the memory.
- The byte rules follow the file formats: a change to how a step writes its file (compression, dropped layers)
  needs its rule measured again. Zoom-in compute's was measured again for subsets without counts.
- The GPU allowance is held by a GPU-preferring request that runs on a CPU worker too.
