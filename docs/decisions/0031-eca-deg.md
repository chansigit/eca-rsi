# 0031 The Wilcoxon DEG is our own eca-deg

Decided 2026-12-05 by the owner ("eca-deg v0.1.0 已经发布，可以接入 eca-rsi 了"; "这个可以用来加速所有的DEG计算"); the
plan was approved on 2026-12-03.

**Context.** Every DEG was scanpy's `rank_genes_groups` Wilcoxon test: at cross-sample and zoom-in with msp's numba
rank sums in place of scanpy's dense ranking (`msp.deg_logging`, scanpy's tables bit for bit), elsewhere scanpy's own.
From 2026-10-08 DEG pool requests took 44 % of the pool's CPU hours. A stage cut its comparisons into requests of 8
(fewer above 50,000 cells) with `max_in_flight_deg` of them in flight; each request paid a process start, a numba
warm-up and a hash of the shared buffers. The owner wrote eca-deg (github.com/chansigit/eca-deg): every comparison of
a clustering in one pass over the matrix, values compared as 0.01 fixed-point levels, ranks counted instead of
sorted, multithreaded, the same result for any number of threads.

**Decision.**
- `cellgraph.wilcoxon(X, labels, comparisons, names=, keep=, top_n=)` calls `eca_deg.wilcoxon` with scanpy's
  statistic (no tie correction: every threshold of the kernels was set on it), 100 levels per unit and a thread per
  CPU of the task, and returns the table `sc.get.rank_genes_groups_df` gave with `pts`. A reference is every other
  cell or a list of groups; `keep` leaves cells out without copying the matrix.
- It replaces every DEG: OSP's cluster markers and subcluster tool, msp's subcluster tool, the live DEG of the agent
  tools (`deg_frame`), the parent-core DEG of the fragment heatmap, the global and local tables of cross-sample and
  zoom-in (`compute_deg`: every resolution's tables in one call, below), zoom-in's stress test and lineage markers.
- A stage's comparisons are one pool request (`control.common.deg_batches`), on the stage's `deg_budget` CPUs; the
  1-CPU cap on DEG requests is gone. `max_in_flight_deg` stays a valid spec key and holds nothing back; since 0.5.0 it is optional and ignored, and `set-deg-limit` is gone.
- `msp.deg_logging` (the numba rank sums and scanpy's warning summary) is deleted, and so is the GPU path's
  rapids-singlecell DEG, which failed in every image since rapids-singlecell 0.17 (it needs `cupy.put_along_axis`):
  a GPU task runs eca-deg on its CPUs.

**Differences from scanpy.** Values that agree to two decimals tie. The group means are those of the levels, so the
log fold changes differ: on PBMC68k's integration (67,588 cells, 21,196 genes) by 1.1e-2 at most, 1e-3 where both
means exceed 0.01; scores by 0.03 at most (scores up to 120), the fractions of expressing cells not at all. Top 10
genes identical in all 40 clusters of resolutions 1 and 2, top 50 in 39 (49 of 50 in the other); at adjusted
p < 0.05, 3 of 360,332 and 3 of 487,508 cluster-gene pairs change sides. Every gene is tested (a gene no cell
expresses gets score 0, p 1, as it counted before); Benjamini-Hochberg runs over all genes, as before.

**Speed.** On those 67,588 cells (sh02-06n71, shared, 4 CPUs): 17 clusters against the rest 8.7-9.1 s with msp's
numba Wilcoxon, 0.30-0.65 s with eca-deg for every gene's table, 0.16-0.41 s for the top 50; the top 50 on 1 / 2 / 4
threads 0.40 / 0.26 / 0.16 s. Stage numbers: docs/history/PERF_20261204.md.

**Build.** Release v0.1.0 (commit 91b25a8) carries general wheels and one image wheel, `0.1.0+g91b25a8`; the science
lock pins the image wheel by its sha256 (INSTALL.md B.6). eca-deg reads CSR with sorted column indices;
`cellgraph.wilcoxon` sorts a matrix that is not.

**0.1.1** (owner 2026-12-05, release v0.1.1, commit 86bd84a, image wheel `0.1.1+g86bd84a`): a GPU engine with the
same bytes as the CPU, a result table about 3x faster, FreeBSD msun's exp/expm1/log2/erfc (the same bytes on every
machine and on the GPU), and fixes from an independent review, among them rows left uncounted when OpenMP granted
fewer threads than asked (0.1.0 too; ECA-RSI always asks for the task's CPUs). On Lymph_Node's integration (122,695
cells, 38 clusters against the rest, every gene: 1,600,864 rows, 4 CPUs) against 0.1.0: scores, fractions of
expressing cells and row order identical, the top 50 genes of every cluster identical, log fold changes and p values
differ in the last bits (at most 3.6e-15); the full table 2.67 -> 1.32 s, the top 50 1.03 -> 0.82 s; 1 and 4 threads
give identical tables. Its genes come as a Categorical; `cellgraph.wilcoxon` keeps returning strings.
`cellgraph.wilcoxon` runs on the GPU engine in a task the pool gave a GPU (`CUDA_VISIBLE_DEVICES` not empty: the
rapids backend), on the CPU otherwise. On an RTX 2080 Ti the GPU engine gives the CPU's table for Lymph_Node byte for byte,
the full table in 0.28 s against 0.39 s on 8 CPUs (docs/history/PERF_20261204.md).

**0.1.2** (2026-12-06, release v0.1.2, commit ad305eb, image wheel `0.1.2+gad305eb`; per its session): CPU and GPU
results 0.1.1's byte for byte (12 CPU and 48 L40S cases called as `cellgraph.wilcoxon` calls it), the same interface
and types. Faster on the CPU (K562, every cluster against the rest, per call: Milan 4 threads 1.90-1.95 -> 1.54-1.59 s,
Skylake-SP 4 threads 2.49-2.65 -> 2.36-2.46 s, Sapphire Rapids 64 threads 0.19 -> 0.14 s); the Python layer 3.2-3.4 ->
2.1 ms per call. On Rome, Milan and Skylake-SP its copy buffer is larger: at most +43 MB at 50,000 rows, +102 MB at
100,000, +358 MB near 350,000 (0 below 22,000). The DEG requests' reservation is unchanged (`from_deg_buffers`: 2 GiB plus
four copies of the input, at most the measured ceiling; since [0037](0037-memory-rules.md) 512 MiB plus 1.3 times the buffers, no ceiling); a request over it is retried at twice the memory. Its buffers ask for huge pages (madvise).

**0.1.3** (2026-12-06, release v0.1.3, commit c36be6b, image wheel `0.1.3+gc36be6b`; per its session): `wilcoxon()` and
`table()` give 0.1.2's bytes; new is `eca_deg.rank_genes_groups`, an entry with scanpy's arguments that writes scanpy's
`uns` record (ECA-RSI does not call it), and the result table's output pages are touched in parallel (K562's full table
on 8 threads 0.36-0.38 -> 0.31-0.34 s, the top 50 unchanged).

