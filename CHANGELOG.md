# Changelog

## Unreleased

- eca-pca 0.1.13 in the science lock (commit 0350541): a faster C·Q kernel on V100 only (GPU PCs change there alone);
  CPU PCs on gate S2 and fat14k = 0.1.12's bit for bit at 1 and 4 threads.

## 0.5.7 — 2026-12-12

Images 20261212-1: 20261209-1 with eca-pca 0.1.12 and eca-leiden 0.3.1+gfaa0106 (CPU results unchanged; GPU PCs change).

- eca-pca 0.1.12 in the science lock (commit 6f3413d; owner 2026-12-11: GPU bits may change, CPU bits stay): its own GPU
  GEMM / SYRK / TRSM kernels instead of cuBLAS, so a first GPU call per process 600 -> 159 ms on L40S (V100 1416 -> 335);
  GPU PCs change, CPU PCs on gate S2 and fat14k = 0.1.7's bit for bit at 1 and 4 threads (EPYC 7543 and Xeon 5118).
  Before it, 0.1.8 to 0.1.11 (never in an image; f2fc506 last): a faster first GPU
  call (cuSOLVER loaded on demand), page-locked uploads, a leaner sparse Gram kernel on Ampere and later, and cellgraph's
  own call (full X with an HVG mask) about 1.8-1.9x faster on the GPU (H100 156 -> 82 ms, L40S 175 -> 98 ms on Lymph k50;
  about 1.6 GB more device memory, the old path when it is not free) and a vectorised masked select on the CPU; CPU
  PCs on gate S2 and fat14k = 0.1.7's bit for bit at 1 and 4 threads.
- eca-leiden 0.3.1+gfaa0106 in the science lock (commit faa0106): `gpu.leiden(devices=[...])` spills to other GPUs, a true
  error for a GPU held by another process; labels on gate S2 and fat14k = 0.3.0's (deterministic mode at 1 and 4
  threads, fast mode on one thread).

## 0.5.6 — 2026-12-09

Images 20261209-1: 20261208-4 with eca-umap 0.1.5+gef9c510 (UMAP layouts change), eca-leiden 0.3.0+gacff61d,
eca-harmony 0.2.8 and eca-doublet 0.1.2.

- eca-doublet 0.1.2 in the science lock (eca-olap, owner 2026-12-08; commit 21e2652): fixes in its C entry `ed_scrublet`
  only; cellgraph.scrublet on gate S2 and fat14k = 0.1.1's results bit for bit at 1 and 4 threads.
- eca-umap 0.1.5+gef9c510 in the science lock (owner 2026-12-08: "agree"): the a, b fit and the anchor PCA in C++
  (shared with its new C entry for eca-olap), int32 kNN tables on the CPU. UMAP layouts change (a, b about 4e-7 from
  scipy's; above 16,384 cells another anchor): gate S2 up to 0.08, fat14k up to 9.4 in layout units; still the same at 1
  and 4 threads; PCs unchanged. Its author's quality check: 24 of 25 dataset x metric means inside 0.1.4's range.
- eca-leiden 0.3.0+gacff61d in the science lock: lower GPU memory, faster large GPU graphs, `gpu.leiden_many`, a C entry
  for eca-olap, an OMP_PROC_BIND import fix. Labels on gate S2 and fat14k (r 0.5, 1, 2): the deterministic mode and the
  fast mode on one thread = 0.2.2's bit for bit; the fast mode on several threads repeats no labels in either version
  (decision 0030).
- eca-harmony 0.2.8 in the science lock (commit f37ea96; owner via eca-olap 2026-12-08): a C entry for eca-olap and three
  edge fixes (max_iterations 2^31-1, cells + block size reaching 2^31, exceptions in the verbose callback); cellgraph.harmony
  = 0.2.7's bits on one node (EPYC 7543), at 1, 2, 4 and 8 CPUs.

## 0.5.5 — 2026-12-08

Images 20261208-4: 20261208-3 with eca-pca 0.1.7, eca-neighbors 0.0.5 and eca-doublet 0.1.1 (results unchanged).

- A turn's parallel evidence calls may include search_literature (decision 0032): its question counter `searches` is
  summed over the calls (`agent/parallel.py`). Before, any turn that ran it beside another read-only tool failed with
  "Parallel evidence introduced unknown state", the restart too, and with it the cross-sample stage (0.5.5's first
  gate, 12-08: check_genes + deg_lookup + search_literature in one turn); since 392bc39 (12-05).
- eca-doublet 0.1.1 in the science lock (eca-olap's request, owner 2026-12-08): its wheel adds the C entry
  `libeca_doublet.so` / `eca_doublet.h` that eca-olap loads from /opt/rsi-python/eca_doublet/, and the OMP_PROC_BIND
  default-thread fix (eca-rsi passes num_threads, unaffected). cellgraph.scrublet on gate S2 and fat14k: 0.1.0's
  results bit for bit at 1 and 4 threads.
- eca-neighbors 0.0.5 in the science lock (commit adb8a6a): its wheel adds the C entry `libeca_neighbors.so` /
  `eca_neighbors.h` for eca-olap; knn and knn_counts = 0.0.4's results bit for bit at 1 and 4 threads.
- eca-pca 0.1.7 in the science lock (commit 605156d): lower peak memory with an HVG mask (4 KiB staging pages), the C
  entry `libeca_pca.so` / `eca_pca_capi.h` with `ep_run_rows` for eca-olap; gate S2's and fat14k's PCs and UMAP
  layouts = 0.1.6's bit for bit at 1 and 4 threads.
- ops/plane-node.sh: the control plane in a Slurm job of its own (owner 2026-12-08: "我授权你来接管"). The HQ server is
  the job's main process (Sherlock rejects jobs that only sleep); at start the job stops the plane on the node
  `$BASE/plane-host` names, records itself there and starts the other components and Periscope beside the HQ server.
  ops/control-plane.sh stop|restart keep hq on that node (`FORCE_HQ=1` stops it and ends the job), so an image switch
  leaves the job alive; `restart-periscope.sh stop` stops Periscope alone.

## 0.5.4 — 2026-12-08

Images 20261208-3: 20261208-2 with eca-pca 0.1.6 and eca-umap 0.1.4+g71594a6.

- eca-pca 0.1.6 and eca-umap 0.1.4+g71594a6 in the science lock (their sessions, 2026-12-08). Both change the GPU path only
  (eca-pca: device input, faster large inputs, Pascal falls back to the CPU; eca-umap: GPU graphs of any size, a layout
  over several GPUs); on the CPU gate S2's and fat14k's PCs and UMAP layouts are 0.1.5's / 0.1.3's bit for bit, at 1
  and 4 threads.
- `artifact()` (every file the cross-sample and zoom-in agent tools read: integrated.h5ad, deg.sqlite, figures) keeps
  its digest beside large files too, so each tool-call process no longer re-hashes them; `sealed`, `publish_bundle` and
  `save_gene_summary` hash with `keep` as well, since the in-process memo keys on it (zoom-in's refine published the
  DEG inputs, then checked them again through `artifact()`).
- Per-sample agent tools no longer hash the whole sample and load it for each call (owner 2026-12-08: "做！";
  docs/history/PERF_20261208.md part C). The bundle checks keep the digest of a file of 8 MiB or more in
  `.<name>.sha256` beside it, keyed by inode, size, mtime and ctime (`file_digest(..., keep=True)`; other callers keep
  nothing on disk). Compute and each subcluster write `annotation_tables.npz` (gene sums, the QC table, the numeric obs
  columns): check_genes, check_qc_scores and submit_annotation answer from it without anndata, with the same text.
  One CPU, gate S2 / fat14k: check_genes 1.20 -> 0.48 s / 2.39 -> 0.51 s, check_qc_scores 1.19 -> 0.35 / 2.43 -> 0.34,
  submit_annotation 1.17 -> 0.47 / 2.29 -> 0.48, read_evidence 0.29 -> 0.15 / 0.58 -> 0.13.

## 0.5.3 — 2026-12-08

Images 20261208-2: 20261208-1 without the RAPIDS stack, with eca-neighbors 0.0.4.

- rapids-singlecell leaves the compute image (owner 2026-12-08: "要从镜像里去掉 rapids-singlecell"), with the RAPIDS
  libraries only it needed: cudf, cuml, cuvs, pylibraft, rmm and their libraries, dask, pyarrow, fsspec, numba-cuda,
  cuda-python, nccl and the rest (30 distributions out of the science lock). Nothing called it since every neighbour
  search moved to eca-neighbors; CuPy and the CUDA libraries stay (eca-deg, eca-harmony and eca-leiden take device
  arrays). The GPU worker's start check imports CuPy alone.
- eca-neighbors 0.0.4 in the science lock (owner 2026-12-08): its GPU approximate search is new and not called; our exact
  searches give 0.0.3's bits (k 14 and k 211, 1 and 4 threads).
- A GPU DEG call runs eca-deg on at most 8 threads (eca-deg's session, 2026-12-08): on an L40S node 16 threads
  sometimes doubled a call (0.1 -> 0.2 s, in the host page touch and copies); 8 were as fast and steady on L40S and
  H100 (eca-deg docs/experiments.md, "GPU at 16 threads"). CPU calls keep every CPU of the task.

## 0.5.2 — 2026-12-08

Images 20261208-1: the five engine wheels below replace the 0.5.0 ones.

- Every highly variable gene selection runs in one pass over X (`cellgraph.hvg`): osp's two and msp's global one
  joined the per-batch vote; scanpy's result bit for bit, 0.26-0.47 -> 0.07-0.12 s per sample on 4 CPUs.
- Per-sample normalises a sample once: QC's dissociation score and coarse clusters share one normalize_total + log1p,
  and the clustering takes the passing cells' rows of it (the same bits); two of three normalisations gone, 0.39-0.59 s
  each on a Lymph_Node sample (owner 2026-12-08).
- PAGA no longer fails a sample or a cross-sample stage when no graph edge joins two clusters (each cluster a component of
  its own; scanpy 1.12.6 raises "mismatching number of index arrays" there): OSP writes a PAGA table of zeros and no
  PAGA figure, MSP lists no PAGA neighbours (`cellgraph.clusters_touch`; zoom-in already caught it). Found 2026-12-08.
- One neighbour search everywhere (owner 2026-12-08: "3也做统一"): a GPU task's graphs (OSP's clustering, MSP's
  integration and DEG plan) are `cellgraph.graph`'s, no longer RAPIDS'; standissect-lite's fragments search their UMAP
  coordinates with eca-neighbors instead of scikit-learn, the same graph (shi-2024-disc-cep, 8,027 cells: every entry
  equal; 0.09 against 0.23 s). Nothing computes with rapids-singlecell any more.
- Per-sample partition reads only its own samples' rows of the unit's organized.h5ad, not the whole file per request:
  TS-clean Lymph_Node (126,016 cells, 2.5 GB), a request of 2 samples 9.8 -> 3.9 s, peak memory 3.12 -> 0.76 GiB;
  subset.h5ad identical (owner 2026-12-08).
- eca-deg 0.1.4 and eca-pca 0.1.5 in the science lock (owner 2026-12-07: "dev上先接入"): both faster on a GPU, CPU
  results unchanged; eca-deg's GPU results unchanged too, eca-pca's GPU bits differ from 0.1.3's. After a GPU DEG call
  `cellgraph` gives eca-deg's kept device memory back. Needs a new compute image.
- eca-leiden 0.2.2 in the science lock: 0.2.1's split of a cluster into its connected pieces had a thread race that
  now and then left one cell as a cluster of its own; labels otherwise 0.2.1's bit for bit.
- eca-neighbors 0.0.3 in the science lock: the exact search ECA-RSI uses gives 0.0.2's bits (new, unused: an
  approximate mode); an AVX-512 VNNI build is chosen at import; importing it under OMP_PROC_BIND no longer shrinks
  the process's CPU set to one.
- eca-harmony 0.2.7 in the science lock: its CPU output is now the same for any thread count (0.2.6 and before
  differed in the last bits between thread counts); it moved twice since 0.2.5 (0.2.6: more of its arithmetic in
  double; 0.2.7: fixed groups instead of per-thread sums), each about 1e-7 relative; interface, defaults and the GPU
  code unchanged.

## 0.5.1 — 2026-12-07

- **Tidier code, same behaviour** (owner 2026-12-07): lambdas assigned to names became functions, % formatting
  f-strings, functions that return a value on some paths end with an explicit return, no file is left open; ruff now
  enforces these (E731, UP031, UP032, RET503, SIM115, B904, B018). Every line over 160 characters was split (two
  docstring lines left); those files parse to the same syntax tree as before.
- Periscope's model page names `~/.config/ecarsi/keys.env` for the keys and says the runners need a restart after a
  change.
- `ops/switch-images.sh` checks the pool runtime's imports in the new image before it stops the plane.

## 0.5.0 — 2026-12-06

- **Code production never runs is gone** (2026-12-06, owner: "删了就完、零风险"):
  - agent side: harness_bridge's whole-session `run_agent` with the claude, deepseek and host-tool adapters, its
    control, telemetry and log-time modules; the legacy organize request path, protocol 1 (every session is protocol
    2) with its restore repair and `confirm-stopped`; the Periscope model editor offers the OpenAI providers only and a
    catalog entry of another harness is refused; the `deepseek` extra. claude-agent-sdk stays in the control image
    (owner: keep the way back to Claude open).
  - control side: the DEG window (`set-deg-limit`, `run_degs`; `max_in_flight_deg` is optional and ignored), the
    single-comparison `deg` pool action, the driver reservations, `warm_pool archive`, `warm_pool.replay`,
    `observatory temporal-ui`, the per-sample `in_flight_limit` query, the old runtime-record fallback, the unused
    parts of `ecarsi/resources.py`, `ops/replay-check.py` and `ops/build-eca-harmony.sh`. The validators check
    `stress_policy` against one list.
  - kernels: msp's resources, inline DEG, step recovery and compute endpoints; OSP's drop leftovers (two all-zero
    columns leave `minor_sibling_qc.csv` and the QC table); zmip's receipts, cache and staged publication; DegCache
    (now `check_deg`); the unused lazy maps and re-exports; the report inputs nothing writes; unused parameters
    (`marker_genes`, `species`, `harmony_kwargs`, `doublet_method`, ...); cellgraph's CPU-mask and NaN guards (every
    engine keeps the mask, eca-harmony refuses NaN itself).
