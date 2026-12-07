# 0029 The UMAP layout is our own eca-umap

Decided 2026-12-04 by the owner ("你帮我也吧rsi里面的umap换成这个"; earlier, 2026-12-03: integration only with the
owner's approval, after eca-umap was as fast as it could be made).

**Context.** Since 0.4.23 (0027) brisc laid out the UMAP on the CPU from brisc's own neighbours, one thread; below
`cellgraph.MIN_CELLS` cells and on a GPU worker scanpy's (umap-learn) or rapids-singlecell's layout ran. The owner
wrote eca-umap (github.com/chansigit/eca-umap, MIT): umap-learn 0.6's new layout (the recursive initialization and
Adam) in C++, multithreaded, with kernels per CPU family chosen at run time, the same layout for any number of
threads. Its defaults are the owner's choices of 2026-12-04: a start 0.15 times umap-learn's (the compact look of
the 0.5 layout; at umap-learn's start loosely tied groups were thrown 7-10 times their spread away), 500 epochs up
to 10,000 cells and 1200 above (where the sweep of 19 datasets stopped changing the local structure). Its
experiments, quality against umap-learn and brisc, and speed are in the repository's `docs/experiments.md`.

**Decision.** `cellgraph.umap_layout(rep, connectivities)` calls `eca_umap.umap` with scanpy's connectivities (the
graph Leiden clusters, so both read one graph), min_dist 0.5 (scanpy's default, as before), eca-umap's own epochs,
seed 0, one thread per CPU of the task (pinned when that is every CPU of the task). It is the layout on every path:
`cellgraph.graph` (OSP's clustering, MSP's integration and so zoom-in's), MSP's and OSP's small-input fallback
(scanpy's graph), and a GPU task (RAPIDS builds the graph, the layout runs on the CPU). brisc keeps the PCA, the
neighbour search and cxds; OSP's workaround for three cells (random start, umap-learn's spectral start needs more
nodes) is gone, eca-umap lays out any n ≥ 3.

**Build.** The release v0.1.0 (commit ad41cef) carries general manylinux_2_28 wheels (also on PyPI) and one image
wheel, `0.1.0+gad41cef`, built in python:3.12-trixie, the compute image's base; the science lock pins the image
wheel by its sha256 (INSTALL.md B.6). Since 2026-12-06 the lock pins v0.1.2's image wheel, `0.1.2+g40daf5d`: the CPU
results are 0.1.0's bit for bit; 0.1.1 added a GPU layout (`device="cuda"`, not used) and refuses invalid input,
0.1.2 ranks the negative samples on every thread above 200,000 cells (PanSci kidney, 439,000 cells, 16 threads:
27.0 -> 11.4 s) and stops a layout between epochs when a Python signal handler raises. 0.1.3 (commit 22f3874, pinned
2026-12-06) lays out the same bits as 0.1.2 (12 layouts on Rome and Skylake, per its session); Skylake-SP runs the
generic AVX-512 kernel, 6-16 % faster on a Xeon Gold 5118 (PanSci kidney, 8 threads, 37.4 -> 31.5 s), and the fuzzy
graph's transpose runs on all threads.

**Consequences.** The layout changes as a seed does, a little more compact than brisc's. What reads it: zoom-in's
islands (`lineage_islands.csv`), standissect's fragments (MSP's `fragments_*.csv`; the small ones are tested for
upstream drops, doublets and mitochondrial reads, and a hit proposes their removal) and the figures the agents see.
On PBMC68k's cross-sample graph (67,588 cells, 0.4.29's clusters, seeds 0-2 of each) both give 5 islands of nearly
the same sizes, fragments 31-36 (brisc) against 32-38, cells in minor fragments 16,532-24,006 against 16,357-26,157.
In the replayed stage the fragment tests proposed no removal either way, and the cells proposed for removal before
annotation were the same 1,184. On five datasets of eca-umap's `docs/experiments.md` (1200 epochs against brisc)
islands 3 / 1 / 6 / 5 / 5 against 4 / 1 / 5 / 5 / 4, fragments 23 / 13 / 28 / 14 / 49 against 24 / 13 / 26 / 21 /
47. Released runs are not redone; a restart from cross-sample gets the new layout.

**Speed.** brisc's layout ran on one thread whatever the task held. On a Xeon Gold 5118 (sh02-06n71, shared): PBMC68k
cross-sample (67,588 cells, 4 CPUs) 27.9 s with brisc, 9.0-9.7 s with eca-umap; one PBMC68k library in per-sample
(9,003 cells, 2 CPUs) 3.7-4.4 s against 1.2 s. eca-umap's own measurements (Rome, 16 threads): 0.45-2.63 s for
17,756-122,695 cells. Details: docs/history/PERF_20261204.md.

**The graph too** (owner 2026-12-05: "用 eca_umap.fuzzy_graph 替代 scanpy 建图。 肯定要的"). `cellgraph.graph` builds the
UMAP-weighted graph with `eca_umap.fuzzy_graph(idx, dist, fix_self_nn=True)` on brisc's neighbours, on the task's
threads, instead of `sc.pp.neighbors` with those neighbours: the same connectivities bit for bit (PBMC68k at k 15
and 30, 5,000 cells, 150 cells at k 15 and at k 200 > n, 400 duplicated cells), 0.09 s against scanpy's 4.5 s
warm and 16-34 s in a new process (umap-learn's and pynndescent's imports and numba compilation). The record in
`uns['neighbors']` is scanpy's, so PAGA and a restricted Leiden read it unchanged.

**Amended 2026-12-06 (0.5.0).** No size floor: below 100 cells the layout is eca-umap's too (`cellgraph.MIN_CELLS` is gone, see 0027).