**One call per DEG stage** (2026-12-06, suggested by eca-deg's session, owner: how ECA-RSI calls eca-deg is ours to
build and check). A DEG stage called eca-deg four times on the same matrix: r1.0 and r2.0, each its global and its
local comparisons. Reading, binning and transposing the matrix is most of a call; counting is a small part. eca-deg
takes several groupings at once (codes as a cells x K array, one list of comparisons per column, since 0.1.1), so
`cellgraph.wilcoxon_sets` passes all of them in one call and `compute_deg` takes the stage's resolutions together
(`stages/common.py` `_deg_frames`); a table's `comparison` column tells a cluster's global and local tables apart.
TS-clean Fat (79,933 cells x 42,128 genes, 28 and 45 clusters, top 50 tables, EPYC 8224P dev node, 4 threads, two
alternated runs of three): four calls 1.24-1.34 s, one call 0.50-0.60 s; all 75 tables identical
(`pd.testing.assert_frame_equal`). The other DEG sites call eca-deg once per tool call or stage already (osp's and
msp's subcluster tools and `deg_frame` serve one agent request each). Run dir `runs/deg-onecall-20261206`.

**0.1.4** (2026-12-07, release v0.1.4, commit 6ce7735, image wheel `0.1.4+g6ce7735`, sha256 775a9887...bcbd; per its
session; owner: "dev上先接入"): the CPU engine is 0.1.3's; on the GPU the same bytes, faster (L40S, matrix in device
memory, median per call: K562 every cluster against the rest 0.153 -> 0.098 s, against the control 0.141 -> 0.100 s,
a TS-clean Fat round 0.105 -> 0.092 s): the statistics run on 32 lanes of a warp instead of lane 0, and device memory
comes from eca-deg's own pool, kept between calls. `cellgraph.wilcoxon_sets` gives that memory back after every GPU
call (`eca_deg.release_gpu_memory()`): the PCA, Harmony and UMAP that may follow in the same task need it more than
the next DEG call does (that call allocates afresh, as every call did before 0.1.4; not measured here).
