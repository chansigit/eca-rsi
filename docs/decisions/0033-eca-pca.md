# 0033 The PCA is our own eca-pca

Decided 2026-12-05 by the owner ("我希望我们自己接管PCA，写一套自己的eca-pca, cpu版本基于brisc做，gpu版本可以先转发到cpu
做，但是这都是应付式的。后面我们单独开session使劲优化pca做到世界第一快").

**Context.** Since decision 0027 the CPU's PCA was brisc's IRLBA on the scaled, clipped HVGs (`cellgraph.pca`), and a
GPU task ran rapids-singlecell's PCA on the dense scaled HVGs, which is cuml's. Since 0.4.28 (numpy 2.5) that fails:
cuml 25.12's dense PCA ends with `float()` of a one-element array, which numpy 2.5 refuses (cuml 26.02 has `.item()`).
Every GPU task with a PCA failed (OSP per-sample, cross-sample, zoom-in; measured on Lymph_Node, PERF_20261204.md).

**Decision.**
- The PCA is eca-pca (github.com/chansigit/eca-pca, checkout `$GROUP_HOME/chensj16/eca/src/eca-pca`):
  `pca(X, hvg, n_comps)` (X log-normalised; the HVGs scaled and clipped at 10, PCA), `pca_gpu` (the same on the GPU),
  `pcs(X, n_comps, scale)` (any matrix).
- The input is the log-normalised X the caller already holds (owner 2026-12-05: normalize and log1p are computed once
  and reused, only the scaling depends on the HVGs). 0.0.1 took counts and normalised the HVG columns again, as
  `cellgraph.pca` had since decision 0027 (brisc's counts-in flow), although every caller had just computed X: MSP
  integration, OSP clustering, OSP's DecontX coarse clustering. On Lymph_Node scanpy's normalised values and that
  recomputation differ in the last bit (5.6 M of 35.6 M HVG values, at most 9.5e-7); the 30 PCs correlate |r| = 1.000000
  with 0.0.1's, at most 0.0036 apart on a scale of 151.
- 0.0.x are stand-ins with that API: the CPU runs brisc's IRLBA (0.0.1 moved the code `cellgraph` had; Lymph_Node's
  30 PCs identical to before, every bit), `pca_gpu` forwards to the CPU. The engines of our own replace the bodies.
- `cellgraph.pca` calls `pca_gpu` in a task the pool gave a GPU (`CUDA_VISIBLE_DEVICES` not empty), `pca` otherwise;
  Scrublet's PCA is `pcs`. OSP's and MSP's GPU branches no longer call rapids-singlecell's PCA; a GPU task keeps RAPIDS
  for its neighbour graph. Below 100 cells the PCA stays scikit-learn's, as before.
- The science lock pins the wheel `eca_pca-0.0.2-py3-none-any.whl` of release v0.0.2 (commit 849d5a0; pure Python,
  brisc imported).
