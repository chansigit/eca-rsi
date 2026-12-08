# 0035 The graph's neighbour search is our own eca-neighbors

Decided 2026-12-05 by the owner ("近邻搜索要自己做。要比brisc快，knn snn都实现最好 … 默认knn"; on the measurements:
"建图可以替换"; Scrublet: "选择(b)", keep brisc until our own doublet detection, eca-doublet, is faster).

**Context.** Since decision 0027 `cellgraph.graph` took each cell's neighbours from brisc's search, an IVF index in the
manner of faiss' IndexIVFFlat (k-means cells, 64 of them probed, 2 k-means iterations). It is approximate. Against
exact neighbours it found 99.927-99.959 % of them on cell embeddings, 99.56-99.66 % on Scrublet's manifold at k 14 and
29, and 98.66 % at k 211, next to Scrublet's own k (212 at 20,000 cells).

**Decision.**
- `cellgraph.graph` finds the neighbours with eca-neighbors (`$GROUP_HOME/chensj16/eca/src/eca-neighbors`):
  `knn(rep, n_neighbors - 1, num_threads=threads())`.
  - The search is exact (nearest by the squared distance summed in double over the float32 values) and ties go to
    the lower index.
  - The result is the same for any number of threads.
  - Its record says `"knn": "eca-neighbors"`.
- Every graph `cellgraph.graph` builds goes through it: OSP's clustering and its DecontX coarse clusters (on a GPU
  task too), MSP's integration and the graph of its DEG plan (`prepare_deg`, the cells left after removals), zoom-in's
  lineages. Below `cellgraph.MIN_CELLS` cells scanpy's search stays; the clustering graph of a GPU task stayed RAPIDS'
  and standissect-lite's fragments searched their UMAP coordinates with scikit-learn, until 2026-12-08 (below).
