# CPU grants and memory reservations of the compute stages (2026-12-06)

The owner's goal is the shortest time to finish the task queue (2026-12-06): CPUs and memory a task holds without
using them keep queued tasks out. Measured on dev 43086bb (the 0.5.0 line: eca-pca 0.1.1, eca-deg 0.1.2, eca-doublet
0.1.0, eca-neighbors 0.0.2, eca-umap 0.1.2, eca-leiden 0.2.0, eca-harmony 0.2.4; frozen worktree `eca-rsi-grants`),
finished pool requests replayed as a worker runs them (`replay2.py`, threads = the grant, `taskset` to the first N
CPUs of the allocation, node-local numba cache warmed first). Scripts and outputs: `runs/cpu-grants-20261206/`
(`small.sh`, `big.sbatch`, `split.py`, `throughput.py`), `runs/speed-20261205/out/g-{warm,small-r1,small-r2,big}`.

- Small inputs (PBMC68k round 1): dev node sh04-18n31 (EPYC 8224P), 4 CPUs, load about 1, two rounds.
- Large inputs: normal node sh04-14n29 (EPYC 8224P), 8 CPUs, shared with other jobs (load 9-12 on 24 CPUs), one run.

Wall seconds by CPU grant; "engines" = the share of the 1-CPU wall time spent in our multithreaded engines (a stack
through cellgraph or an eca-* engine; the rest is single-threaded Python: reading, writing, figures, scanpy steps,
imports); peak RSS; today's reservation (spec budget of the gate spec, raised by `from_cells`, capped by
`MEASURED_CEILING_MB`).

| program (cells) | 1 CPU | 2 CPUs | 4 CPUs | 8 CPUs | engines | peak RSS | reserved |
|---|---|---|---|---|---|---|---|
| cross-sample compute, PBMC68k (67,588) | 80.6 / 74.4 | 59.9 / 55.2 | 49.0 / 53.5 | | 34-37 % | 2.0 GiB | 12 GiB |
| zoom-in compute, T cells (53,285) | 66.3 / 66.5 | 48.9 / 50.5 | 44.4 / 52.3 | | 36-37 % | 2.2 GiB | 12 GiB |
| zoom-in compute, NK (4,937) | 24.2 / 24.5 | 24.0 / 25.7 | 24.3 / 20.5 | | 4 % | 0.6 GiB | 12 GiB |
| per-sample compute (9,003) | 30.2 * | 25.6 / 25.3 | 27.1 / 32.3 | | 7-11 % | 1.1 GiB | 8 GiB |
| zoom-in DEG batch, T cells (30 comparisons) | 24.1 / 23.7 | 30.9 / 17.8 | 22.1 / 57.5 | | 2 % | 0.6 GiB | 4 GiB |
| cross-sample compute, Lymph_Node (122,695) | 157.8 | 116.3 | 114.1 | 95.8 | 33 % | 9.7 GiB | 16.5 GiB |
| cross-sample compute, five TS-clean organs (411,827) | 528.0 | 440.2 | 386.8 | 369.2 | 39 % | 37.8 GiB | 50.5 GiB |
| cross-sample DEG batch, the same (2 comparisons) | 25.9 | 27.1 | 28.1 | 26.0 | 32 % | 9.3 GiB | 7 GiB |
| zoom-in compute, Lymph_Node T_NK_ILC (60,443) | 96.4 | 82.8 | 71.4 | 78.8 | 26 % | 5.7 GiB | 12 GiB |

\* round 1's 50.0 s was the first per-sample run on the node (numba cache cold for osp).

