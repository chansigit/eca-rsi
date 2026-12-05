# 0033 The PCA is our own eca-pca

Decided 2026-12-05 by the owner ("我希望我们自己接管PCA，写一套自己的eca-pca, cpu版本基于brisc做，gpu版本可以先转发到cpu
做，但是这都是应付式的。后面我们单独开session使劲优化pca做到世界第一快").

**Context.** Since decision 0027 the CPU's PCA was brisc's IRLBA on the scaled, clipped HVGs (`cellgraph.pca`), and a
GPU task ran rapids-singlecell's PCA on the dense scaled HVGs, which is cuml's. Since 0.4.28 (numpy 2.5) that fails:
cuml 25.12's dense PCA ends with `float()` of a one-element array, which numpy 2.5 refuses (cuml 26.02 has `.item()`).
Every GPU task with a PCA failed (OSP per-sample, cross-sample, zoom-in; measured on Lymph_Node, PERF_20261204.md).

**Decision.**
- The PCA is eca-pca (github.com/chansigit/eca-pca, checkout `$GROUP_HOME/chensj16/eca/src/eca-pca`): `pca(counts, hvg, n_comps)` (counts per 10,000, log1p,
  the HVGs scaled and clipped at 10, PCA), `pca_gpu` (the same on the GPU), `pcs(X, n_comps, scale)` (any matrix).
- 0.0.1 is a stand-in with that API: the CPU runs brisc's IRLBA (the code `cellgraph` had, moved; Lymph_Node's 30 PCs
  identical to before, every bit), `pca_gpu` forwards to the CPU. The engines of our own replace its bodies later.
- `cellgraph.pca` calls `pca_gpu` in a task the pool gave a GPU (`CUDA_VISIBLE_DEVICES` not empty), `pca` otherwise;
  Scrublet's PCA is `pcs`. OSP's and MSP's GPU branches no longer call rapids-singlecell's PCA; a GPU task keeps RAPIDS
  for its neighbour graph. Below 100 cells the PCA stays scikit-learn's, as before.
- The science lock pins the wheel `eca_pca-0.0.1-py3-none-any.whl` of release v0.0.1 (commit 460667d; pure Python,
  brisc imported).
