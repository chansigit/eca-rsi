# 0027 The kernels compute their embedding, graph, clusters and doublet scores with brisc

Decided 2026-11-30 by the owner ("都可以换"; the package is still in development and need not keep a fixed method;
Leiden has no gold standard, similar results are enough; QC metrics need not stay in OSP's PCA), after a measurement
of the tabula-sapiens-clean batch and a benchmark of brisc 0.2.6 (github.com/briscverse/brisc, a multithreaded
Cython toolkit) on its data.

**Context.** In the 27 organs of tabula-sapiens-clean (1.02 M cells) neighbours, Leiden and UMAP took 35-42 % of
the integration and zoom-in compute, and QC (Scrublet with exact neighbours, DecontX, a coarse Leiden) 58 % of OSP's.
On Lymph_Node (122,695 cells, the same Harmony embedding, 4 threads) brisc took 44 s where scanpy took 164 s for PCA,
neighbours, three Leiden resolutions and UMAP (PCA 18.9 → 1.5 s, kNN 50 → 1.7 s, Leiden 17 → 0.7 s, UMAP 68 → 38.5 s);
5,000 cells took 2 s instead of 26 s. brisc's Leiden clusters differ: ARI 0.61 against the production clusters at
resolution 1.0 (a scanpy rerun: 0.91), 31 clusters instead of 26, because its graph is the shared-nearest-neighbour
graph rather than UMAP's connectivities. brisc's HVG selection (seurat_v3, a LOESS fit) fails below about a thousand
cells or on small batches, which samples and lineages often are.

**Decision.** A new package `cellgraph/` (osp and msp import it, zmip through msp) wraps brisc behind arrays in,
arrays out: `pca` (counts per 10,000, log1p, Seurat's scaling, IRLBA), `harmony` (brisc's Harmony2), `graph`
(approximate kNN, shared-nearest-neighbour graph, Leiden at each resolution with clusters under 5 cells joining their
nearest larger one, UMAP with min_dist 0.5), `store` (scanpy's layout: `obsp['distances']`, `obsp['connectivities']`,
`uns['neighbors']`, so PAGA, the restricted Leiden of the subcluster tools, msp's overcluster and zmip's lineage plan
read it unchanged) and `doublets` (cxds). Every result is the same for any number of threads.
- OSP's coarse clustering and main clustering, MSP's integration (PCA, Harmony, graph) and the PAGA graph of
  `prepare_deg` (and so zmip's lineages) use it on the CPU from `cellgraph.MIN_CELLS` (100) cells; smaller inputs
  keep scanpy. A GPU worker keeps its RAPIDS path (the owner's choice): its graph and clusters differ from the CPU's.
- HVG selection stays scanpy's seurat flavour; normalisation of `X` (CP10k, log1p), the Wilcoxon DEG, DecontX,
  standissect-lite, score_genes and PAGA are unchanged.
- OSP no longer appends QC metrics to its PCA input.
- Doublet detection is switchable per dataset (`per_sample.config.doublet_method`): `cxds` by default, `scrublet` on
  request; `scrublet: true|false` still switches detection on. OSP records `uns['doublets'] = {method, threshold}`;
  cxds's threshold is the median score of doublets simulated from the sample (brisc calls a cell above it), written
  as the highest score of a cell it did not call so that score > threshold is exactly its call. Cross-sample reads
  it per library (Scrublet's stays judged by `library_threshold`; OSP outputs from before 0.4.23 have only
  `uns['scrublet']`), so 0023's and 0025's doublet rules compare each score with its library's threshold unchanged.

**Consequences.** Released runs are not redone; a new run (OSP included) uses the new methods, and a restart from
cross-sample reuses the old OSP results with the new integration. brisc, polars and polars-runtime-32 join the
science lock; `build-images-update.sh` adds a lock-pinned package the images lack (images 20261130-2).

## Amended 2026-12-01 (0.4.24)

Decided by the owner after the 0.4.23 release test (pbmc68k from scratch, `runs/pbmc68k-20261201/`): "双细胞换回
scrublet", "pca用brisc+截断" (as eca-pp's probe, session 5d5cf150), "harmony用brisc", the clustering "调节回原来的",
and Scrublet's neighbour search "要换的".

**What the release test showed.** 54,216 cells kept instead of 64,739 (0.4.22). cxds called 16 % of the cells
doublets and put 37 % of NK cells, 38 % of plasma cells and 32 % of dendritic cells above its threshold, against
0.2 % of B cells; MSP's doublet checks then removed 63 % of the NK cells, 98 % of the plasma cells. Zoom-in cut the
T-cell lineage into 40 Leiden clusters instead of 10 and 556 standissect fragments instead of 45, and its figures
took 7 minutes instead of 21 s. On the same cells: brisc's PCA does not clip the scaled genes (scanpy's
`scale(max_value=10)` does), and unclipped a gene detected in a few cells pulls them apart (10 clusters with the clip,
22 without); the shared-nearest-neighbour graph adds the rest (with the clip, 10 clusters on scanpy's graph, 16 and
twice the fragments on brisc's, also at lower resolutions).

**Now.**
- `pca` scales each highly variable gene and clips it at 10 (`cellgraph.SCALE_MAX`, `eca_pca.SCALE_MAX` since decision 0033, which moved the PCA into eca-pca) as `sc.pp.scale(max_value=10)`,
  without densifying: the non-zero entries are scaled, clipped and shifted by the value the gene's zeros take, which
  a centred PCA removes, and brisc's IRLBA runs centred only (`pca(scale=False)`; the PCs correlate 1.000 with
  scanpy's). That option is on brisc's main branch since 2026-11-29, in no release yet: the images carry brisc built
  from main at f7b9812 (0.2.7.dev6), the build eca-pp's probe uses. The owner the same day: brisc is always our own
  build, also once an upstream release has that option. The source is our fork
  [chansigit/brisc](https://github.com/chansigit/brisc), branch `eca` (checked out at `$CODE_HOME/src/brisc`),
  `ops/build-brisc-main.sh` builds the wheel, the fork publishes it as release `wheel-0.2.7.dev6-gf7b9812`, and the
  lock pins that file by its hash, so an install depends on no local path.
- `graph` takes each cell's neighbours from brisc's search and builds scanpy's UMAP-weighted graph on them
  (`sc.pp.neighbors` with those neighbours); Leiden runs on it as before (igraph, 2 iterations); the UMAP layout is
  brisc's on the same neighbours (since 0029 eca-umap's, on scanpy's graph). On that lineage and the same PCA: 10 clusters at resolution 1.0 and 50 fragments
  (scanpy 10 and 64), ARI 0.79 against scanpy, while scanpy against itself with another seed gives 0.76-0.92.
- Measured on 4 CPUs once brisc kept to the task's CPUs (`fair_bench.txt`, `seed_noise.txt`, `where_differ.txt`;
  pbmc68k and Lung, cross-sample and a zoom-in lineage, 17,756-67,573 cells): PCA 1.4-4.2 s instead of 4.1-25.6 s,
  Harmony 0.5-3.2 s instead of 3.4-13.1 s, neighbours, graph, two Leiden resolutions and UMAP 6.6-29 s instead of
  11-85 s, with about as many clusters and fragments. Clusters at resolution 1.0 agree with 0.4.22's at ARI
  0.64-0.90, 0.4.22's with themselves at another seed 0.61-0.92; on pbmc68k (0.69, against 0.81-0.92) the difference
  lies inside the T cells, 80 % of the cells (outside them 0.999).
- Doublet detection is Scrublet by default again, cxds on request (since 0.5.0 Scrublet only,
  [0036](0036-doublets-scrublet-only.md)). `cellgraph.scrublet` is scanpy's Scrublet with
  its two slow steps on brisc: the PCA (fitted to the observed cells, the simulated doublets projected onto its
  axes, recovered from the PCs) and the neighbour search (approximate, Scrublet's own default; a point's score
  counts its k_adj - 1 nearest other points over k_adj, as scanpy's). On a 20,000-cell sample with 2 threads the
  exact search took 10.5 s and the PCA 6.3 s of Scrublet's 26.5 s. On the 8 libraries of pbmc68k and 4 of
  Lymph_Node the scores correlate 0.996-1.000 with scanpy's, thresholds and calls are nearly the same, and on 2 CPUs
  it takes 1.6-6.4 s instead of 4.6-17.9 s per library (`runs/scrublet-speed-20261201/validate3.txt`). On 20,000
  Lymph_Node cells: 9 s instead of 28 s, the same 6 cells above the library threshold; brisc's search finds 99.6 % of
  a point's 212 exact neighbours on average (5th percentile 99.1 %), and the count of simulated doublets among them
  differs by more than 5 for 0.8 % of the points (`recall.txt`).
- Harmony stays brisc's (until 0.4.27: since then eca-harmony, [0028](0028-eca-harmony.md)).
- Leiden (0.4.29, owner 2026-12-04): `cellgraph.leiden` and `cellgraph.leiden_search` call igraph themselves, and
  nothing calls `sc.tl.leiden` any more. The igraph graph is the one scanpy builds (same edges and weights), built
  once for all the resolutions run on it; scanpy rebuilt it on every call (1.0 s of 3.4 s on 67,588 cells). The random
  numbers come from `random.Random(seed)`, not scanpy's numpy wrapper, which igraph called back for every draw: labels
  change, modularity does not. msp's overcluster search brackets by factors of 4, interpolates, and stops once the
  median cluster size is within 15 % of 200: 1-5 Leiden runs instead of 7-10. Numbers in
  [PERF_20261204](../history/PERF_20261204.md).
- Since 0.5.0 eca-umap's `fuzzy_graph` builds scanpy's graph ([0029](0029-eca-umap.md)) on eca-neighbors' exact
  neighbours ([0035](0035-eca-neighbors.md)) and
  eca-leiden clusters it ([0030](0030-eca-leiden.md)); the Wilcoxon DEG is eca-deg ([0031](0031-eca-deg.md)).
- Since 0.5.0 nothing runs on brisc: the PCA is eca-pca ([0033](0033-eca-pca.md)), Scrublet eca-doublet
  ([0036](0036-doublets-scrublet-only.md)). brisc, polars and polars-runtime-32 left the science lock (owner
  2026-12-06: "好，去掉"); `build-images-update.sh DROP=` takes them out of the images. ECA-PP's probe keeps our build.

**Amended 2026-12-06 (0.5.0).** `cellgraph.MIN_CELLS` is gone: inputs of any size take the cellgraph path on the CPU. Measured on 3-99 cells: the same cells, clusters and DEG as the scanpy path (docs/history/SMALL_INPUTS_20261206.md).

**Amended 2026-12-08: every HVG in one pass** (owner: "_hvg_batched 你都写好了为啥不用？"). msp's one-pass seurat HVG
(2026-12-05) served only the per-batch vote; osp's two calls (clustering, decontX's coarse clusters) and msp's global
one still ran scanpy. It is now `cellgraph.hvg(X, n_top_genes, batch=None)` (`cellgraph/_hvg.py`, imported on first
use) at all four places. Without a batch scanpy keeps the genes no cell expresses (mean set to 1e-12, in the bins),
with one it drops them per batch; both are reproduced. Equal to scanpy bit for bit: frame and var columns, order,
dtypes and `uns["hvg"]` (tests/cellgraph/test_cellgraph.py, tests/msp/test_hvg_batched.py; 4 Tabula Sapiens Lymph_Node
samples, 5,555-9,018 cells x 42,128 genes). Time per call after a warm-up: scanpy 0.26-0.47 s, one pass 0.07-0.12 s on
4 CPUs (0.05-0.07 s on 16); scanpy's first call in a process took 3.8 s (`runs/hvg-20261208`).