- **More CPUs hardly help.** The engines are 26-39 % of the 1-CPU time of the large and medium programs and scale
  (cross-sample's graph and embedding are most of it: 150.6 s of 204.1 s at 411,827 cells on 1 CPU, 23.9 s on 8, of
  which eca-umap's layout 126.6 s, eca-neighbors' search 14.8 s, Leiden 7.7 s, the fuzzy graph 1.3 s; corrected 12-06
  from the same profile, `big-1.folded`: an earlier text gave it to standissect-lite, which lays out nothing and
  clusters fragments on the existing 2-D coordinates); the rest does not shrink with the grant (324-333 s at 411,827
  cells on 1-8 CPUs). Whatever the grant, 0.8-1.5 CPUs are busy. CPU-seconds held per task, 1 against 4 CPUs: PBMC68k
  cross-sample 77 against 205, Lymph_Node 158 against 456, 411,827 cells 528 against 1,547.
- **Small inputs and DEG gain nothing.** The NK lineage, per-sample and DEG take the same time on 1-4 CPUs. A DEG
  batch spends 0.2-0.5 s in eca-deg (T cells) and the rest importing scanpy (about 18 s, msp.integrate.deg imports it;
  on Xeon 5118 without the image's bytecode: the imports are 7.1 s on EPYC and 2.7 s with 0.5.0's bytecode,
  IMPORTS_20261206.md) and writing 30 result documents with two fsyncs each on Lustre (17-57 s, `files.save`).
- **Memory is reserved 1.3-20 times over.** The cell-count rule (`CELL_MB`, 0.12 MiB per cell, set in October on code
  that held 0.069-0.084) and the spec floors (12 GiB for cross-sample and zoom-in compute) reserve 12 GiB for a
  PBMC68k cross-sample compute that peaks at 2.0 GiB; at 411,827 cells 50.5 GiB for 37.8. Peak memory does not follow
  cells alone: PBMC68k (67,588 cells) peaks at 2.0 GiB, Lymph_Node (122,695) at 9.7 GiB.

Tasks per hour on one worker (`throughput.py`; concurrent tasks = min(CPUs // grant, memory // reservation)), today's
reservation against the measured peak + 25 %:

| | 16 CPUs / 32 GiB, 1 CPU | ... 4 CPUs | 32 CPUs / 256 GiB, 1 CPU | ... 4 CPUs |
|---|---|---|---|---|
| cross-sample PBMC68k | 93 / 557 | 140 / 281 | 975 / 1,486 | 561 / 561 |
| zoom-in T cells | 108 / 596 | 149 / 298 | 1,139 / 1,735 | 595 / 595 |
| zoom-in NK | 295 / 2,361 | 321 / 643 | 3,098 / 4,721 | 1,286 / 1,286 |
| per-sample | 477 / 1,907 | 485 / 485 | 3,815 / 3,815 | 970 / 970 |
| cross-sample Lymph_Node | 23 / 46 | 32 / 63 | 342 / 456 | 252 / 252 |

On a worker with 2 GiB per CPU memory decides how many tasks run, and fewer CPUs alone change nothing; on one with
8 GiB per CPU the CPUs decide, and 1 CPU runs 1.4-4 times the tasks of 4. A fixed grant by memory share was
rejected by the owner (a task must not be slower on an idle pool); done instead: memory by size rules (decision 0037,
MEMORY_20261206.md) and the memory share as a second HQ variant, used only when the whole grant is not free (0038).

## The DEG batch: imports and writes (done the same day, owner: "同意你的改法")

`msp/integrate/__init__.py` re-exported its submodules' names by importing all of them, so a DEG request, which needs
only `msp.integrate.deg` (compute_deg, load_deg_input), loaded the integration pipeline, the figures and scanpy too;
`msp.integrate.deg` imported scanpy at the top for `prepare_deg` alone. The package now resolves its names on first use
(PEP 562) and `prepare_deg` imports scanpy itself. `stages/common.deg_batch` writes its comparisons' documents side by
side (a thread each, at most 16): each waits on its fsyncs, not on the CPU. `deg.sh`, the T-cell batch (30
comparisons) on 1 CPU of a dev node, before (43086bb) and after, alternated, three rounds: 23.2 / 13.0 / 18.9 s
against 5.6 / 9.1 / 7.1 s; the import of msp's DEG names 7.5-11.0 s against 3.6 s; peak RSS 0.6 against 0.5 GiB;
the 30 tables identical byte for byte.
