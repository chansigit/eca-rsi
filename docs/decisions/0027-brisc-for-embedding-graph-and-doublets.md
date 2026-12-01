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
science lock; `build-images-update.sh` adds a lock-pinned package the images lack (images 20261130-1).
