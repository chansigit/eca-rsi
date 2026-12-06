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
  - The search is exact (`slack=1`, its default) and ties go to the lower index.
  - The result is the same for any number of threads.
  - Its record says `"knn": "eca-neighbors"`.
- Every graph `cellgraph.graph` builds goes through it: OSP's clustering and its DecontX coarse clusters (on a GPU
  task too), MSP's integration and the graph of its DEG plan (`prepare_deg`, the cells left after removals), zoom-in's
  lineages. Below `cellgraph.MIN_CELLS` cells scanpy's search stays; the clustering graph of a GPU task stays RAPIDS'.
  (standissect-lite's fragments search their UMAP coordinates with scikit-learn, as before.)
- Scrublet keeps brisc's search until eca-doublet replaces the whole doublet detection; cxds is gone ([0036](0036-doublets-scrublet-only.md)).
- eca-neighbors also has `snn(indices)` (Seurat's shared-nearest-neighbour graph). It is not used: the graph stays
  UMAP's fuzzy graph on the k nearest neighbours.

**How it works.**
- **Index:** k-means cells (n / 600, trained on a sample of 64 rows per cell).
- **Pruning between cells:** the Voronoi half-space bound skips the cells that cannot hold a neighbour.
- **Pruning within a cell:** the rows are sorted by their distance to the centroid, and the triangle inequality leaves
  a prefix of the cell to compute.
- **Kernels:** distances in numba kernels, no BLAS.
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

**Consequences.**
- **Clusters can change.** Neighbours differ from 0.4.29 where brisc missed one (0.04-0.07 % of them), and the Leiden
  labels move a little more than with another seed at resolution 1.0, as much at 2.0. Lymph_Node's cross-sample PCA, 15 neighbours, eca-leiden, ARI:

  | resolution | brisc vs exact neighbours, same seed | seed 0 vs seed 1, same neighbours |
  |---|---|---|
  | 1.0 | 0.855-0.874 | 0.895-0.919 |
  | 2.0 | 0.842-0.882 | 0.845-0.849 |

  33-36 clusters at 1.0 and 49-51 at 2.0 either way (`runs/eca-neighbors-20261205/labels/`).
- **First-call cost.** A process that loads numba's cached code spends 1.3 s on the first call. On a node and image
  without the cache, the first call compiles for 37.8 s; the pool keeps the numba cache per node and image (eca-neighbors'
  docs/experiments.md, first call).
- **The images need its package:** a pure-Python wheel (numpy, scipy, numba).
