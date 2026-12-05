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
  zoom-in (`compute_deg`: a resolution's tables in two passes), zoom-in's stress test and lineage markers.
- A stage's comparisons are one pool request (`control.common.deg_batches`), on the stage's `deg_budget` CPUs; the
  1-CPU cap on DEG requests is gone. `max_in_flight_deg` stays a valid spec key and holds nothing back.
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
