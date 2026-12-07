# Small inputs without the scanpy fallback (2026-12-06)

Owner 2026-12-06: drop the branches that sent inputs under `cellgraph.MIN_CELLS` (100) cells to scikit-learn's PCA and
scanpy's neighbours, after testing the new engines on small inputs. The floor was set for brisc's Leiden (decision
0027), which is no longer used. Result: the floor went (0.5.0); results change only for samples and lineages under
100 cells, and in this test they did not change at all.

**Setup.** Synthetic samples of 3 cell types, 3,000 genes, 4 threads on one CPU node; three runs of each size: the
cleaned code, the old code with the floor forced to 0, the old code with its fallback. Scripts and outputs:
`$GROUP_SCRATCH/chensj16/eca/runs/review-0500/kernels/` (`small_inputs*.py|out|json`, `affinity.*`). Times in seconds.

## Engines alone (floor forced to 0)

| cells | call | result | time |
|---|---|---|---|
| 3 / 10 / 30 | `pca(n_comps=50)` | refused (n_comps above cells - 1) | <= 0.008 |
| 60 / 99 | `pca(n_comps=50)` | ok | 0.024 / 0.025 |
| 2 / 3 / 10 / 30 | `pca(min(50, n - 1))` (what the callers pass) | ok | 0.011-0.028 |
| 1 | `pca(min(50, n - 1))` | refused (n_comps 0) | 0.000 |
| 3 / 10 / 30 / 60 / 99 | `graph(15, r 0.3/1/2, umap)` | ok; k 3/10/15/15/15, r2 clusters 3/8/9/17/12 | 0.04-0.32 |
| 2 | `graph(15, umap)` | ok, k 2 | 0.136 |
| 1 | `graph(15, umap)` | refused ("k is 0") | 0.000 |
| 3-99 | Harmony, 1 or 2 batches | ok, converged in 1-2 rounds | 0.001-0.519 |
| 3-99 | eca-deg by type | ok | 0.006-0.524 |
| 3-99 | eca-deg with one group | refused ("the reference has no cells"; the callers guard it) | 0.001 |

## The kernels end to end

osp `run_one_sample_pipeline` (QC, DecontX, clustering):

| cells | cleaned | floor 0 / old fallback | result (same in all three) |
|---|---|---|---|
| 3 | 20.7 | 30.3 / 21.2 | 3 cells kept, 1 cluster |
| 10 | 11.8 | 11.6 / 8.35 | 3 clusters |
| 30 | 6.79 | 7.10 / 9.97 | 3 clusters |
| 60 | 7.61 | 7.70 / 7.86 | 3 clusters |
| 99 | 7.23 | 6.68 / 12.4 | 3 clusters |

msp `integrate_adata` (2 batches) with `prepare_deg` and `compute_deg`:

| cells | cleaned | floor 0 / old fallback | clusters [r1, r2] | DEG items |
|---|---|---|---|---|
| 3 | 18.2 | 19.3 / 18.3 | [1, 3] | 0 |
| 10 | 3.64 | 5.67 / 3.29 | [3, 6] | 0 |
| 30 | 4.54 | 2.47 / 3.99 | [3, 11] | 1 |
| 60 | 6.38 | 7.02 / 5.40 | [3, 16] | 1 |
| 99 | 3.69 | 2.97 / 6.54 | [3, 11] | 2 |

`prepare_deg` on 1 / 2 / 3 eligible cells: the cleaned code is ok on all three (graph False / False / True; it keeps
its guard of more than 2 cells, as PAGA); the old code with the floor at 0 failed on one cell (k 0).

## CPU mask and NaN guards

With the mask pinned to two CPUs, importing numpy, scipy, scanpy, anndata and every engine (eca-pca 0.1.3,
eca-neighbors 0.0.2, eca-umap 0.1.3, eca-leiden 0.2.1, eca-harmony 0.2.5 with its GPU module, eca-deg 0.1.3,
eca-doublet 0.1.0) and calling each left the mask unchanged (brisc's import and eca-harmony's before 0.2.2 widened
it; neither is used). eca-harmony refuses NaN and infinite input itself, float32 and float64, CPU and GPU. So
cellgraph's `_keep_affinity` and `_finite` went too.