- **No size floor for the new engines** (2026-12-06, owner): samples and lineages under 100 cells no longer fall back
  to scikit-learn's PCA and scanpy's neighbours; tested on 3-99 cells with the same cells, clusters and DEG
  (docs/history/SMALL_INPUTS_20261206.md). Results change only for such inputs.
- **cxds is not read any more** (2026-12-06, owner "以后我们不用cxds"): every library's doublet threshold is
  Scrublet's; a cxds-era per-sample output reused by restart-from gets no doublet calls. Production runs used
  Scrublet throughout.
- **Every pool task is an HQ job file** (2026-12-06, owner "这一版就做呗"): one submission form for CPU, GPU and model
  turns (a model turn a 0.125 slice of one core); the worker accepts exactly the requested CPUs or the fallback of
  0038; the GPU slot protocol of 2026-09-20 is the only one. A DEG request whose input the pool cannot measure keeps
  the spec's memory, or the rule's when the spec leaves it out. The science image drops harmonypy and leidenalg
  (nothing imports them since eca-harmony and eca-leiden).
- **eca-pca 0.1.3** (2026-12-06, decision 0033): the same bits as 0.1.2 on the CPU; on the GPU about twice as fast
  (other bits, still the same for any thread count on one card), and a GPU whose memory the task's own cupy pool has
  taken sends the PCA to the CPU without breaking cuBLAS for the rest of the task.
- **Wide tasks start on fewer cores when the pool is full** (2026-12-06, owner "可以呀，可加备选"; decision 0038): a
  request of more than one CPU also offers HQ its memory's share of the pool's CPUs (at least one), used only when its
  whole grant is not free; on an idle pool every task gets its whole grant as before. The worker sets the thread
  variables to the CPUs it was given.
- **Memory by rules** (2026-12-06, owner "同意你推荐由规则决定内存"; decision 0037, docs/history/MEMORY_20261206.md):
  per-sample, cross-sample and zoom-in compute, DEG, cross-sample finalize and inspect, partition and zoom-in's
  prepare, markers, subset and merge ask for the memory their rule gives from the input's size (cells x median genes,
  file bytes, DEG buffers), below or above the spec, which is no floor any more; +1,280 MiB when a GPU is asked for;
  display 1 / 2 GiB. The budgets of those steps may leave out `memory_mb` (the template does). On the measured inputs
  the computes reserve about half; the 411,827-cell DEG (killed at 6 GiB every time), the Lymph_Node merge and
  finalize and deep 20k chunks get more.
- **eca-harmony 0.2.5** (2026-12-06, decision 0028): the CPU output equals 0.2.4's bit for bit; on the GPU, arrays on a
  GPU other than the current one are handled on their own device, and host input is pinned in pieces of at most 64 MiB.
- **eca-umap 0.1.3** (2026-12-06, decision 0029): the same layouts as 0.1.2 bit for bit; 6-16 % faster on the Xeon Gold
  5118 nodes (the generic AVX-512 kernel replaces the Skylake one), the fuzzy graph's transpose on all threads.
- **Pool programs start and end faster** (2026-12-06, owner "能省的import 你去修复了"; docs/history/IMPORTS_20261206.md):
  the images get bytecode for the standard library too (0.2-0.6 s of every process); scanpy, pyplot and anndata are
  imported where they are used, so the per-sample tools, zoom-in's plan, quality and preparation, assemble and the DEG
  batch no longer load them (osp check_genes 3.4 -> 1.8 s, zoom-in submit_plan 2.5 -> 0.5 s on a dev node); a stage
  program that finished skips the interpreter's teardown (`stages.common.leave`, 0.3-0.9 s); CPU tasks no longer
  import cupy (anndata -> zarr); the worker sets `MPLBACKEND=Agg`. Every program kind ran with the unused packages
  made unimportable.
- **DEG requests 2-3x faster** (2026-12-06, owner "同意你的改法"): `msp.integrate` resolves its re-exported names on first
  use, so a DEG request no longer imports the pipeline, the figures and scanpy, and a DEG batch writes its comparisons'
  documents side by side instead of one fsync after another; the T-cell batch of PBMC68k 13.0-23.2 -> 5.6-9.1 s, the
  tables identical (docs/history/CPU_GRANTS_20261206.md).
- **eca-leiden 0.2.1** (2026-12-06, decision 0030): a cluster that is not connected is split into its connected pieces;
  labels change only where that happens (3 of 84 test runs, modularity slightly higher), 1-3 % slower.
- **eca-pca 0.1.2** (2026-12-06, decision 0033): a GPU task's PCA runs on the GPU (other bits than the CPU's; falls
  back to the CPU when the GPU is busy or short of memory); on the CPU the same bits as 0.1.1 below 250,000 cells, a
  warm start above (subspace within sin 8.2e-6), 5-28 % faster.
- **eca-deg 0.1.3** (2026-12-06, decision 0031): the same tables as 0.1.2 byte for byte, the full table a little faster;
  its new scanpy-style entry `rank_genes_groups` is not used.
- **One eca-deg call per DEG stage** (2026-12-06, decision 0031): cross-sample's and zoom-in's DEG passes both
  resolutions' global and local comparisons to eca-deg at once (`cellgraph.wilcoxon_sets`; `compute_deg` takes a list
  of plan items) instead of four calls on the same matrix; TS-clean Fat 1.24-1.34 -> 0.50-0.60 s with 4 threads, every
  table identical.
- **eca-doublet 0.1.0 runs Scrublet** (2026-12-06, decision 0036): `cellgraph.scrublet` is our own eca-doublet, scanpy's
  Scrublet with eca-pca's PCA and exact neighbours (eca-neighbors' `knn_counts`) instead of brisc's approximate search;
  3.0-8.4x faster with 4 threads, the same result for any number of threads. Thresholds on four libraries equal or
  within 0.013, calls equal on three, 3 cells differ on the fourth. brisc, polars and polars-runtime-32 are no longer
  imported and leave the science lock (owner: "好，去掉"); `ops/build-images-update.sh` gets `DROP=` to take them out
  of the images.
- **eca-pca 0.1.1 runs every PCA** (2026-12-06, decision 0033; 0.1.1 gives 0.1.0's bits for ECA-RSI's calls): its own block Lanczos in C++ instead of brisc's
  IRLBA, 3-14x faster (Lymph_Node's HVGs, 50 PCs, 4 threads 9.32 -> 1.10 s; PBMC68k 9.13 -> 0.66 s; per-sample calls
  about 3x), closer to the
  exact PCs; the PCs differ from 0.4.29's in the last bits, so clusters and doublet scores move as with another seed.
