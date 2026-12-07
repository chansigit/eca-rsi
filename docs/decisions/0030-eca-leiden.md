# 0030 Leiden is our own eca-leiden

Decided 2026-12-04/05 by the owner (eca-leiden v0.1.0 released 2026-12-04; "eca-leiden你有没有整合进来提到原先leiden";
"注意一定要充分利用eca-umap, eca-leiden 这些包里面的多线程特性"); the fast mode is the owner's choice of 2026-12-04.

**Context.** In 0.4.29 `cellgraph.leiden` and `cellgraph.leiden_search` called igraph's Leiden (two iterations, one
thread) on scanpy's graph (0027), and standissect-lite called leidenalg on a kNN graph of the UMAP that a Python loop
turned into an igraph graph. The owner wrote eca-leiden (github.com/chansigit/eca-leiden): Leiden in C++ on a CSR
matrix, multithreaded, with a fast mode (the default: several threads do not repeat their labels, one thread does)
and a deterministic mode (the same labels for any number of threads), `leiden_many` for several resolutions sharing
the threads, and a `Workspace` a search reuses between calls.

**Decision.**
- `cellgraph.leiden` runs one resolution with `eca_leiden.leiden` and several with `leiden_many`;
  `cellgraph.leiden_search` (msp's overcluster: the doublet clusters and zoom-in's stress rule) reuses one `Workspace`.
  Iterations `eca_leiden.default_iterations(r)` (2 below resolution 1, 3 from 1), the caller's seed, a thread per CPU
  of the task (`cellgraph.threads()`), the mode `cellgraph.LEIDEN_DETERMINISTIC` (False: the fast mode).
  `uns[key]` keeps scanpy's layout: resolution, random_state, n_iterations, and the modularity from
  `eca_leiden.quality`.
- standissect-lite's `umap_leiden_partition` builds its kNN graph with scikit-learn on the task's threads,
  symmetrises it with `maximum` and clusters it with eca-leiden; msp passes cellgraph's threads and mode. Its
  fragments are no longer label-compatible with the original standissect (leidenalg).
- The graph Leiden reads is built by eca-umap since the same release (0029): `eca_umap.fuzzy_graph` on brisc's
  neighbours, scanpy's UMAP-weighted graph bit for bit.

**Speed.** One resolution on PBMC68k's integration graph (67,588 cells; sh02-06n71, shared): igraph 3.5-4.6 s, the
fast mode 0.22-0.32 s on 4 threads and 0.40-0.62 s on 2, the deterministic mode 0.30-0.43 s and 0.44-0.66 s. Three
resolutions: one after another 0.81 s, `leiden_many` 0.66 s (4 threads). Modularity of the fast mode ≥ igraph's at
resolutions 0.3 / 1 / 2 / 8 (0.8850 / 0.7750 / 0.6883 / 0.5160 against 0.8823 / 0.7747 / 0.6868 / 0.5141); the
deterministic mode 0.8748 / 0.7760 / 0.6888 / 0.5177. The whole cross-sample compute of PBMC68k: 150 s before this
release's three changes (graph, Leiden, the adjustText cap), 66-73 s after, on 4 CPUs of an EPYC 8224P
(docs/history/PERF_20261204.md).

**Consequences.** Labels change as a seed does: on the replayed PBMC68k cross-sample stage the clusters agree with
0.4.29's at ARI 0.84 / 0.91 / 0.66 (resolutions 0.3 / 1 / 2), where igraph against itself at another seed gives 0.94 at
resolution 1 and 0.60 at 2. In the fast mode the labels also depend on the CPUs a task gets, and every result built
on them follows: the same replayed requests on 2 and 4 CPUs gave 1,200 and 1,274 cells proposed for removal before
annotation, and on the NK lineage (4,937 cells), whose strongest over-cluster sits at the stress rule's threshold
(6 panel genes against 5), 166 stress cells on 2 CPUs and none on 4. Ten runs
of each (`leiden_spread.py`, the same inputs, only the over-clustering's Leiden varied) show that the seed alone swings
these results: on one thread seeds 0-9 give 0-189 NK stress cells, 0-559 T-cell stress cells and 73-321 cells in
cross-sample doublet clusters, the deterministic mode's seeds 0-204, 93-545 and 0-476. At one seed the thread count
also shifts which result comes up, in no fixed direction: seed 0 gave 77-99 doublet-cluster cells in 8 of 10 runs on
2 threads and 291-364 in 9 of 10 on 4; no T-cell stress cells in 2 of 10 runs on 2 threads and in 7 of 10 on 4. Two
runs on the same 4 CPUs agree at ARI 0.95 / 0.92 / 0.81 / 0.69 (resolutions 0.3 / 1 / 2 / 8). The deterministic mode
gives a seed one result on any CPU count (NK 74, T 98, doublets 246 on 1, 2 and 4 threads) for about 0.1 s more per
call and does not narrow the seeds' spread; the owner kept the fast mode (2026-12-05: "还是用快速模式"). Released
runs are not redone.

**Build.** Release v0.1.0 (commit 7d7b48c) carries general wheels (also on PyPI) and one image wheel,
`0.1.0+g7d7b48c`, built for the compute image's glibc; the science lock pins it by its sha256 (INSTALL.md B.6).
Since 2026-12-06 the lock pins v0.2.0's image wheel, `0.2.0+gf6c2e1e` (commit f6c2e1e): the fast mode's code is
unchanged (single-thread labels 0.1.0's bit for bit on 18 cases); the deterministic mode, not used, changed its labels
to match a GPU mode (`eca_leiden.gpu`, not used).
Since 2026-12-06 (later) it pins v0.2.1's, `0.2.1+g031acf1` (commit 031acf1; per its session): before labels are
numbered, a cluster that is not connected (by its edges of positive weight) is split into its connected pieces, in
every mode on CPU and GPU; only runs that had such a cluster change (3 of 84 on its seven test graphs, modularity
+0.000001 to +0.000003), the rest give 0.2.0's labels bit for bit, at 1-3 % more CPU time. `eca_leiden.gpu.available()`
is False on compute capability 6.x cards (TITAN Xp, P100), where 0.2.0 crashed; ECA-RSI does not use the GPU mode.
Since 2026-12-07 it pins v0.2.2's, `0.2.2+gf42d3bb` (commit f42d3bb, sha256 3a3028fd...32f5; per its session): the
union-find of 0.2.1's split had a thread race in its last step that now and then left one cell as a cluster of its own
(seen on an L40S, LiveJournal graph, deterministic mode: 2,492 clusters instead of 2,491 in 1-2 of 8-12 calls; the CPU
code had the same window, never seen); the last step now only reads up to the root and writes the cell's own entry.
A call the race did not hit gives 0.2.1's labels bit for bit; one it hit loses only the extra single-cell cluster.
Interface and defaults unchanged.