- 2026-12-08 (owner: "3也做统一"): a GPU task's graphs are `cellgraph.graph`'s too (OSP's clustering, MSP's
  integration and its DEG plan), and standissect-lite's fragment search is `eca_neighbors.knn` on the UMAP coordinates
  (k nearest others, symmetrised, weights 1, as scikit-learn's `kneighbors_graph` gave). On the 0.5.1 gate's release
  (shi-2024-disc-cep, 8,027 cells, k 30) the two graphs are the same, every entry, on all cells and on samples of 50
  and 2,000; 1 and 4 threads give the same graph; 0.09 s against scikit-learn's 0.23 s
  (`runs/standissect-knn-20261208/knn_check.out`). No neighbour search of RSI goes through RAPIDS any more.
- Scrublet kept brisc's search until eca-doublet replaced the whole doublet detection (2026-12-06): its neighbour
  counts come from eca-neighbors' `knn_counts` since; cxds is gone ([0036](0036-doublets-scrublet-only.md)).
- eca-neighbors also has `snn(indices)` (Seurat's shared-nearest-neighbour graph). It is not used: the graph stays
  UMAP's fuzzy graph on the k nearest neighbours.

**How it works** (since eca-neighbors 0.0.2, 2026-12-06: the search of eca-doublet, owner "要把它的做法搬到
eca-neighbors"; 0.0.1 was a numba search with Voronoi bounds).
- **Index:** k-means cells of about 512 rows (4 iterations on a sample of 32 rows per cell).
- **Pruning between cells:** a lower bound of each row's distance to every cell centre; the cells are visited nearest
  first and skipped when every row of theirs is beyond the current k-th distance.
- **Pruning within a cell:** the rows are sorted by their distance to the centre, and the triangle inequality leaves
  a prefix of the cell to compute.
- **Kernels:** C, float32 distances in AVX2 tiles with an error bound per pair; the candidates the bound cannot
  separate are ranked in double. No BLAS, no numba. The same indices as 0.0.1 on every input measured, the same
  distances bit for bit (Lymph_Node, k 14 and 29).
- **Record:** every experiment with its numbers is in the repository's docs/experiments.md.

**Measured** (4 threads, CPU seconds, three repetitions; per input the methods one after another, 2026-12-05;
`runs/eca-neighbors-20261205/bench4.txt`):

| input | k | brisc | eca-neighbors |
|---|---|---|---|
| Lymph_Node PCA, 122,695 cells | 14 | 10.3-11.2 | 6.6-6.7 |
| Lymph_Node PCA, 122,695 cells | 29 | 10.5-11.0 | 8.0-8.3 |
| Harmony embedding of five TS-clean organs, 411,827 cells | 14 | 52.3-53.4 | 38.6-39.6 |
| Harmony embedding of five TS-clean organs, 411,827 cells | 29 | 53.6-54.0 | 44.2-46.4 |
| Scrublet's manifold, 60,000 points (not switched) | 211 (Scrublet: 212) | 11.1-11.5 | 15.8-16.1 |

0.0.2 on a quiet dev node (AMD EPYC 8224P, 4 threads, CPU seconds, 0.0.1 in the same job, 2026-12-06;
`runs/eca-neighbors-20261206/stats7.txt`):

| input | k | 0.0.1 | 0.0.2 |
|---|---|---|---|
| Lymph_Node PCA | 14 | 3.75-3.79 | 3.11 |
| Lymph_Node PCA | 29 | 4.94-4.98 | 3.76 |
| five TS-clean organs | 14 | 23.2 | 17.7 |
| five TS-clean organs | 29 | 28.0 | 20.4 |
| Scrublet's manifold | 212 | 9.47-9.48 | 5.97 (`knn_counts`: 4.54) |

**Consequences.**
- **Clusters can change.** Neighbours differ from 0.4.29 where brisc missed one (0.04-0.07 % of them), and the Leiden
  labels move a little more than with another seed at resolution 1.0, as much at 2.0. Lymph_Node's cross-sample PCA, 15 neighbours, eca-leiden, ARI:

  | resolution | brisc vs exact neighbours, same seed | seed 0 vs seed 1, same neighbours |
  |---|---|---|
  | 1.0 | 0.855-0.874 | 0.895-0.919 |
  | 2.0 | 0.842-0.882 | 0.845-0.849 |

  33-36 clusters at 1.0 and 49-51 at 2.0 either way (`runs/eca-neighbors-20261205/labels/`).
- **First-call cost.** None since 0.0.2 (compiled C: 0.03 s for 3,000 cells). 0.0.1 spent 1.3 s loading numba's
  cached code, 37.8 s compiling it without the cache.
- **The images need its package:** a cp312 wheel for x86-64-v3 (AVX2 and FMA; numpy, scipy).
- **knn_counts** (0.0.2) counts each row's marked neighbours without building the indices; eca-doublet's Scrublet is to
  count the simulated doublets with it.

**Amended 2026-12-06 (0.5.0).** No size floor: below 100 cells the search is eca-neighbors' too (`cellgraph.MIN_CELLS` is gone, see 0027).

**0.0.3** (2026-12-07, release v0.0.3, commit 31ff444, cp312 wheel sha256 bc5a574a...2112, also on PyPI; per its
session, built by umap-dev): the exact search is the default and gives 0.0.2's bits. New and not used by ECA-RSI:
`approx=True, recall=0.95` (approximate neighbours, sorted by exact distance, independent of the thread count) and
`compact=True` (int32 / float32 results). An AVX-512 VNNI build (Zen 4, Sapphire Rapids, Ice Lake, Cascade Lake) is
chosen at import, the same results per its session (`ECA_NEIGHBORS_ARCH=v3|v4` forces one). Importing it under
`OMP_PROC_BIND` no longer shrinks the calling process's CPU set to one CPU. Checked here (Xeon Gold 5118, so the AVX2
build; `runs/eca-neighbors-20261207/bits_check.py`, 30,000 cells x 30 dims): `knn` k 14 and `knn_counts` k 211 as
cellgraph and eca-doublet call them, at 1 and 4 threads, equal to 0.0.2's bit for bit.

**0.0.4** (2026-12-08, release v0.0.4, commit 3067d5c, cp312 wheel manylinux_2_28 sha256 f598d839...4248, also on
PyPI; owner: "eca-neighbors 还是接入吧"): new and not used by ECA-RSI, `knn(approx=True, device="cuda")` runs the
approximate search on NVIDIA GPUs with the CPU's result bit for bit. The CPU paths are 0.0.3's. Checked here (Xeon Gold
5118, `runs/eca-neighbors-20261208/bits_check.py`, as for 0.0.3): `knn` k 14 and `knn_counts` k 211 at 1 and 4
threads, equal to 0.0.3's bit for bit.