- **eca-neighbors 0.0.2, eca-umap 0.1.2, eca-leiden 0.2.0 and eca-deg 0.1.2 in the science lock** (2026-12-06). eca-neighbors 0.0.2 is eca-doublet's
  search in C (owner: "要把它的做法搬到 eca-neighbors"): the same neighbours as 0.0.1, distances bit for bit, no
  numba compilation at the first call. 4 threads, CPU s, 0.0.1 / 0.0.2 on a quiet EPYC 8224P: Lymph_Node k 14 3.75 /
  3.11, k 29 4.94 / 3.76; five TS-clean organs (411,827 cells) k 14 23.2 / 17.7, k 29 28.0 / 20.4 (decision 0035).
  eca-umap 0.1.2 (the owner's release): the CPU layout bit for bit as 0.1.0's, invalid input refused, a GPU layout
  that `cellgraph` does not use, above 200,000 cells the negative samples ranked on every thread (PanSci kidney,
  439,000 cells, 16 threads: 27.0 -> 11.4 s) (decision 0029). eca-leiden 0.2.0 (the owner's release): the fast mode `cellgraph`
  uses is unchanged; a GPU mode and a changed deterministic mode, neither used (decision 0030). eca-deg 0.1.2 (the
  owner's release): tables 0.1.1's byte for byte, faster on the CPU (Milan 4 threads 1.9 -> 1.55 s per call on K562),
  up to 358 MB more memory on Rome, Milan and Skylake-SP (decision 0031).
- **Doublet detection is Scrublet only** (owner 2026-12-05: "双细胞检测只用 Scrublet 同意", decision 0036): the cxds
  option and `cellgraph.doublets` are gone; `doublet_method` accepts only `scrublet`, a spec with `cxds` is rejected.
  In 0.4.23's PBMC68k test cxds removed 97.8 % of plasma cells and 62.5 % of NK cells. OSP outputs made with cxds
  still give cross-sample their recorded threshold.
- **The graph's neighbours are exact, from our own eca-neighbors** (owner 2026-12-05: "建图可以替换", decision 0035):
  `cellgraph.graph` (OSP clustering and DecontX's coarse clusters, MSP integration and its DEG plan's graph, zoom-in
  lineages) takes each cell's neighbours from `eca_neighbors.knn`. The search is exact, ties go to the lower
  index, and the result is the same for any number of threads. brisc's approximate search had found 99.927-99.959 %
  of them. 4 threads, CPU s, brisc / eca-neighbors: Lymph_Node 122,695 cells k 14 10.3-11.2 / 6.6-6.7, k 29
  10.5-11.0 / 8.0-8.3; 411,827 cells k 14 52.3-53.4 / 38.6-39.6, k 29 53.6-54.0 / 44.2-46.4. Scrublet keeps brisc's
  search until our own doublet detection (eca-doublet). The graph's record says `"knn": "eca-neighbors"`.
- **Less disk for intermediates** (owner 2026-12-05: "1 和 2 现在就做"; docs/history/PERF_20261204.md, Disk): OSP's
  clustered.h5ad no longer holds decontX_counts (nothing read it; the contamination table and heatmap use it in
  memory, obs decontX_contamination stays; Lymph_Node 4.9 GB). A zoom-in lineage's annotated.h5ad holds only the
  survivors' obs and UMAP: the merge reads its obs (h5py, not a backed read that loaded every layer, 10.6 GB of counts
  on Lymph_Node), the matrices stay in the lineage's integrated.h5ad and the merge takes them from the cross-sample
  input as before (Lymph_Node 21.3 GB). Lineage files of earlier versions, with matrices, still merge.
  Then the counts of the lineage files ("然后做3"): the zoom-in subset holds the lineage's obs, var and X only, read
  with h5py (`ecarsi.stages.h5ad.rows`, the CSR arrays in pieces) instead of a backed read that loaded every layer
  whole; compute gathers the lineage's counts from the cross-sample annotated.h5ad by cell ID, and the lineage's
  integrated.h5ad is written once (msp's `integrate_adata(write=False)`, then zmip's) without them. Everything that
  reads it after compute counts detections, which X shows as well. Lymph_Node round 1, before / now: subset of T
  cells 13.2 / 4.8 s, B cells 6.8 / 4.8 s, myeloid 3.2 / 3.1 s, the counts gathered at compute 2.3-3.6 s; obs, var, X
  and counts equal. Subsets of earlier versions, with counts, still compute.
- **Quality proposals list only what is not a plain keep** (owner 2026-12-05, decision 0034): the cross-sample and
  zoom-in quality agents list drops, flags, removals, reassignments and, to have them reviewed, keeps of low
  confidence; an empty list keeps everything, and a zoom-in 2.0 cluster may name only part of its type
  intersections. The code fills every unlisted cluster or intersection with a keep at high confidence (cross-sample:
  verdict real), marked `by_default`, right after validation, so apply, the guards, the ledger and needs_review see
  full coverage as before; a default keep reaches needs_review only when a guard flags it. An amendment with an empty list amends nothing, and a zoom-in amendment that would drop a cluster's other removals is rejected. Keeps were 95.0 % of the zoom-in quality
  decisions and 91.2 % of their characters, whole quality proposals 30.7 % of 740 sessions' model time.
- **Zoom-in reuses the log-normalised X** (owner 2026-12-05): msp's `_reset_state` keeps an input X that already is
  normalize_total(1e4) + log1p of its counts, checked bit for bit on 256 random rows (`_lognorm_reusable`); anything
  else, an X written by another version included (0.4.20: 10.7 % of the values differ by 1-2 ulp), is recomputed.
  Normalising is row by row, so a lineage subset keeps its bits (Lymph_Node: one sample alone, all merged, a random
  third: identical). Saves the normalisation of every lineage (4.2 s for all 121,633 cells of Lymph_Node). The merge
  still reads only the counts: reading OSP's X takes 3.3 s against 4.3 s of normalising.
- **No CPU caps for zoom-in compute and markers** (owner 2026-12-05): they get the spec's CPUs (they were capped at 2).
- **Batched HVG in one numba pass** (owner 2026-12-05: faster than brisc's HVG, the batched option kept): msp's
  per-batch seurat HVG takes numpy's expm1 of X's values in chunks of rows and every batch's means and variances in
  one numba pass with fast_array_utils' summation order (rows by index, not copied out), then scanpy's own binning,
  ranking and vote, instead of scanpy's subset, copy, gene filter and two more copies per batch; var columns, order,
  dtypes and values identical to scanpy's bit for bit (`tests/msp/test_hvg_batched.py`, Lymph_Node, 45 batches of
  five organs). Medians on a loaded Gold 5118, 1 / 4 threads: Lymph_Node (18 batches) scanpy 25.0 / 22.9 s, now
  2.36 / 2.35 s, brisc's HVG 3.09 / 4.44 s; 45 batches scanpy 48.2 / 49.7 s, now 4.05 / 4.60 s, brisc 5.35 / 8.99 s
  (on its 37 batches of >= 1,000 cells; its LOESS fails on the rest). The path without a batch key is scanpy's.
- **eca-pca** (owner 2026-12-05, decision 0033): the PCA is our own package, 0.0.1 a stand-in (the CPU on brisc's
  IRLBA, the code `cellgraph` had, Lymph_Node's PCs identical; the GPU entry forwards to the CPU). A GPU task's PCA no
  longer goes through rapids-singlecell and cuml 25.12, which numpy 2.5 broke in 0.4.28 (every GPU task with a PCA
  failed); RAPIDS keeps the GPU's neighbour graph. Since 0.0.2 it takes the log-normalised X every caller already
  holds and computes only what depends on the HVGs (scaling, clip, PCA); before, the HVG columns were normalised again
  from the counts (PCs |r| = 1.000000 with before on Lymph_Node).
- **eca-deg 0.1.1** (owner 2026-12-05, decision 0031): the science lock pins its image wheel; on a GPU task
  `cellgraph.wilcoxon` runs its GPU engine (the same bytes as the CPU). Against 0.1.0 on 122,695 cells: scores and
  top 50 genes identical, p values and fold changes within 3.6e-15, the full table 2.67 -> 1.32 s on 4 CPUs.
- **Literature search** (owner 2026-12-05, decision 0032): `search_literature` in the cross-sample type and quality
  sessions and the zoom-in lineage sessions, up to 8 questions per call, the 5 best NCBI LitSense sentences each with
  PMIDs; request starts spaced 1 s across all workers by one file lock in the bridge root, a shared cache, the bridge
  config's `"literature": false` as the switch.
- **Harmony runs up to 100 iterations** (owner 2026-12-05, with ECA-PP 0.6.6; decision 0028): the same result as
  10 iterations wherever those converge, the longer run where they do not; `uns["msp"]["harmony"]` records the
  iterations and convergence. ECA-PP's batch corrections `not_converged` (listed in needs_review `upstream_review`)
  and `ineffective` leave the batch uncorrected, like `unnecessary`.
- **Serial parts of the stage programs** (owner 2026-12-05: "单线程部分确实要改"), each result unchanged:
  `load_and_merge` reads obs, var and the counts layer of each OSP output (a third of the file; X, decontX, the
  graphs and uns were read and dropped), 122,695 cells 35.5 s -> 13.5 s; cross-sample compute reads only obs and the
  two doublet entries of uns instead of a backed read that loaded every layer; batched HVG runs scanpy on X and the
  batch column alone (scanpy copies the AnnData once per batch), 18 / 45 batches 28.5 / 63 s -> 18.7 / 41 s;
  `file_digest` keeps a file's digest for the process once its mtime is 3 s old and `references` hashes files side
  by side (`sealed`, `check_bundle`, cross-sample's inputs), so a 19.6 GB integrated.h5ad and each OSP output are
  hashed once; UMAP label centroids in one pass.
- **The Wilcoxon DEG is our own eca-deg** (owner 2026-12-05, decision 0031): `cellgraph.wilcoxon` replaces every
  `rank_genes_groups` (OSP's markers and subcluster tool, msp's subcluster tool and live DEG, the parent-core DEG,
  cross-sample's and zoom-in's tables, zoom-in's stress test and lineage markers), scanpy's statistic on 0.01 levels,
  a thread per CPU. A stage's comparisons are one pool request, no longer capped at one CPU; `msp.deg_logging` and
  the GPU path's rapids DEG are gone. On PBMC68k's integration 17 clusters take 0.2-0.6 s instead of 9 s; top 10
  genes identical in all 40 clusters, log fold changes within 0.011 (eca-deg's means are of its levels).
- **Leiden is our own eca-leiden** (owner 2026-12-04/05, decision 0030), in cellgraph (several resolutions share the
  threads, the overcluster search reuses a workspace) and in standissect-lite (instead of leidenalg and a Python
  edge loop), a thread per CPU, the fast mode: 0.2-0.3 s per resolution on 67,588 cells instead of 3.5-4.6 s. Its
  labels depend on the CPU count (decision 0030 for what that moves).
- **eca-umap builds the graph** (owner 2026-12-05): `eca_umap.fuzzy_graph` on brisc's neighbours instead of
  `sc.pp.neighbors`, the same connectivities bit for bit, 0.09 s instead of 4.5 s (16-34 s with the imports and
  numba compilation of a new process).
- **Repelled UMAP labels stop after 1 s again**: 0.4.29's entry was wrong, adjustText's own default is 1 s, and its
  10 s let a crowded panel take 10 s (adjustText 20.2 s of a cross-sample compute's 24.3 s of figures).
- **Zoom-in quality: one decision per 2.0 cluster** (owner 2026-12-05): the prompt asks for one decision naming all the
  type clusters of a 2.0 cluster, split into parts only where they need a different action or confidence, instead of
  one per type intersection. The check is unchanged (it always accepted this). On the 576 accepted proposals of the
  October-November batches this leaves out 24.8 % of the characters; PBMC68k's NK lineage had written 396 decisions
  for 53 clusters, 303 of them for pieces under 10 cells.
- An amendment replaces every entry of its cluster: a proposal rejected for a duplicated cluster is fixed by
  amending that cluster once (before, one of the two entries stayed and the whole proposal had to be rewritten).
- **Images carry bytecode**: `build-images-update.sh` compiles every installed package with the image's Python
  (unchecked hashes). The compute image had no `.pyc` for scanpy, anndata, numba, matplotlib or scipy, and tasks write
  none, so every task compiled them again: a stage's imports 15-16 s, 8-10 s with bytecode.
- PBMC68k on 4 CPUs of an EPYC 8224P: cross-sample compute 150 s → 66-73 s, zoom-in compute of 53,285 T cells 123 s →
  53-60 s (docs/history/PERF_20261204.md).
- **eca-umap 0.1.0 lays out every UMAP** (owner 2026-12-04, decision 0029): `cellgraph.umap_layout` runs the
  owner's own eca-umap (umap-learn 0.6's layout in C++, multithreaded, the same layout for any thread count) on
  scanpy's connectivities, the graph Leiden clusters, with min_dist 0.5, seed 0 and a thread per CPU of the task. It
  replaces brisc's single-threaded layout, the small-input fallback's scanpy UMAP and the GPU path's RAPIDS UMAP;
  OSP's three-cell workaround is gone. Science lock: the image wheel `0.1.0+gad41cef` of release v0.1.0.
- **eca-harmony 0.2.4** (owner 2026-12-04/05): the owner's release wheels v0.2.1, v0.2.2 and then v0.2.4 (built in
  manylinux_2_28, CUDA 12.8) instead of our own build. 0.2.2 fixes what an independent review found (parameter
  checks, half-precision overflow of large PCs, the caller's CUDA stream, NaN objective, the import keeps the CPU
  mask); for valid input its CPU result equals 0.2.1's bit for bit. 0.2.4 names the failing CUDA call in a GPU error and
  fixes OMP_DYNAMIC sums; its CPU output equals 0.2.2's bit for bit on the gate and two kidney inputs (decision 0028). AVX-512 and AVX2 kernels chosen at run time, e-means initial centroids, less memory,
  NaN input refused again; about twice as fast as 0.1.0 on 4 threads (439,891 cells: 0.71-1.07 s instead of 1.57 s)
  and the result changes as a seed does; passes on a V100 and on an AMD CPU without AVX-512
  (docs/history/PERF_20261204.md). Harmony keeps getting one thread per CPU of its task, never 1 (a test now checks
  it).

## 0.4.29 — 2026-12-04

- **Leiden builds its graph once and draws seeded random numbers in C** (owner 2026-12-04): `cellgraph.leiden` and
  `cellgraph.leiden_search` replace every `sc.tl.leiden` (osp's and msp's resolutions, DecontX's coarse clusters, the
  subcluster tools, msp's overcluster, zoom-in's stress check). The igraph graph is scanpy's, built once for all
  resolutions instead of once per call; the random numbers come from `random.Random(seed)` instead of scanpy's numpy
  wrapper, so the labels change and their quality does not.
- **The overcluster search stops within 15 %** (owner 2026-12-04): it brackets the resolution by factors of 4,
  interpolates log resolution against log median cluster size, and stops at a median within 15 % of 200 cells; on
  PBMC68k and five zoom-in lineages 1-5 Leiden runs instead of 7-10 (67,588 cells: 10.7 s instead of 21.6 s).
  PBMC68k's cross-sample compute on 4 CPUs: 194 s → 171 s (docs/history/PERF_20261204.md).
- **The agent SDK is current** (owner 2026-12-04, not to fall behind): openai-agents 0.22.3 → 0.26.2 and openai
  3.23.0 → 3.63.0 in the control lock, with certifi 2025.10.5 → 2026.11.20 and PyJWT 2.13.0 → 2.15.1, which 0.26.2
  requires (certifi in both locks). The saved RunState schema moves on (1.17 → 1.26): 0.26.2 reads the old ones,
  0.22.3 cannot read the new ones, and a version only continues its own sessions. claude-agent-sdk stays 0.2.163
  (no production path uses it). Images 20261204-3.
- **Repelled UMAP labels are capped at 10 s** (owner 2026-12-04): adjustText had no limit of its own; below the cap
  every panel is pixel-identical. (Wrong: its default is 1 s; Unreleased goes back to it.)

## 0.4.28 — 2026-12-04

- **The numerical stack is current** (owner 2026-12-04: "跟得上趟更久"): numpy 2.2.6 → 2.5.5, scipy 1.16.3 → 1.18.1,
  numba 0.61.2 → 0.68.1 (with llvmlite 0.44.0 → 0.50.0: numba 0.61 was what held numpy at 2.2), matplotlib 3.10.7 →
  3.11.2, scanpy 1.12.4 → 1.12.6, anndata 0.13.3.post0 → 0.13.4; seaborn 0.13.2 is already its latest. Images
  20261204-2. Not for speed: replaying PBMC68k's pool tasks, only a DEG batch was faster (9 %), the stages were not
  (docs/history/PERF_20261204.md). matplotlib 3.11 renders text anew, so every figure's pixels move a little and the
  repelled cluster labels on the UMAPs land in other places; scanpy's Wilcoxon, which msp's fast rank sums replace,
  is unchanged.
- **QC violins drawn with matplotlib alone** (owner 2026-12-04): the new package `violins` draws seaborn's violins
  (cut 0, Scott's bandwidth, width or area norm, quartile dashes) with the densities computed once in numpy; osp's
  and msp's QC violins and msp's per-cluster cutoff violins use it instead of `sc.pl.violin` / `sns.violinplot`, on the
  same canvases and in the clusters' UMAP colours. A 67,588-cell integration's QC violin 1.05 → 0.33 s, all its
  figures 24.5 → 19.2 s; an OSP sample's seven violins 3.1 → 1.0 s.
- **`ops/build-images-update.sh` keeps shared directories**: a directory several distributions install into (scverse's
  `testing/`: anndata, scanpy, fast-array-utils, legacy-api-wrap, rapids-singlecell) was moved aside whole when one
  of them was replaced, and pip `--target` then skipped it, so images 20261204-1 had no `testing.anndata` and could
  not import scanpy. Only the replaced distribution's part goes now, a wheel is installed into an empty directory and
  merged, and the image check fails when a file some RECORD lists is missing.

## 0.4.27 — 2026-12-03

- **Harmony is our own eca-harmony, on the CPU and on a GPU** (decision 0028, owner 2026-12-03). `cellgraph.harmony`
  calls `eharmonize` of github.com/chansigit/eca-harmony (commit 2bf6b9c, wheel 0.1.0+g2bf6b9c) on the task's CPUs,
  `cellgraph.harmony_gpu` its CUDA `eharmonize_gpu` on a GPU task; MSP's integration (and zoom-in's) uses one of them
  whenever there are two batches or more, whatever the number of cells. brisc's Harmony (CPU, from 100 cells),
  harmonypy (fewer cells, or Harmony parameters given) and rapids-singlecell's (GPU) are no longer called;
  `harmony_kwargs` are eca-harmony's own parameters. `ops/build-eca-harmony.sh` builds the wheel (CUDA 12.4 for
  sm_60-sm_90, CPU part for x86-64-v3); the science lock pins it and the images 20261203-1 carry it. Built so,
  eca-harmony's own check lets NaN input through (`-Ofast`), so cellgraph refuses non-finite input first. The
  corrected embeddings differ from brisc's about as two seeds do.
- **Every agent call asks for thinking effort high by name** (owner 2026-12-03: "显式地传入high", not the provider's
  default left blank). `model_web.REASONING_EFFORT = "high"`: the durable sessions pass it as the model settings'
  `reasoning.effort` (Responses API; the chat-completions API sends it as `reasoning_effort`), the planning agent of
  organize as `run_agent(effort=...)`. For Ark's Doubao Seed 2.1 models high is the default and the highest level
  (xhigh and max map to it), so their answers do not change.

## 0.4.26 — 2026-12-02

- **Counts must be whole numbers.** `upstream.validate_matrix`, which the entrance, the merged unit and each OSP sample
  pass through, refuses counts with a value more than 1e-6 from a whole number, as ECA-PP 0.6 does when it writes a
  product. ECA-RSI never checked this and trusted ECA-PP: a normalized matrix handed over as counts would have been
  normalized again by every stage without an error (owner 2026-12-02).

## 0.4.25 — 2026-12-02

- **ECA-PP 0.6 products are read.** ECA-PP 0.6 keeps a product's counts in `X` (uint32, the only matrix) and marks
  it in `uns["eca_pp_standardize"]["X"] == "counts"`; its genes lie on the species' whole gene list, where a gene
  the source does not have is an all-zero column (`var["in_source"]` false). 0.4.24 refused such a product at the
  entrance for its missing `layers["counts"]`. Input processing now reads the counts from `X` when the mark is
  present, and only then (`stages/h5ad.py`); at load the product takes the form the stages have always had
  (`upstream.counts_in_layer`): the counts in `layers["counts"]` as int32, `X` the empty placeholder, without the
  genes its source does not have, so a unit's genes stay those its sources have. Products of 0.5 and earlier are
  read as before, and a unit may hold both forms. On the 0.6 products of Tabula Sapiens Eye (34,273 cells) and
  mca3.0 Bladder (32,665 cells) the entrance accepted them and the loaded counts equal those of the existing 0.5
  products summed by gene, with no entry different.

## 0.4.24 — 2026-12-01

Decision 0027 amended after the 0.4.23 release test (pbmc68k from scratch kept 54,216 cells instead of 64,739).
- **Doublet detection is Scrublet by default again**, cxds on request: cxds put 37 % of NK cells, 38 % of plasma
  cells and 32 % of dendritic cells above its threshold (B cells 0.2 %), and MSP's doublet checks removed 63 % of
  the NK cells. Scrublet now runs its PCA and its neighbour search on brisc (`cellgraph.scrublet`): on the 8
  libraries of pbmc68k and 4 of Lymph_Node its scores correlate 0.996-1.000 with scanpy's, its thresholds and calls
  are nearly the same (Lymph_Node: 33 cells called by both, 1 more by the new one), and on 2 CPUs it takes 1.6-6.4 s
  instead of 4.6-17.9 s per library, 9 s instead of 28 s on 20,000 cells, where brisc's approximate search finds
  99.6 % of the 212 exact neighbours of a point on average.
- **The PCA clips each scaled gene at 10 again**, as `sc.pp.scale(max_value=10)` and eca-pp's probe: unclipped,
  brisc's PCA cut a T-cell lineage into 22 Leiden clusters instead of 10. brisc's IRLBA still computes it, without
  densifying (brisc built from main at f7b9812 for `pca(scale=False)`).
- **Leiden runs on scanpy's graph again**, built on brisc's neighbours; the UMAP layout stays brisc's. brisc's
  shared-nearest-neighbour graph had 16 clusters and twice the standissect fragments, whose figures took 7 minutes
  on that lineage; on scanpy's graph over brisc's neighbours it has 10 clusters and 50 fragments (scanpy's own: 10
  and 64).
- Measured on 4 CPUs against 0.4.22 (`runs/pbmc68k-20261201/fair_bench.txt`) on pbmc68k and Lung, cross-sample and a
  zoom-in lineage (17,756-67,573 cells): PCA 1.4-4.2 s instead of 4.1-25.6 s, Harmony 0.5-3.2 s instead of 3.4-13.1
  s, neighbours, graph, two Leiden resolutions and UMAP 6.6-29 s instead of 11-85 s, with about as many clusters and
  fragments. Clusters at resolution 1.0 agree with 0.4.22's at ARI 0.64-0.90, 0.4.22's with themselves at another
  seed 0.61-0.92; on pbmc68k (0.69, against 0.81-0.92) the difference lies inside the T cells, 80 % of the cells
  (outside them 0.999).
- Harmony stays brisc's. `build-images-update.sh` installs wheels for the images' platform (Debian 13, glibc 2.41).
- **brisc no longer unpins a task from its CPUs.** brisc's `__init__` widens the process's CPU affinity to every CPU
  of the job; the pool pins each task to its own (`--pin`), and `cellgraph.threads()` read the mask after that
  import. On 0.4.23 an OSP compute task granted 2 CPUs used up to 9.4 on average. cellgraph now reads the mask
  before importing brisc and puts it back after (found by the eca-pp session's review). `pca` normalises only the
  HVG columns (the size factors still come from all genes), sparing two full-matrix copies.

## 0.4.23 — 2026-11-30

- **PCA, Harmony, neighbours, Leiden, UMAP and doublet scores on brisc** (decision 0027). A new package `cellgraph`
  wraps brisc 0.2.6 for OSP (coarse and main clustering), MSP's integration and the PAGA graph of the DEG plan, and
  so zoom-in; CPU runs of 100 cells or more use it, smaller ones scanpy, GPU runs RAPIDS. Leiden now runs on the
  shared-nearest-neighbour graph, which is stored as `obsp['connectivities']` with the kNN distances, so PAGA, the
  subcluster tools and the over-clustering read it as before. Results are the same for any number of threads. On
  tabula-sapiens-clean Lymph_Node (122,695 cells, 4 threads) these steps took 44 s instead of 164 s; clusters
  differ (ARI 0.61 against scanpy at resolution 1.0). HVG selection stays scanpy's.
- **OSP no longer appends QC metrics to its PCA input.**
- **Doublet detection is cxds by default**, Scrublet on request (`per_sample.config.doublet_method`). OSP records
  `uns['doublets']` with the method and, for cxds, the threshold its calls use; cross-sample compares each score with
  its library's threshold as before (0023, 0025). Agent-facing texts no longer name Scrublet.
- Images 20261130-2 add brisc, polars and polars-runtime-32 (science lock); `build-images-update.sh` now adds a
  package the images lack when a lock pins that wheel.

## 0.4.22 — 2026-11-06

The cross-sample (MSP) review with the owner, #73; decision 0025 amended.

- **The checks of an agent's removal count and test the whole cluster**, the cells msp's rule list P (fragments,
  doublet checks) already holds included, at cross-sample and zoom-in. With P left out, an agent's doublet drop
  almost never passed (the high-scoring cells were mostly in P), and a cluster with fewer than 10 cells outside P
  could not be tested.
- **Two phases at cross-sample.** A removal of 10 or more cells stands when either phase asks for it and the check
  of its reason passes; #71's guard (a quality drop of a cluster the type phase kept becomes a flag) now holds only
  below 10 cells. Below 10 cells, where nothing is checked, a removal stands only when both phases ask for it: a
  small type removal that quality does not drop stays, flagged and labelled (`removal_retained`).
- **Quality cell rules need their line among the cluster's outliers.** A rule drops only for low quality, on
  `pct_counts_mt` cut above or genes or counts cut below, with its line beyond the cluster's median by 5 MADs (osp's
  multiple; log1p for genes and counts; the whole cluster, not per sample), and, over 10 cut cells, no gene of
  their own; every other rule's drop is a flag. Since 0.4.18, 41 drop rules had removed 2,282 cells at lines from
  13 % to 35 % mitochondrial reads, up to 39 % of a cluster.
- **A sample exclusion names its reason.** `low-quality` is checked when the inclusion agent submits: clearly fewer
  genes or counts, or a clearly higher mitochondrial fraction, than the included samples' cells, and no gene of its
  own; otherwise the sample is included and needs_review lists it. `not-this-dataset` cannot be checked and stands.
- **No cross-sample refinement.** The quality agent never asked for a split (0 of 145 sessions read; no split in
  1,251 published stages). The workflow is a straight line; a spec's `max_refinements` is accepted and ignored;
  zoom-in keeps its own refinement tool.

## 0.4.21 — 2026-11-05

- **OSP removes cells only by its QC rules; its annotation agent only flags** (decision 0026). Until now every
  `drop` the OSP agent proposed was removed at round-1 cross-sample finalize without a check of its reason, and msp
  proposed a fragment more than half of whose cells carried one: in tabula-sapiens-clean 7,332 cells were removed
  for OSP's advice alone, 1,663 of them by a cut-off on decontX and 627 on the Scrublet score, which 0023 gives to
  code checks, and 93 as `other`, which 0025 never removes. The agent's `qc_actions` now take `flag` only (the
  schema's example is a cut-off on `pct_counts_mt`, no longer on decontX), and cross-sample compute turns a `drop`
  of an older OSP output into a flag, so a restart from round-1 cross-sample reuses OSP. Under the stress policy
  keep, OSP's dissociation-stress advice is no longer labelled `dissociation`.

## 0.4.20 — 2026-10-28

- **The code of 0.4.19 on the image pair 20261028-1**, whose HyperQueue is the upstream release v0.27.0 (it contains
  the fix of the priority panic #1135; the owner's patched fork ran until then). A version runs only on workers of
  the compute image it records, so after the switch 0.4.19 (published on 20261006-2) had no worker.
- **`ops/switch-images.sh` refuses until a published version records the new compute image**; INSTALL.md A.9
  publishes a version on the new pair first and gates that one.

## 0.4.19 — 2026-10-28

- **restart-from and resume-dataset stay on the current version.** Run from the current version's own code they
  fell back to the queue the dataset was started on; when that version was retired, no coordinator polled it and
  the run waited at its first task without an error (05_Fuetal and Lung on 0.4.17's queue, PBMC68k on 0.4.13's,
  22 hours on 2026-10-26). They now default to the current version's queue (`ecarsi.resume_queue`).

## 0.4.18 — 2026-10-26

- **An agent's removal stands only when a code check supports its reason** (decision 0025). A removal of 10 or
  more cells as low-quality needs clearly fewer genes or counts, or a clearly higher mitochondrial fraction, than
  the cells nothing removes and no gene of its own; as doublet, half its cells above their library's Scrublet
  threshold and no gene of its own, or in a lineage another lineage's markers on top of its own; ambient and other
  are never removed. Unsupported removals stay, labelled in obs `retained_state`, under the needs_review kind
  `removal_retained`; at cross-sample an unsupported drop becomes a flag and a cell rule drops only on a QC metric,
  not on `doublet_score` or `decontX_contamination`. Every submission schema asks for the evidence before the
  action. Replayed on the released 05_Fuetal, Lung and PBMC68k: 1,074, 774 and 458 removed cells would have stayed,
  among them 05_Fuetal's 259 removed as other with draft evidence and 325 Lung macrophages and T cells removed as
  doublets from the epithelial lineage.
- **Organize pools a library split into files by cell type** (#72): prepare lists obs columns whose values recur
  across sources without shared cell IDs, the planning agent may return merges for them, and the plan check refuses
  unsafe merges. On 05_Fuetal the hint finds exactly its 12 libraries.
- Organize accepts ECA-PP 0.5.6 subset products (result step `subset`) as standardize-form input.

## 0.4.17 — 2026-10-25

- **Zoom-in removes stress by its own rule; the agent may only keep** (#68 part 2, decision 0024). Every zoomed
  lineage is over-clustered to a median of about 200 cells; a candidate has 6 or more stress-panel genes at
  logFC >= 1.5 against the rest of the lineage, and its cells above the 95th percentile of the other cells' panel
  score are stress cells (`zmip/stress.py`; `stress_cells.csv`, `stress_by_cluster.csv`). The host removes them at
  apply (code `stress`) unless the agent keeps their 2.0 cluster with `keep_stress` and evidence; those stay
  labelled and needs_review shows the evidence. An agent's own stress or dissociation removal of 10 or more cells
  stays, labelled; the dying rule is unchanged. Replayed on finished lineages: PBMC68k T/NK loses 0.1 %, 05_Fuetal's
  activated macrophages stay (88 cells go instead of 656), the heat-shock-led stress of its fibrochondrocytes and
  mural cells and of Lung's myeloid and endothelial cells goes.

## 0.4.16 — 2026-10-25

- **A whole-cluster quality drop needs the type phase to agree** (#71). Cross-sample inspect's drop of a cluster the
  type phase kept becomes a flag for review (`host_adjustment` policy `type_kept_v1`; needs_review lists it), as
  #30 already did for clusters kept under the stress policy. A cluster both phases remove still goes, and so do the
  cells inspect drops by a QC metric inside a kept cluster (`cell_actions`), except in a stress-kept cluster. Both
  cross-sample prompts say that cluster size or over-clustering is no removal reason. Replayed on every finished
  cross-sample of pbmc68k, Lung, 05_Fuetal and the gates, the rule changes one decision: pbmc68k round 1 cluster
  25, four normal CD4 T cells dropped for being four.

## 0.4.15 — 2026-10-25

- **OSP QC of a sample of 1-3 cells completes again.** The QC overview JSON writes null for what so few cells cannot
  give (the typical cluster spread, NaN without clusters) instead of failing its strict writer, and the sample ends
  empty as designed (`qc_too_few_survivors`). Since #67 (0.4.10) such a sample failed its compute and so the run;
  05_Fuetal, whose barcode-suffix samples include 1-3 cells, was the first to have one.

## 0.4.14 — 2026-10-25

- **start-dataset accepts a spec with `organize.sample_map`.** `ecarsi.policies` imports pandas only where it reads
  cells: start-dataset runs in the control image, which has none, and the first such spec (tabula-sapiens-clean
  Lung) failed on the import. A test checks the map in a subprocess without pandas.

## 0.4.13 — 2026-10-24

- **Doublets from Scrublet, contamination from decontX, no stress at cross-sample** (decision 0023; #70, first part of
  #68). OSP flags Scrublet doublets instead of removing them. msp removes a cell before annotation by three doublet
  checks against its library's Scrublet threshold (`msp/integrate/doublets.py`): raised RNA within its cluster and
  library; an over-clustering cluster half above the threshold with no gene of its own; a decontX candidate with a
  high score for its cluster and raised RNA. decontX candidates are otherwise judged only for contamination, after
  the type agent (`contamination_check.csv`, code `contamination`). Fragments lose the decontX and dissociation
  tests and compare mitochondria with their own parent core. Cross-sample marks no cluster stress and its prompts
  say so; the mito rule stays. The type agent also gets `osp_labels_<key>.csv`, the per-library OSP labels of
  every cluster.
- **The final sync packs the work archive again when the tree changed** (a `restart-from`, #69); before, an existing
  archive was kept as is, so a redone run's archive was the tree before the restart.

## 0.4.12 — 2026-10-24

- **Resume past a finished cross-sample or zoom-in works again**: the check that a reused stage record equals its
  worker result ignored that the record also names its version (0022), so every resume after such a stage failed
  with "Publication differs from its accepted worker result" (found by the first `restart-from`, 2026-10-24).

## 0.4.11 — 2026-10-23

- **`restart-from`** (#69): `python -m ecarsi.control … restart-from <run_id> --stage cross-sample|zoom-in --round N
  --reason …` redoes a finished or stopped dataset from that stage: the records from it on move to
  `units/<unit>/attic/NN/` (a zoom-in restart keeps that round's cross-sample), the stages before are reused through
  the resume checks, the redone stages and the display syncs get new pool request ids (`<unit>/restarts.json`
  counts the restarts; the pool would otherwise replay the old receipts), and they run on the current version
  (0022). For refining one stage at a time on the same OSP results.

## 0.4.10 — 2026-10-22

- **OSP QC stops removing real cell types** (#67): the library-size and gene-count rules keep only their lower
  bound (a large cell type is not low quality; doublets are Scrublet's job) and set it per coarse Leiden cluster
  (`osp/qc.py` `_lower_cutoffs`: a clean cluster, 200+ cells with a spread at most 1.5 x the typical cluster
  spread, is judged against its own median minus 5 typical spreads; a messy or small cluster against the
  sample's median - 5 MAD; never below the hard minimum, now 400 counts and 200 genes); the share of counts in
  the top 20 genes is reported, not used to remove cells; the mitochondrial rule is median + 5 MAD and above
  15 % (was 3 MAD and 8 %), hard maximum 40 % (was 25 %). `qc_reason` says `low_counts` / `low_genes` instead of
  `mad_outlier`; `qc_removed.csv` carries each cell's cut-offs (`qc_min_counts`, `qc_min_genes`) and cluster;
  `qc_summary.csv` and `<sample>_qc_overview.json` record the sample bounds, the cluster cases and the
  mitochondrial bar, `<sample>_qc_cluster_cutoffs.csv` the per-cluster table. On pbmc68k this removes 2,564
  cells instead of 3,669 (the issue's reconstruction); earlier runs are not redone. Follow-up from the pbmc68k run
  (8 libraries): a messy or small cluster takes the lower of the sample bound and its own median - 5 x typical
  spread (classical monocytes sharing a cluster with cDC2 lost a fifth of their cells to the T-cell sample bound);
  and Scrublet's automatic threshold counts as failed when fewer than 25 % of its simulated doublets exceed it
  (`SCRUBLET_MIN_SIM_ABOVE`; per library the threshold sat at 0.51-0.60 with 2-4 % above it and called 106
  doublets where the pooled run called 1,276): no doublet is called at OSP, `doublet_score` stays in obs, and
  `qc_summary.csv` and the report carry `doublets_called` and `scrublet_sim_above_threshold`.

- **Replay a frozen hard case** (#14 step 3): `ecarsi.stages.cases.restore` rebuilds a case's files under a new
  folder with every reference rewritten (a JSON that references a restored file gets the new path and digest),
  `replay_spec` rebuilds the cross-sample or zoom-in session with this code's prompt and tools under a fresh session
  id, and `ops/replay-case.py prepare|start|wait|report` runs it as an AgentWorkflow on a version's queue, with the
  models of a chosen bridge, and compares its process metrics (turns, tool calls, submissions, rejections, tokens,
  minutes, decision actions) with the original's.
- **check_genes' summary matches its matrix by digest** (#65): `cluster_genes.npz` records the integrated.h5ad's
  sha256 beside its path, so a restored or moved evidence folder (a replay) still reads the summary instead of the
  whole matrix; a summary written before this still matches by path.
- **The image pair is published on ghcr.io** (`oras://ghcr.io/chansigit/eca-rsi/rsi-{control,science}:<stamp>`);
  INSTALL.md A.2 says how to pull it instead of building it.

## 0.4.9 — 2026-10-09

- **The final display sync asks for 2 h, not 4 h** (#64): HQ places a task only on a worker with its time request
  left, so at a batch's end a dataset's last step waited for a worker with 4 h left (6.2 h for the v0.4.8 gate, two
  datasets in batch 3). 110 final syncs took at most 32 min (median 2 min).
- `ops/run-health.py` reads the integration steps from stderr.log too (msp logs there).

## 0.4.8 — 2026-10-09

- **One shared agent-tool layer for cross-sample and zoom-in** (#59): `stages/tools.py` holds `read_evidence`,
  `list_evidence`, `deg_query` (deg_lookup, deg_sql), `check_genes`, `check_qc_scores` and `run`, the tail of every
  tool call (rejection hint, AMEND_NOTE for a submission with a draft, state.json and result.json); each stage's
  `tool()` keeps only its own tools and its submissions (`answer`, `submit*`). `crosssample.py` and `zoomin.py` are
  formatted at 160 columns with the same AST. Per-sample keeps its tools: its evidence is a live clustered.h5ad
  read by OSP and its results carry text/error. Behaviour-neutral: the tool tests pass unchanged.
- **A DEG lookup imports no numerics** (#59): `DegTables` moved from `msp.evidence` to the standard-library
  `msp/deg_tables.py` (pandas only where it builds from CSVs and where deg_sql formats rows), the zoom-in keys to
  `zmip/keys.py`; the imports of a deg_lookup call fell from 1.4 s to 0.2 s. `msp.evidence` and `zmip.scheduled`
  still export the names; `tests/test_tool_imports.py` holds it.
- **`ops/run-health.py`: where a batch's time goes** (#60), the batch-2 audit's five scripts as one report: per run
  elapsed time split into DEG, compute, tool calls, queue and the gap (model turns, orchestration); per pool operation
  core-hours, CPU efficiency, durations, failures and RSS kills; integration step times from each integration's
  stdout.log; model turns per stage, latency, tokens and submissions rewritten after a rejection. Cut at the audit's
  time it gives batch 2's 170 dataset-hours: gap 38.0 %, compute 35.4 %, DEG 19.4 %, tools 6.5 %, queue 0.7 %.
- **`ops/start-periscope.sh` returns at once over ssh**: `cd /tmp && cmd &` backgrounded a subshell that held the
  ssh caller's output until Periscope exited (the 2026-10-09 plane move); the `cd` now runs before the background
  command (checked: 20 s → 1 s for a 20 s command).
- The control plane stays started by hand in the owner's job (#62 closed): Sherlock's submit filter rejects a plane
  job whose script waits while the components run.

## 0.4.7 — 2026-10-08

- **Each stage names the version that ran it**: cross-sample and zoom-in publications carry `version`, a round record lists its stages' `versions`, the unit the union with per-sample's (the first 0022 gate recorded only the unit's own version although three of its stages ran on the next one).
- **A dataset never moves to an older version**: `current_queue` compares the versions' `published` times, so a gate on a candidate newer than current stays on it (the first gate of 0022 moved its unit to the older current version and tested nothing).
- **A running dataset moves to the current version at every child workflow, and four brakes** (#61, decision 0022,
  owner 2026-10-08). `common.start_child` asks the `before_child` activity for the current version's queue (when a
  coordinator polls it) and starts the unit, per-sample, sample, cross-sample and zoom-in children there; each
  per-sample publication and round record names its version and a unit or dataset publication lists `versions`;
  `resume-dataset` resumes on the current version. `loop_control.json` `brake: round|stage|step` (the old `pause`,
  `stop_after_round`, `pause_after_stage` stay as aliases); `step` admits no new sample, stage or round and lets the
  running ones finish; the hard brake `brake <run_id> --hard --reason …` terminates now and keeps everything
  resumable.
- **`ops/worker-node.sh` runs the worker script of `INFRA`'s version**, no longer the image's copy, so a GPU job
  submitted with it joins as a GPU worker (#58) once `INFRA` is 0.4.6 or later.
- **Zoom-in reassign follow-ups (#55):** a proposal with several refused reassignments gets one rejection naming
  every entry (65 lineage sessions of batches 1-2 spent a turn per entry); needs_review `reassigned` items carry
  their cell counts; a recurring move is matched on the cells across every earlier round, not on the latest
  round's target label (1,312 repeat movers were missed behind renamed labels or a quiet round).
- **Tests: one layer in 10-30 s, the whole suite in about 1.5 min** (`ops/test-lane.sh <layer>|all`, pytest-xdist).
  The suite took 6 min on one core; 160 s of it were four cross-sample workflow tests paying `check_pool`'s 20 s
  activity-side wait for each 'waiting' answer, now switched off there (tests/test_long_poll.py covers the wait).
- **ECA-PP's sample column may leave a few cells blank** (#56, owner 2026-10-08): up to 10 % of a source's cells
  (`upstream.ECA_PP_BLANK_MAX`) are dropped before OSP as `eca-pp-blank-sample`, ledgered and listed under
  needs_review `policy_excluded`; before, any blank cell handed the source to the organize agent (Li2019_skin's
  patient column, 5.5 % blank, became 198 amplification batches).
- **The sample apart from the batch** (#56, ECA-PP 0.5.5, owner 2026-10-08): when ECA-PP's batch is a condition or
  sex grouping, or none qualified, its `sample_unit` `sample` names the rung-1 column (PanSci: `sample_id`, age x
  sex) and organize takes the samples from it (`eca_pp_sample`) while Harmony keeps ECA-PP's batch; before, the
  samples of heart_Prkdc and lung_Rag were the age groups. Also fixes f7beb93, which gave every ECA-PP library or
  batch decision without blank cells the whole-source rationale and `confirmed_single`.

## 0.4.6 — 2026-10-08

One repository with the kernels and the agent harness (decision 0018, first numbered 0.4.5), code versions that run
side by side and ship without switching images (decision 0019), one stress panel and mitochondrial rule for every
species (decision 0020), hard agent steps frozen for replay (decision 0021), and a performance pass measured on batch 2
of parse-5M: the Wilcoxon DEG, minor-sibling QC and check_genes take seconds to a minute instead of tens of minutes,
with identical outputs; lookup tool calls start 5-7 s sooner; a rejected proposal can be amended instead of rewritten.
Lint rules and the tests run on GitHub.

- **A GPU job joins the pool as a GPU worker (#58).** `container/worker-node.sh` re-enters a job with a GPU grant as a
  job step that holds its GPUs (`srun --gpus=N --mem=0`) and starts `slurm-worker --gpu` there, as `add-worker` does;
  started in the batch step, a GPU job joined CPU-only and its card idled (batch 2, 46924984: 6 h, 0 % GPU). INSTALL.md
  A.7 gives the GPU `sbatch` line. `ops/worker-node.sh` still runs the image's copy of the script until it follows
  `INFRA`.

- **Per-sample compute asks 0.5 MiB per cell instead of 0.4.** In batch 2, 43 of 222 `osp.compute` attempts on
  20k-cell parse-5M chunks were killed at 8.5-9 GiB and succeeded on retry with peaks up to 10.0 GiB; a 20k-cell
  chunk now asks 10.8 GiB.

- **Wilcoxon DEG ranks only the stored values: 20-40x faster, the same tables to the bit.** Scanpy's
  one-vs-rest Wilcoxon densified every gene chunk and ranked all cells on one thread (`settings.n_jobs` 1): 78 % of
  its time in `rankdata`, the cost of the parent-core DEG (15-31 min of every integration), the DEG pool tasks (164 of
  batch 2's 407 core-hours) and zoom-in's lineage markers (median 19 min). `msp.deg_logging` now replaces
  `_RankGenes.wilcoxon` (scanpy 1.12.4) for sparse X, reference "rest", no tie correction: per gene it sorts the
  stored values only, the cells without one tie at zero (rank known in closed form), and sums ranks per group on the
  task's CPUs (numba, column blocks of 2^26 values). Ranks are halves of integers, so the rank sums are exact in
  float64 and everything after them is Scanpy's own code; other forms run Scanpy's method. zmip's `lineage_markers`
  calls it through `msp.api.rank_genes_groups`. On kidney_male of batch 2 (254,240 cells, 56,406 genes, 314M stored
  values): parent-core DEG (211k cells, 23 parents) 1,235 s -> 45 s on 2 CPUs (36 s on 4), global DEG (30 groups)
  1,292 s -> 56 s (44 s), local DEG (78k cells) 230 s -> 27 s (24 s), lineage markers (12 lineages) 1,497 s -> 49 s
  (37 s); all four tables identical (`DataFrame.equals`, gene order included), lineage_markers.csv byte-identical,
  peak RSS unchanged except the local comparison (+0.4 GB). `tests/msp/test_wilcoxon_parity.py` holds the parity on
  sparse data with ties, negative values, stored zeros and an untested group. The kernel is cached in the pool's
  `NUMBA_CACHE_DIR` like osp's decontx kernels: a later process starts it in 1.4 s instead of 4.0 s.
- **A rejected proposal can be amended instead of rewritten.** `submit_decision` (cross-sample), `submit_types` and
  `submit_quality` (zoom-in) accept `{"amend": true, ...}`: the given entries replace those of the session's last
  parsed submission by identity (clusters by `cluster_id`/`cluster`, samples by `sample`, boundary reviews by their
  label pair; new ones are added), other given fields replace theirs, and the merged proposal is validated whole as
  before (`contract.amended`). Every rejection after a parsed submission says so, and the three checklists ask for
  it. In batch 2, 403 rejected submissions were rewritten whole (10-26k characters each), a fifth of the model time;
  half of all decision and quality submissions were such rewrites. A zoom-in quality rejection's hint no longer
  loses the tool's name to the lineage's.

- **Lookup tool calls no longer import scanpy.** Every agent tool call is a fresh `python -m ecarsi.stages.<stage>
  tool` process, and before this each cross-sample and zoom-in call imported msp's integrate stack (scanpy, anndata,
  sklearn, numba, matplotlib, zarr) before knowing which tool ran. Now `msp`, `zmip` and `osp` load their submodules
  on first use (PEP 562; `from msp import integrate_adata` still works), msp `evidence` imports scanpy only in
  `deg_frame` and msp `annotate` matplotlib only in `_plot`, and the stage `tool()` functions import kernel names in
  the branch that uses them. In the compute image: read_evidence 7.5 s -> 0.8 s end to end, deg_lookup and deg_sql
  7.5 s -> 2.3-2.5 s (they still import numpy, pandas and scipy, 1.7 s), outputs identical;
  `tests/test_tool_imports.py` holds the import set.
- **Minor-sibling QC no longer waits minutes on scipy's exact Mann-Whitney.** For a sibling of at most 8 cells
  without ties scipy computes the exact p-value with a recursion quadratic in U: one test against the ~280k pooled
  core cells of a parse-5M round took minutes, and the step took 3-33 min per integration in batch 2 depending on how
  many such siblings it had. `msp.integrate.fragments` now counts the same null distribution as the coefficients of
  the Gaussian binomial in exact integers, linear per factor and cached per shape: 0.7-3 s, p-values within 3e-13 of
  scipy's (400 random cases), every other test unchanged. On a 294k-cell eye_male round: 503 s -> 4.9 s, the same
  minor_sibling_qc.csv byte for byte.
- **A proposal that does not parse gets a hint at its break.** `contract.json_hint` quotes the text around the
  character the parser names and says what breaks there (a missing or extra bracket, brace, comma or quote); only
  text after the document still gets the old note. In batch 2 the breaks were braces of nested `evidence` objects in
  20-26k-character proposals, and the old note pointed the model at the end of the document.
- **The fractal marker heatmap has a size (#31).** It draws at most 150 marker rows (each parent's first markers;
  `fractal_markers.csv` and the expression tables keep 10 per parent) and stays under 16 Mpx by lowering its DPI. In
  batch 2 it grew to 378 rows x 200 fragments, 9853x12055 px; 22 of its 285 copies exceeded the provider's 36 Mpx.

- **Figures fit the provider's pixel limit (#31).** `stages/common.png_url` scales a figure above 36,000,000 pixels
  (Ark's per-image limit, quoted by its 400 error) down to fit before it reaches the model. In batch 2 a 4237x9631
  figure failed every attempt of an eye_male cross-sample session, on turbo and on the pro fallback, until the session
  restarted.

- **check_genes and check_qc_scores no longer load the expression matrix (#57).** Where integrated.h5ad is written
  (cross-sample integrate and refine, zoom-in lineage compute and refine), `cluster_genes.npz` beside it holds every
  gene's per-cluster expression sum and expressing count (msp `gene_summary`), naming the file it describes;
  check_genes answers from it (`gene_table_summary`, the same text as `gene_table`) and falls back to the matrix
  when the summary is missing or describes another file. check_qc_scores reads obs and uns only. On a 231k-cell
  parse-5M dataset: 54,750 numbers of 300 queries identical, summary built in 7 s (11.5 MiB), a query 45 ms instead
  of 1.3 s plus loading and hashing the 4.3 GiB file; the tools' memory no longer grows with the cell count (the
  RSS-budget retries of check_genes on parse-5M).

- **Every needs_review category comes out of a release (#47).** `tests/test_release_review_categories.py` builds one
  release input that touches every category of `review.KINDS` and requires the gen2 builder
  (`stages/release.review_items`) to produce each of them, so a category can no longer exist only on paper or only on
  the gen1 pages (#46). `review.collect`, the gen1 reader, is documented as frozen: it renders the runs of the layout
  removed in 0.4.0 and decides nothing new.

- **A minimal lint rule set (#48).** `[tool.ruff]` in pyproject selects one statement per line (E701, E702, E703), no
  unused imports or variables (F401, F841) and no undefined names (F821); `tests/test_lint.py` runs `ruff check`
  (ruff 0.16 from the pytest directory). The 483 existing findings are fixed: statements joined by `;` or after `:` are
  split by formatting only those statements (every changed file has the same AST as before), unused imports and
  variables removed. No behaviour changes.
- **Tests on GitHub (#49).** `.github/workflows/tests.yml` installs the control lock's package versions and runs the
  lint rules and the tests outside `SCIENCE_ONLY` (`tests/conftest.py`, collected only without `ECA_TESTS=control`) on
  every push to main or dev and on pull requests; the stale PyPI workflow is gone. Three tests that start Python with a
  clean environment now pass `LD_LIBRARY_PATH` through, which an interpreter with a shared libpython needs.

- **A release convention (#50).** A release is a version whose commit bumps the patch number in `pyproject.toml` and
  gives the changelog's entries their own `## 0.4.x` section; after its gate it is tagged `v0.4.x` with a GitHub
  release (INSTALL.md A.10). `ops/publish-version.sh` records the commit's `package_version` in `version.json`.

- **The control page in a terminal (`eca-rsi top`, `ops/rtop`).** Periscope's `/_control/` records in a colour
  terminal, refreshed every 2 s (`--interval`, `--once`; `q` quits, `r` refreshes): workers with CPU and memory
  meters, a ten-minute CPU sparkline, slots, tasks and time left, then the tasks they run; models; the pool's
  running operations, waiting requests and infeasible reasons; the datasets at work and what each computes; node
  productivity; the failed attempts of the window, repeats of one dataset and operation folded into one line. Side by
  side from 150 columns, stacked below. It renders `control.snapshot()` like the page (read-only, no connection,
  tests/test_monitor_isolation.py), and a record older than 3 minutes shows as silent. The page's status totals and
  recent failures moved into `control.status()`, which both use. `rich` becomes a declared dependency (already in
  the science image).

- **Organize planning reads before it decides (#54 follow-up).** The planning prompt now opens with a procedure (`prompts/organize_procedure.md`): read every source profile with `inspect_source(column=null)`, ask only for columns listed in `obs_columns`, rest every decision on values read and name them in the rationale, submit and correct. `inspect_source` answers a column that does not exist with the source's real column list, and reads the text "null" as null. Found on the glm-5.3-flash gate (2026-10-07), which guessed 27 column names and never submitted a plan; `plan.md` no longer claims the profiles are in the message.
- **More model keys and endpoints (#54).** A catalog entry may name the variable holding its key (`key_env`) with its
  own `url`, so a second key or another endpoint of a provider (Ark Agent Plan `/api/plan/v3`) sits beside the
  first; such entries are exempt from one-URL-per-backend. Keys may live in `~/.config/ecarsi/keys.env` (mode 600,
  `ECA_KEYS_FILE`), read by runners and pool turns before `~/.bashrc`. A dataset or gate chooses another calling
  order by its `bridge_root`: `ops/new-bridge.sh` makes a second bridge with its own catalog, `ops/gate.py start
  --bridge=` runs a gate on it, `BRIDGE=` on the command line of `ops/control-plane.sh` starts its dispatcher and
  runners; the launcher matches a bridge's processes by its exact root and logs them apart.
- **Hard agent steps are frozen before their evidence is pruned (decision 0021, #51, #14 step 1).** The run's
  `published` display sync, which the dataset workflow awaits before it completes, copies every hard session
  (restarted, context reset, or at least 2 rejected submissions) with the files its records reach within three
  references into `<archive_root>/_cases/<collection>/<dataset>/<run>/`, each file once per run and checked
  against its sha256; 24 GiB per case and 96 GiB per run, skipped cases listed with the reason. No shared
  component changes.
- **Every model turn records its size, latency and failure class (#52, #31 step 1).** The turn's `result.json` gains `provider_calls` (per HTTP request: bytes, inlined images and their bytes, latency, status, tokens, error code) and their totals `input_tokens`, `output_tokens`, `images`, `image_bytes`, `latency_s`, plus `error_class` (timeout, rate_limit, context_too_long, output_limit, parse_error, other). Written by the version's runner (or pool task); the shared bridge is unchanged. `ops/turn-report.py <run root>` groups a run's attempts by class and size, and classifies older attempts from their error text. `harness_bridge` exports its context-limit messages as `CONTEXT_LIMIT_MESSAGES` for both.
- **needs_review lists the samples the inclusion agent excluded (#46).** The gen2 release never produced the
  documented `sample_excluded` category: one item per excluded sample, with its cell count and the agent's reason,
  built from the `sample_excluded` rows of `cell_exclusions.csv.gz`. Found on Li2019_skin's first batch-1 release
  (5 samples, 37 cells).
- **One stress panel and one mitochondrial rule for every species (decision 0020, #29).** A package `genesets/`
  shared by osp and msp. `is_mito`: an MT- prefix or the bare names of rhesus, cynomolgus and mouse lemur (ND1, COX1,
  CYTB, ...), the rule of stangene.mito; OSP's `pct_counts_mt` and msp's `mito` mark use it, OSP's summary records
  `n_mito_genes`, and a sample with none is listed in needs_review. `is_stress`: 35 genes chosen from eight published
  signatures by their coherence with the core in 34 human and mouse atlases, matched by symbol or Ensembl ID in eight
  species; it replaces both OSP's 140-gene `DISSOCIATION_GENES_HS` (dissociation_score, fragment QC's dissociation
  test) and msp's 25-gene `STRESS_GENES_CORE` (stress_clusters.csv). `genesets/stress_panel.tsv` records every gene
  considered with its evidence and reason. OSP's `mt_prefix` argument is gone.
- **Worker nodes join by themselves (#44).** INSTALL.md A.7 documents `ops/worker-node.sh` as the way to submit
  workers on this deployment (Slurm on Sherlock, not a mechanism of the package), with a bigmem example, and what
  `switch-images.sh` does to such jobs.
- **Fragment QC needs an effect size (#27).** A test of msp's minor-sibling fragment QC hits only on p < 0.05 and
  AUC >= 0.7 (`MIN_AUC`, the rule decision 0017 uses for dying cells); `minor_sibling_qc.csv` gains `<test>_auc`. Each
  `fragment_qc` exclusion records the tests that hit, and needs_review lists fragment removals per round, stage and
  tests (`fragment_removed`).
- **Inspect cannot drop what the stress policy kept (#30).** A cross-sample quality drop of a cluster the type phase
  kept under the stress policy becomes a flag with a `host_adjustment` (`guard_retained_drops`), listed in
  needs_review.
- **Inclusion reads the UMAPs of the samples it excludes (#33).** Every sample inventory is still required; a cluster
  UMAP only for each excluded sample, so a unit of 196 samples fits one session.
- **Mitochondrial genes are their own axis (decision 0017, amended).** msp's stress-gene rule no longer counts MT-
  genes. `stress_clusters.csv` gains `n_mito_hits`, `mito_genes` and `mito`: a cluster under a quarter of its local
  siblings' pooled cells with more than 3 MT- genes among its top 10 against them is `mito`, `recommend_removal`,
  and supports a `dying` removal of 10 or more cells (`guard_stress`); a stress or dissociation removal still needs
  the stress mark. The prompts say so, and cross-sample's type checklist lists `dying`.
- **The gate checks the display zone's links (#41).** `gate.py check` renders the zone with Periscope's renderer,
  follows every link of its pages and reports, and fails on a target the zone lacks or one outside it
  (`display.broken_links`). The walk it shares with the display sync now reads a unit page's links from the unit: in
  a run of several units, files linked only from a unit's reports (tables, figures) never reached the display zone.
- **Periscope split by responsibility (#43).** `ecarsi/ui/serve.py` (2,055 lines) and `index.py` (1,576) become
  `serve` (HTTP handler, command line), `registry` (dataset list, display zones, scan-add and the other subcommands),
  `fleet` (dataset summaries, their cache, control-plane verdicts), `home` (navigator and overview), `index` (run and
  unit pages), `gen1` and `gen2` (each generation's unit state and page; `gen1` goes when the old runs do) and `common`;
  the CSS and JavaScript moved from Python strings to `ecarsi/ui/static/`. No module is above 600 lines. Code moved
  unchanged: the pages of four real runs (gen 1 and gen 2), the overview and the navigator render byte-identical before
  and after.
- **The scripts and zmip are inside the layer test (#42).** `tests/test_layers.py` checks that every repository name
  the scripts in `ops/` and `container/` import, or name in their shell lines, still exists, so moving a module they
  use fails a test (the pruner broke silently on the 0.4.3 move). zmip now reaches msp only through `msp.api` (10 more
  names there), and msp's aliases kept for 0.3 callers (`evidence.components`, `report.csv_table`, `report.img`) are gone.
- **Zoom-in low-confidence keeps no longer flood needs_review (#45).** A QC cluster's keeps at low confidence share
  one `inspect_flag` line with their intersections and cell counts, and intersections under 20 cells
  (`release.LOW_KEEP_MIN_CELLS`) are left out. On gate-20261006-0202 the 123 such lines (1-16 cells each) become none.
- **Periscope's background scripts open no tunnel.** `ops/start-periscope.sh` and `PERISCOPE_DOMAIN` no longer pass
  `--ngrok` (Sherlock forbids unattended tunnels), and `ops/restart-periscope.sh` no longer waits 60 s for an ngrok
  session to end. `ecarsi serve --ngrok [--domain D]` stays for attended sessions in the foreground.
- **A version can bring its own images (decision 0019, step 5).** `warm_pool configure-runtime` registers every runtime
  it selects and the one it replaces (`--register-only` adds one without making it current); a version's pool
  requests take the runtime of the compute image in its `version.json`; `add-worker --image` starts a worker of a
  registered image, which declares that image's runtime; the scheduler marks a request `infeasible` while no live
  worker declares its image runtime; a version's coordinators and runners run in its control image.
  `publish-version.sh` takes `VERSION_IMG` / `VERSION_SCIENCE_IMG`. INSTALL.md A.11.
- **Contracts on the files versions share with the shared components (decision 0019).** `pool-request/1` (a pool
  request, written by any version, read by the shared workers) and `turn-plan/1` (written by the shared bridge, read
  by the version that runs the turn); writers check before they write, the workers and turn executors after they
  read. `ops/publish-version.sh` refuses a version that would write a version of a shared file (`contracts.SHARED`)
  the shared components do not know.
- **The compute image's Python environment is locked (decision 0019, step 5).** `container/science-requirements.lock`
  pins the 118 distributions of `/opt/rsi-python` with their hashes; installed from it into the base image, they
  reproduce the image's environment file for file. INSTALL.md B.5 has the command.
- **Versions on the control page (decision 0019).** fleet-status records each workflow's task queue, and
  Periscope's `/_control/` names the version each running dataset runs on. `ops/control-plane.sh` keeps the two
  settings apart: `VERSION` (or the current version) for coordinators and runners, `INFRA` for the shared components.
- **No more workflow patch markers (decision 0019).** A version replays only the histories of its own task queue,
  so the `workflow.deprecate_patch` lines are gone and the replay check is no longer a deployment step. CLAUDE.md,
  INSTALL.md (new A.10) and the decisions describe shipping a change as a version.
- **Retiring a version (decision 0019).** `ops/retire-version.sh <name>` stops a version's coordinators and runners once
  no execution runs on its queue (refused for the current version) and lists its datasets that ended unfinished;
  `ops/count-wf.py` counts running executions per task queue.
- **The kernels lose their standalone flows (#28).** osp, msp and zmip keep what their `api` modules reach: their
  command lines, agent flows (osp `propose_annotation`, msp `inspect_clusters` / `annotate_clusters`, zmip
  `annotate_lineage` / `plan_lineages` and the lineage runner), msp's dask endpoints, agent checkpoints and
  `run_multi_sample_pipeline`, zmip's `runtime` identity and `msp_compat` re-exports are deleted (about 4,800 lines and
  2,700 lines of tests), and so is the generation-1 `eval/` replay (its notes are in `docs/history/eval/`). No kernel
  imports `harness_bridge` (test_layers). One list of removal reasons, `msp.annotate.REMOVE_REASONS`, now including
  `dissociation` and `dying`: cross-sample accepts them as zoom-in did, and decision 0017's guard checks them in both;
  one batch guard, msp's, for cross-sample and zoom-in.
- **The first version is current (decision 0019, step 3).** Version `ded8588df51d` passed the gate beside
  production (all 23 workflows on its queue) and is current; its 4 coordinators and its runners serve every new
  dataset, and the image's coordinators on `ecarsi-durable-v2` are stopped. `ops/control-plane.sh
  start|stop|restart|status` without `VERSION` now runs the current version's coordinators and runners beside the
  image's shared components, so a plane restart no longer brings back coordinators on the old queue.
- **Code versions side by side, step 1 (decision 0019).** The machinery is on main and inert until a version is
  published: `ecarsi.version()` / `ecarsi.task_queue()` (a queue per version, read in the coordinator's `main`
  because Temporal's sandbox forbids file access while it imports workflow modules; a new test loads every workflow
  in the sandbox from a checkout and from a version); pool requests of a version carry its directory first on the
  Python path and a `placement` (the image runtime's digest) that HQ and the node-local numba cache key on;
  bridge requests record the version, whose turns keep their own adapter and go to that version's runners
  (`<version>.<model key>`) or to a pool task on its code; `container/control-plane.sh` takes `VERSION` (coordinators
  and runners of one version, matched by queue so versions never stop each other's) and `INFRA`;
  `ops/publish-version.sh`, `ops/start-version.sh`, `ops/set-current.sh`; `ops/run.sh` and `gate.py` take `VERSION`;
  the resume helpers resume on each run's own queue.
- **One repository (decision 0018), 0.4.5.** osp, msp, zmip, standissect-lite and agent-harness-bridge now live at
  the top of this repository with their histories (`git log msp/` reaches msp's first commit); their tests are in
  `tests/<package>/` and run with the suite, their READMEs and changelogs in `docs/kernels/<package>/`. Import names
  are unchanged. The images take the packages from the `git archive` snapshot and lose their old wheels
  (`ops/build-images-update.sh` checks each comes from `/opt/eca-rsi`); `ops/run.sh` drops `DEV_PATHS` and
  `ECA_SIBLINGS`. `tests/test_layers.py` scans the merged packages: none imports `ecarsi` (msp's dead
  `ecarsi.pool` endpoint is gone), osp/msp/zmip may import only the packages listed in `MAY_IMPORT`. One version for
  everything; the merged packages keep their last release number as a constant. The former repositories are archived.
- **Stress policy (decision 0017, issue #9).** Spec key `stress_policy`: `remove` (default) or `keep`. Under remove,
  an agent's removal of 10 or more cells as stress or dissociation stands only when msp's `stress_clusters.csv` marks
  its cluster, as dying only on a clearly higher mitochondrial fraction or fewer genes than the same identity
  (Mann-Whitney AUC ≥ 0.7, p < 0.05); the code keeps the others, as it keeps batch-only removals, and records why in
  the decision's `host_adjustment`. Under keep they always stay, and so do fragments removed only by the dissociation
  or mitochondrial test and OSP dissociation-stress drops. Retained cells keep their labels and carry obs
  `retained_state` into `final.h5ad`; `cell_ledger.csv.gz` adds `retained_state`/`retained_stage`; needs_review adds
  `stress_retained`. The zoom-in prompt no longer says "default to remove". Cross-sample type removals now record
  their confidence, so needs_review `removed` sees medium and low ones. A paused run resumed after the deploy applies
  the rules from its next stage on.
- **Release review links resolve (#26).** The needs_review rows `removed` and `policy_excluded` linked
  `cell_exclusions.csv.gz` beside the unit instead of `release/cell_exclusions.csv.gz`, and `agent_skipped` linked an
  absolute path; both are unit-relative now. Found by rendering a finished gate's display zone and following every link.
- **Remote `add-worker` carries the library path.** It ran the host Python over `ssh <node> '<python> …'`, whose shell
  loads no modules since `~/.bashrc` loads `~/pp` in interactive shells only (2026-10-05); the module-built Python then
  could not find `libpython3.12.so` and the image switch left the pool with no worker. The remote command now gets this
  side's `LD_LIBRARY_PATH`, and `switch-images.sh` prints a failed add-worker's error instead of a blank line.
- **No workflow patch branches left.** All 21 `workflow.patched` branches of the stage workflows lost their old path;
  each patch id keeps one `workflow.deprecate_patch` line so the histories since 2026-10-04 still replay (139 of 141;
  the scale test's cross-sample and zoom-in predate DEG batching by cells). The dead organize `submit_plan` activity is
  gone and organize's tools are sized by `stages.resources.size`. Deploy only at 0 running executions.
- **Turn results are contract `turn/1`** (outcome one of seven, a worker record), checked by both writers and the reader.
- **Workflow tests run on Temporal's time-skipping test server** (`tests/temporal_env.py`): the real workflow classes,
  fake activities and child workflows registered under their real names, real updates, queries, timers and
  continue-as-new. No test patches `ecarsi.control` internals or `temporalio.workflow` any more.
- **The pool names no stage operation.** `warm_pool/budget.py` moved to `stages/resources.py`: the measured ceilings,
  CPU caps and `from_cells` / `from_artifact` / `from_compute` / `from_deg_buffers`. Stage code sizes each request
  where it is built (`size` in the three stage workflows, organize prepare and `stages.evidence.plan` for every
  tool call); `warm_pool.state.submit` applies only the operator's online `ceilings` (`operator_ceiling`).
  `tests/test_layers.py` fails when a warm_pool module names an operation of the table.
- **Stage programs and stage workflows share code through `common` modules only.** `stages/common.py` holds sealed
  bundles, artifacts, `png_url` and the DEG comparisons (from `stages/persample.py` and `stages/crosssample.py`);
  `control/common.py` holds `call`, `await_pool`, `handoff`, `stage_with_waits`, `HISTORY_LIMIT`,
  `SKIPPED_CELL_LIMIT` and the DEG fan-out (from `control/persample.py`). Each program pins its own file, `common.py`
  and `contract.py`, so a change to `persample.py` no longer invalidates queued zoom-in requests.
  `tests/test_layers.py` fails when one stage program imports another.
- **The per-sample unit rule lives in ECA-PP only** (eca-pp 0.5.4 `sample_unit`; decision 0016 amended):
  organize maps ECA-PP's verdict (library, batch, whole, stop) to columns; `LIBRARY_MAX_CELLS` and the platform list
  left eca-rsi. The identify-columns result is contract `eca-pp-identify-columns/1`. A pre-0.5.4 result without a
  batch or library stops organize until identify-columns is re-run.
- **MSP 0.5.4**: DEG leaves out the genes no cell of a comparison expresses (a gene expressed in one group only
  is kept); pvals_adj is still corrected over all genes, so the DEG tables do not change. In the scale test no cell
  expressed 20 % of the genes and a single cluster none of 49 % (median).
- **DEG batches follow the cell count** (`control/common.py` `deg_batches`, workflow patch `deg-batch-cells-v1`):
  eight comparisons per request up to 50,000 cells, fewer above, one from 400,000, and `max_in_flight_deg` grows by
  the same factor. In the scale test (418k cells) one request of eight ran 75 min and timed out once while most of a
  64-core node sat idle. Each comparison is computed alone either way, so results do not change. Cross-sample and
  zoom-in share the fan-out loop (`run_degs`). `ops/replay-check.py` takes `--status` and `--where` to replay
  closed histories.
- Cross-sample and zoom-in compute ask 0.12 MiB per cell (was an estimate of 0.15): the scale test peaked at
  0.069 (418k cells, 30.3 GiB) and 0.084 (a 181k-cell lineage).
- Figures above 512 KiB reach the model as a 256-colour palette PNG at full size (`stages.persample.png_url`, used by
  per-sample, cross-sample and zoom-in reads). The 418k-cell `umap__ann_coarse.png` fell from 1.66 MB to 533 KiB; in
  the scale test, turns carrying it failed at the provider after 10 minutes and one cross-sample session died.
- Per-sample `read_evidence` reads figures in fixed pages (offset 0, then each returned `next_offset`). Any other
  offset is an error. In the 2026-10-04 scale test one session read offsets 1–9 after a complete first page, put
  55 images (7.5 MB) in its context, and its next model call timed out three times.

## 0.4.4 — 2026-10-03

Samples and batches follow ECA-PP; large samples no longer need hand-made splits
([decision 0016](docs/decisions/0016-samples-and-batches-from-eca-pp.md)).

- **Organize takes each source's samples from ECA-PP identify-columns** (eca-pp 0.5.3: batch ladder, platform, library):
  the library, else the batch, else the whole source; Harmony only when ECA-PP recommends it. Precedence: the
  spec's `sample_map`, then ECA-PP, then the planning agent (sources without an identify-columns result). A large
  source without batch or library stops at organize unless the platform is split-pool or plate.
- **Chunks**: a sample above 20,000 cells (`sample_map.chunk_cells`) runs per-sample QC as `<sample>.chunkNN`
  chunks that keep the sample as their batch; a chunked unit skips the inclusion agent.
- **Budgets from size**: per-sample, cross-sample and zoom-in compute ask for memory by cell count
  (`budget.from_cells`, raise only); partition and organize execute by file size.
- Periscope's Samples header says where the samples and the batch came from.
- `docs/history/HARD_DATASETS_20261003.md` corrected: correcting PanSci across age and sex is what the atlas wants.

## 0.4.3 — 2026-10-02

Every module now sits in one part of the system.

- **Stage helpers moved into `ecarsi/stages/`**: `organize_execute` (was `execute`), `upstream` (with organize's
  `profile_unit`), `h5ad` (`read_obs`, `open_counts`; was `design` and `downstream`), `inclusion` (was the top-level
  `crosssample`), `osp_worker`, `osp_contract`, `ledger`, `release_state`, `archive`. Pinned program lists follow.
- **`ecarsi/files.py`**: the durable-record helpers (`read`, `save`, `lock`, `immutable`, `reference`, `verified`,
  `digest`) every part used from `warm_pool/state.py`; the pool keeps only requests and receipts.
- **Shared modules import no part** (`tests/test_layers.py`; `display` and `observatory` are the listed exceptions);
  `control/dataset.py` takes run-directory names from `layout`. Organize no longer writes static Periscope pages.
- **Removed**: the `ecarsi.index`, `ecarsi.umapdata` and `ecarsi.harness` shims, `ecarsi.cost` and the sample map's
  unfed agent fallback (`build_mapping` has no `identify` argument).
- **Release gate** `ops/gate.py`: after a switch, runs `~/.config/ecarsi/gate-dataset.json` end to end and checks
  release, degraded steps, lineage reports (#26), display zone and archive (#25).
- Decision 0015 proposes running two image versions side by side; not built.

## 0.4.2 — 2026-10-02

Make the system smaller to explain and harder to break silently.

- **Degraded steps leave a record** ([decision 0013](docs/decisions/0013-degraded-results-are-recorded.md)): a
  report, a copy of readable files, a display sync or a round ledger that fails without failing the run is kept
  under `<run>/degraded/`, listed first in `needs_review` (`degraded`) and marked on Periscope ("N degraded").
  The tests run with `ECARSI_STRICT=1`, where such a failure raises.
- **Boundaries are tested** ([decision 0014](docs/decisions/0014-boundaries-are-tested.md)): the stage programs
  reach osp / msp / zmip only through their new `api` modules (OSP 0.1.8, MSP 0.5.3, ZMIP 0.3.10), which alias
  the 27 private kernel functions eca-rsi used; `tests/test_layers.py` enforces that and which subsystem may
  import which. `ecarsi/contracts.py` names the fields of every shared JSON file; writers and readers check them.
- **Deployment scripts in the repository** (`ops/`, linked from `$BASE/ops`), reading every path from
  `deployment.env`. `build-images-update.sh` replaces a wheel's distribution wherever the image has it (the
  kernels live in the science image's `/opt/rsi-python`). The unused `observatory` component of
  `control-plane.sh` and the `ecarsi/serve.py` shim are gone.

## 0.4.1 — 2026-10-02

- **Explicit sample maps on the control plane**: the dataset spec's `organize.sample_map` (`sources`, `merges`,
  `exclude_cells`, `batch_key`) reaches organize, pinned by content with its request. `sources` override the
  planning agent's experiment column; excluded cells are ledger rows with their reason and `policy_excluded`
  review items. `"batch_key": false` declares a unit one batch: `eca_batch = single_batch` on every cell, so MSP
  and ZMIP skip Harmony and the per-batch HVG vote. A named `batch_key` is checked as before (constant per
  experiment, two or more values).
- **Rejected ECA-PP sources are skipped**, as the local path did, instead of failing organize: the source
  inventory keeps them and every unit's `needs_review` lists them (`upstream_review`).
- Rounds after the first record each cell's experiment (`eca_sample_id`), not its batch value, as the sample
  of its input and exclusion rows.
- Tests run the real MSP integration for a named batch column (Harmony runs) and for one batch (skipped).

## 0.4.0 — 2026-10-02

The control plane is the only way ECA-RSI runs; the local path is gone.

- **Removed the local path**: the CLI commands `run`, `organize`, `persample`, `crosssample`, `zoomin`, `loop`,
  `ledger`, `prune` (`eca-rsi` keeps `serve`, `index`, `umapdata`), `run-eca-rsi.sh`, the modules `loop`, `zoomin`,
  `persample`, `osp_dispatch`, `prune`, `service`, `mirror` (`--mirror`), `agent_retry`, `osp_stage`, and the parts
  of `crosssample`, `downstream`, `ledger`, `design`, `cost`, `policies`, `organize`, `osp_contract`, `osp_worker`,
  `resources`, `run_state` and `layout` only it reached: about 3,900 lines of package code and 2,000 of tests, found by a module-qualified
  reachability walk from the code the control plane runs. With it went the runtime-identity digest
  (`runtime_identity`, `ECA_RSI_DEVELOPER_MODE`) and the environment variables only it read (`AGENT_WALL_MIN`,
  `PERSAMPLE_PARALLEL`, `ZMIP_PARALLEL`, `MSP_BATCH_COL`, `MSP_PYTHON`/`ZMIP_PYTHON`/`OSP_PYTHON`, `ECA_RSI_PAUSE_FILE`, ...).
- Pages still read the local path's layout (generation 1): its runs are served from their display zones.
- Found on the way, not changed: on the control plane the organize plan sets only each source's experiment column,
  so explicit sample maps (`merges`, `exclude_cells`, `batch_key`) have no input; and the study-design context for
  the agents (`ecarsi.design`) was only ever passed by the local path.

## Unreleased — 2026-09-28

The warm-pool scheduler after a week of gen-2 batches (2026-09-24 to 09-28): the two-day maintenance sprint of
09-27/28 replaced the scheduler's own queueing with HyperQueue's, cut the DEG request count eightfold, and ended
with an end-to-end run on real data. Version is still 0.3.2; this entry collects what is on `main` since then.

- **HyperQueue priorities are back, on a patched HQ.** The gap-computation panic that forced priorities off on
  09-19 is an upstream bug (It4innovations/hyperqueue#1135: `WorkerResources::remove*` indexes a worker's resource
  vector with global resource ids). Our fix is PR #1137; the maintainer's #1136 rewrites the same area and also
  covers it. The pool runs a local build of upstream `main` + #1136 + #1137 (`release.hq_priority` switches
  priorities off if that ever has to be undone); `check_hq` accepts 0.26.2 or any later build (ef512b2).
- **Priority = class first, then width** (`hq_priority`: model turn 1000, session tool 800, batch work 0, plus ten
  per CPU). Decided by replaying a journal day under alternative rules: `python -m ecarsi.warm_pool.replay
  --root <pool> --day <day>` (1f5567b, 87c1ce4) rebuilds a day from the workers' task journals with causal lags and
  runs it through a policy. On 2026-09-24 (352k tasks, 13 workers) every variant finished datasets in the same
  time (span ratio 1.01–1.02); only interactive waits differed, and class-first priority cut the p90 agent/tool
  wait from 95 s to 2 s.
- **The scheduler-side hold, backlog cap and drain are gone** (54f1f6b). Every request goes to HQ the tick it is
  seen; HQ orders by priority and, with #1136, reserves cores for wide tasks itself. `release` keeps
  `model_call_resource`, `hq_priority`, the GPU pinning knobs and `pin_wait_seconds` (was `drain_age_seconds`).
- **A request no live worker can hold stays out of HQ** (16412ad): `infeasible: <reason>` in its observation,
  counted per reason under `release.infeasible` in `scheduler.json`, re-checked every tick. The waiting workflow
  still sees `queued`.
- **Release timings come from the journals** (38c550a): `warm_pool measure` writes `pool/measured.json` (per
  operation median/p90 run on cores and cards, p90 wait); the scheduler refreshes it every 30 min and uses it for
  GPU pinning and unpinning unless a knob is set in `config.json`.
- **DEG comparisons run eight per pool request** (0b2d5b2, 622fc5a): `stages.crosssample.deg_batch` verifies and
  maps the shared buffers once, writes each comparison's `deg-<i>/result.json` and a `results.json` manifest;
  `assemble` takes manifests and single results alike. Both workflows gate it with `deg-batch-v1`; `DEG_BATCH_SIZE`
  lives in `control.persample`. The request's timeout is twice the per-comparison budget, not budget × batch: HQ
  matches `time_request` against a worker's remaining allocation, so an hours-long request never lands on a short node.
- Memory ceilings are the values the pool ran on after the PanSci organs (ad82f9c); resume supersedes every
  generation of a restarted session and accepts a publication whose Pool folder was pruned (462f069); the bridge
  summary counts model turns per dataset for Periscope (91e17fc).
- **Verified on real data, 2026-09-27/28:** 11_Shietal (9,163 cells) on two 16-core `normal` nodes plus the plane
  node: cross-sample 47 comparisons → 6 requests (22–44 s, peak 590–670 MB), zoom-in 42 → 6, four rounds, 93
  requests all succeeded first time, `hq_waiting` 0 throughout. Stopped by the owner at round 4 and pruned.
- Operations: Sherlock rejects sleeper jobs, so a worker node is now requested with a job that *is* the worker
  (`ecarsi.warm_pool slurm-worker` over the whole grant; it joins the pool by itself and leaves with the job).
  Deploy guards read the pool's own `hq` binary from `config.json` and exit with `os._exit` (the Temporal client
  can segfault at interpreter teardown and abort a `set -e` deploy after printing its verdict).

## 0.3.2 — 2026-09-19

Remove the first generation's Dask warm pool. Generation 1 runs are no longer resumed — their reports and metadata
stay readable in Periscope, and anything unfinished is recomputed by generation 2 — so the pool that used to feed
them has no remaining user.

- Delete `ecarsi.pool` (client, scheduler, executor, observe, status, CLI), `ecarsi.pool_web`, `ecarsi.compute_policy`,
  `container/dask-pool.sh` and their tests, plus the `pool` extra. Periscope loses the **Warm pool** sidebar button,
  the `/_pool/*` routes and `--pool-scheduler`; it no longer probes a dead scheduler every five seconds.
- Keep the two shared helpers generation 2 still calls: `pool/slurm.py` → `warm_pool/slurm.py` (inventory,
  process fencing; the Dask worker supervisor in it is gone) and `pool/budget.py` → `warm_pool/reservation.py`
  (the Slurm-allocation memory ledger).
- `OSP_COMPUTE_ENDPOINT` accepts only `local`; the `pool` / `auto` offload went with the pool. msp's own
  `MSP_COMPUTE_ENDPOINT=dask*` endpoints are untouched — they are an optional extra generation 2 pins to `local`.
- Nothing in the package imports dask any more.

## 0.3.1 — 2026-09-17 (branch `gen2`)

The second generation (Temporal control plane, HyperQueue warm pool, durable model-turn bridge, stage programs),
developed as feature/warmpool-v2 since 2026-09-14, integrated on one branch and given a package structure. The first
generation (`eca-rsi run`, Slurm pool, batch admission) keeps its modules where 0.3.0 left them.

- Move the flat gen-2 modules into `ecarsi.control` (work_coordinator as `control.coordinator`, temporal_service, *_workflow), `ecarsi.agent`
  (agent_bridge, agent_session, agent_dispatch, …; named `agent` so that `bridge` means only the external
  agent-harness-bridge package), `ecarsi.stages` (organize/persample/crosssample/zoomin `_v2`, dataset_release),
  `ecarsi.warm_pool.budget` (operation_budget) and `ecarsi.observatory` (dev_observatory); `python -m
  ecarsi.control|agent|observatory` entry points.
- The observatory's web server is gone: Periscope (`ecarsi serve --control-plane <run dir>`) mounts the same page and
  APIs at `/_control/` (`observatory.ControlPlane`; sidebar item "Control plane"); `container/control-plane.sh`
  starts Periscope for the run directory. `ecarsi.observatory` keeps `status` / `releases` / `tokens` / `temporal-ui`.
- A dead agent session restarts once (`control.coordinator.run_agent`: new session id `-r2`, directory `restart/`,
  same evidence; `restart.json` names the superseded session and resume treats that session's requests as
  superseded, as it now does for context resets). A second death skips the sample (finalized unannotated, prior
  label `unannotated`, `skipped_samples` in the per-sample publication, needs_review kind `agent_skipped`) or the
  lineage (kept with its cross-sample labels, `skipped_lineages` in the zoom-in publication, plan reason); a
  cross-sample session only restarts. Skipped cells above 10 % of a stage's input (`SKIPPED_CELL_LIMIT`) fail it.
- Round cap default 10 → 15 (`round_policy.DEFAULT_CAP`, `--cap`); gen-2 dataset specs state `round_policy.cap` explicitly.
- Pool failures of the budget class get one automatic retry from `control.coordinator.check_pool_once`: an execution
  deadline at twice the time limit, a preferred GPU's memory budget on CPUs (`warm_pool.state.retry` grew
  `timeout_seconds` / `without_gpu`, also on `warm_pool retry`). On 2026-09-18 a node whose Lustre client stalled
  turned seven 5-second prepare steps into 180 s deadlines, and a 4 GiB GPU budget failed three 50k-cell
  integrations; each failure ended its dataset.
- `reference` / `verified` / `immutable` belong to `warm_pool.state`; pinned program files come from `stages.program()`,
  the pinned adapter from `agent.adapter_path()`.
- Fold the v3 protocol wrappers into the stage programs: one program and one contract per stage, `stages/contract.py`
  holds what they share (no-argument listings, deg_lookup thresholds, lenient proposal parsing, checklists).
- Stages plan their own tool execution: `stages/evidence.py` and `stages/execution.py` (formerly agent_evidence /
  agent_tool_execution) are registered by the session as its `planner`; the model-turn service imports nothing from stages.
- Retire the first generation's batch admission on this branch: `eca-rsi batch`, the node agents, OSP compute-ahead,
  the stage runtime builder and the driver memory leases (batch, preparation_offer, prepare_osp, build_stage_runtime,
  stage_python, driver_python, runtime_logging, driver_budget, workflow_web). Datasets are admitted by the Temporal
  control plane; Periscope keeps its dataset and pool views.
- Absorbed from the batch: replay of already-saved pool/bridge requests, inode-keyed settled caches, poll tolerance and
  120 s host steps, saved-program resume, repeat-rejection stop, protocol v4 (inline evidence, single-call paged tools,
  lenient JSON, no finalize step), GPU columns in the status report.
- Protocol v4 tools without arguments tolerate an ignored `offset`, the type-context hint no longer asks for pages, and a
  rejected cross-sample submission names the missing DEG query or figure.
- The observatory defaults to `<root>/pool` and `<root>/bridge` and takes `--pool-root` / `--bridge-root` from the
  control-plane template; `ecarsi.control` imports nothing heavy, so the host-side observatory can read the
  Temporal endpoint without temporalio.
- Stages declare their read-only tools (`read_only` in the session spec; per-sample, cross-sample and zoom-in each
  register their own) and size their tool requests (`stages.evidence.budget`); the model-turn service keeps no list of
  stage tool or module names, only the read-only flag and the `{state}` handoff decide what may run in parallel.
- Accepted 2026-09-17 evening on a fresh run directory (Tabula Sapiens ear, testis, kidney; two pool nodes): organize →
  per-sample → cross-sample → zoom-in → round 2 with no failed workflow, a coordinator restart in mid-session that
  every dataset survived, a zoom-in lineage completed by an accepted submit_quality, and the observatory page and APIs
  serving the run; 125 model replies, 0 failed, every rejected submission a host rule the model then satisfied.
- `ecarsi.observatory tokens --bridge-root …` (`control-plane.sh tokens`): per dataset run, model turns and prompt /
  completion tokens summed over the saved replies, by session kind and model; `releases` lists released units.
- Per-sample evidence tables reach the model compacted (`stages.execution.compact_tables`: top 15 markers per cluster with
  two-decimal lfc and pct, top 8 ambient genes, PAGA as a sparse neighbour list; 185k → 24k characters for a 43-cluster
  sample): raw CSV pages overran the provider context at the third turn of a large sample, in every generation.
- A model turn's pool request id includes the turn's content digest: a turn folder re-created under the same name with
  different content no longer replays the earlier reply (a resumed session had replayed 34 archived replies).
- Gen-2 documents move to `docs-gen2/` (plus ARCHITECTURE.md); `container/control-plane.sh` is the launcher template and
  `container/agent-worker-runtime-20260917.json` the science runtime for the new import names.

## 0.3.0 — 2026-09-12

- Add an optional Slurm warm pool with a shared FIFO/resource-fit queue, manually started workers and CPU/memory/GPU/time inventory. No automatic allocation or job cancellation.
- Add OSP compute dispatch with isolated attempts and driver-owned validated publication; retain local execution and driver-side annotation.
- Add local/pool/auto routing, worker drain/loss fencing and live CPU/memory/GPU status. Require MSP 0.5.2 for the optional pool adapter.
- Match Slurm GPU device minors to CUDA-visible devices through UUIDs.

## 0.2.10 — 2026-09-12

- Add `pause` and `pause_after_stage` controls, drain running sample/lineage workers and preserve exit 3 through the driver.
- Require MSP 0.5.1 / ZMIP 0.3.9 / bridge 0.2.14 for validated partial annotation recovery and cooperative pause.
- Integrate recorded-lineage model evaluation with hashed fixtures, fresh candidate work directories, failure records and production output validation.

## 0.2.9 — 2026-09-12

- Keep bridge version/source as agent provenance, outside scientific runtime identity; retain provider-qualified names.
- Fix developer resume to verify reused OSP receipts with their original identity and preserve skipped runtime checks.
- Surface uncertain MSP coarse boundaries and written ZMIP island reviews; round one no longer receives an over-budget convergence flag.
- Require the bridge 0.2.13 / MSP 0.5.0 / ZMIP 0.3.8 combination and document the manual CPU/GPU pool scope.

## 0.2.1 — 2026-09-07

- Source provenance tolerates a missing `git` binary (slim containers): the commit is recorded as null instead of
  failing persample. Found on the first Apptainer-env run (calico-aging kidney).

## 0.2.0 — 2026-09-07

- Sample-map cell policies (`ecarsi.policies`): `exclude_cells` rules applied before any OSP subset is cut (every
  excluded cell on the ledger as `removed:persample-policy:<reason>`, listed in needs_review) and a declared
  `batch_key` (validated constant per experiment, back-filled for blank cells, passed to MSP). Without a map the
  sample-column agent may propose exclusions (host-validated) and a separate call only *recommends* a batch key.
- Run identity compares content only (package version + source hash); checkout path and git HEAD are recorded as
  `provenance`. Doc-only commits or a relocated worktree no longer invalidate a resume.
- `loop`: manual overrides via `<unit>/loop_control.json`, re-read at every round boundary (`cap`, `rounds`,
  `extra_rounds_after_convergence`, `stop_after_round` → pause with exit 3); the round loop is a `while`.
- A sample whose OSP QC removes every cell is finished-and-empty: accounted in `qc_removed.csv`, auto-excluded
  before the inclusion agent, listed under needs_review; the loop prerequisite accepts it.
- `organize` ignores ECA-RSI run roots mirrored inside the ECA-PP input tree; sample maps gain
  `derive_from_cell_id` and `missing_as` for explicit experiment partitions.
- Landing pages: one design system, overview page and navigator grouped by collection; step state derived from
  light markers only, so a `--mirror` copy without h5ad shows the same stage as the run root; Sankey stage titles
  vertical, labels decluttered, big nodes centred.
- `serve`: access log with the visitor's address (`X-Forwarded-For` behind ngrok) and user agent; resizable
  sidebar, sorting, no Slurm-specific column.

- `--mirror DIR` on `run` / `organize` / `persample` / `loop` (`ecarsi.mirror`): remembered in `<root>/mirror.json`;
  light files copied to DIR after every landing-page write, the whole root at release (with pruned files removed
  from DIR's copy of that unit only). Page footers carry a `run state updated <time>` stamp derived from state-file mtimes.
- Derive a study-design text per unit (`ecarsi.design`: obs columns constant within each sample)
  and pass it to MSP and ZMIP as `--design-context` in every round. Agent context only; not part of run identity.

## 0.1.0 — 2026-09-05

Initial PyPI release of the ECA-RSI workflow driver.

- Connect ECA-PP products to OSP per-sample processing and iterative MSP/ZMIP analysis, with explicit sample identities, upstream status checks, removal ledgers, and resume validation.
- Require the published bridge 0.2.3, OSP 0.1.2, and MSP/ZMIP 0.3.3 compatibility baselines; install kernels with `ecarsi[kernels]`.
- Embed final UMAP data in unit HTML pages for offline viewing, with adaptive point sizes, zoom, hover, and legend selection.
- Default report prose to English; other languages require explicit configuration.
- Preserve current stress and mitochondrial removal policies. A separate processing-stress policy remains under discussion.

Validation includes repository tests, installed-package checks, and offline browser interaction checks. Earlier real-data acceptance covers a two-round RSI run on Clayton and a separate full-size MSP/ZMIP run on 19Liu; the latter is not a full RSI release or a rerun of all model decisions on this release.
