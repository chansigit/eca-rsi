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
  Scrublet's PCA is `pcs`. OSP's and MSP's GPU branches no longer call rapids-singlecell's PCA; a GPU task kept RAPIDS
  for its neighbour graph until 2026-12-08 ([0035](0035-eca-neighbors.md)). Below 100 cells the PCA stays scikit-learn's, as before.
- The science lock pinned the wheel `eca_pca-0.0.2-py3-none-any.whl` of release v0.0.2 (commit 849d5a0; pure Python,
  brisc imported); since 2026-12-06 it pins 0.1.0 (below).

**0.1.0** (2026-12-06, release v0.1.0, main a24a072, wheel `eca_pca-0.1.0-cp311-abi3-manylinux_2_34_x86_64.whl`; per
its session): its own block Lanczos in C++ replaces brisc's IRLBA; the scaled matrix stays sparse; its own thread pool
instead of libgomp (a busy CPU of the grant no longer slows it tens of times, PERF_20261204.md); imports numpy (and
scipy for dense input) only. The same API and contract (float32, the CPU mask restored, scaling inside
`pcs(scale=True)`, the same bits for any number of threads on one machine, signs as scanpy's svd_flip). On a shared
Xeon 5118: Lymph_Node's HVGs, 50 PCs, 1 / 4 threads 3.62 / 1.10 s (0.0.2 19.34 / 9.32 s); PBMC68k 50 PCs 4 threads
0.66 s (9.13 s); 980,000 cells 30 PCs 6.23 s and +4.25 GB (48.2 s, +9.55 GB); per-sample calls 0.34x of 0.0.2's time,
weighted by calls; 15-40 ms more in a new process (1.5-5 s). Closer to the exact PCs (Procrustes error against
float64: Lymph_Node 2.4e-7, 0.0.2 2.3e-6; PBMC68k 4.2e-6, 0.0.2 1.6e-4). The PCs differ from 0.0.2's in the last
bits, so clusters and Scrublet's scores move as with another seed; across CPU models the bits may differ (owner's
rule, reproducibility on one machine only). It raises if another thread of the process changes OpenBLAS's thread
count during a call (nothing in ECA-RSI does); `pca_gpu` still runs on the CPU until 0.1.2 (announced as 0.2.0). ECA-RSI's suite with it:
1071 passed (no test held 0.0.2's bits).

**0.1.1** (2026-12-06, release v0.1.1, main aaada94; per its session): `pca`, `pca_gpu` and `pcs(scale=True)`, the
calls ECA-RSI makes, give 0.1.0's bits on one machine (25 cases, Lymph_Node subsamples of 200 to 122,695 cells, 30 and
50 PCs, 1 and 4 threads). Fixed: `pcs(scale=False)` (not used here) zeroed PCs 9-30 of wide-spectrum input; input too
large to compute raises instead of returning 0 or NaN; a fork during a call no longer hangs the child's first call.
Accepted on six CPU types (Sapphire Rapids 6426Y, Zen 2 7502, Zen 3 7543, Zen 4 8224P, Broadwell E5-2640 v4, Skylake
5118): the same bits for 1-16 threads, its 58-case accuracy gate, Lymph_Node 50 PCs 4 threads 0.53-1.17 s (0.14-0.17x
of 0.0.2's time), per-sample calls 0.29-0.33x, at most 1.36x the wall time with one CPU of the grant busy.

**0.1.2** (2026-12-06, release v0.1.2, commit 4a92609; per its session, the GPU release announced as 0.2.0, numbered
0.1.2 by its maintainer's rule): the same interface. `pca_gpu` now runs on the GPU when the HVG part has at least 3
million nonzeros, more than 256 cells and HVGs, 2(n_comps+16) <= HVGs <= 4096 and a free GPU; otherwise, and when the
driver or CUDA libraries are missing, the GPU is held by another process, its memory is short (the request plus 256
MiB above the free memory or above 80 % of the card, e.g. a cupy/RMM pool of the same process) or in a forked child,
it falls back to the CPU without an error. GPU bits differ from the CPU's and between card types, not between runs
or thread counts on one card; which path a GPU task takes can depend on the card's state, so one input can get either
(the owner's rule: reproducibility across thread counts on one machine only; `ECA_PCA_PROFILE=1` prints the route).
It needs nvidia-cublas-cu12 and nvidia-cusolver-cu12, in the compute image since 20261204-3. On the CPU, `pca` and
`pcs(scale=True)` give 0.1.1's bits below 250,000 cells; from 250,000 cells the gene-space Lanczos starts from a
1/16 row subsample (largest subspace angle sin <= 8.2e-6, Procrustes <= 1.0e-6, no sign flips), still the same for
any thread count. CPU 5-11 % faster (Sapphire Rapids about 22 %, at 250,000 cells and more 20-28 %); Lymph_Node 50
PCs on an L40S 0.535 -> 0.192 s.

**0.1.3** (2026-12-06, release v0.1.3, commit d31536a, wheel sha256 dcbdc3a4...9c74 = the asset digest; per its
session): the same interface and routing (`NNZ_GPU` 3 million). On the CPU `pca`, `pcs` and a `pca_gpu` that stays on
the CPU give 0.1.2's bits (33 edge cases, 1-8 threads, Skylake 5118 and Zen 2 7502); blocks above 32 MiB ask for
transparent huge pages (Lymph_Node 50 PCs 4 threads 4-7 % faster, same bits). On the GPU the gene statistics and
scaling run on the card and a Chebyshev-filtered subspace iteration replaces ssyevdx: other bits than 0.1.2's, still
the same for any thread count on one card; end to end about twice as fast (Lymph_Node HVGs 30 PCs: L40S 181 -> 92 ms,
V100S 298 -> 158 ms, RTX 2080 Ti 361 -> 185 ms; 980,000 cells L40S 1.25 -> 0.70 s). When the process's own cupy/RMM
pool leaves less than 256 MiB of the card free, the first call falls back to the CPU without creating a cuBLAS
handle and returns to the GPU once memory is freed (0.1.2 could leave cuBLAS broken for the rest of the process: CPU
from then on, or a RuntimeError on the first call); cuSOLVER's workspace query gets real arrays. eca-doublet 0.1.0 with it (per its session): HVGs, PCs, manifold, Scrublet's
thresholds and calls equal to 0.1.0's on b3k, ln10k, fat14k and liver20k, 1 and 4 threads, Xeon Gold 5118; eca-doublet
keeps 0.1.0.

**0.1.4** (2026-12-07, release v0.1.4, commit bd8f6fe, wheel sha256 ec37d229...55b6 = the asset digest; per its
session; owner: "dev上先接入"): the same interface and routing. `pca`, `pcs` and a `pca_gpu` that stays on the CPU give
0.1.3's bits (Xeon Gold 5118 and EPYC 7502, 1-8 threads). On the GPU other bits than 0.1.3's, still the same for any
thread count on one card (45 precision cases on L40S, V100, RTX 2080 Ti and RTX 3090), 1.2-3.7 times as fast end to end
(4 threads: Lymph_Node HVGs 30 PCs L40S 94 -> 55 ms, RTX 2080 Ti 183 -> 103 ms; pbmc68k 10 PCs L40S 60 -> 22 ms;
980,000 cells 30 PCs L40S 708 -> 498 ms), at 13-40 % more device memory per call; with too little free it still
falls back to the CPU. Not on PyPI yet: the lock pins the release asset.

**0.1.5** (2026-12-07, release v0.1.5, commit 2eeae38, wheel sha256 f8c6f460...e5a3; per its session): interface and
routing unchanged; on the CPU 0.1.4's bits (33 edge cases, 1-8 threads, Xeon Gold 5118 and EPYC 7502; checked here
too: `cellgraph.pca`, 20,000 x 3,000 sparse, 2,000 HVGs, 30 PCs, 1 and 4 threads, equal to 0.1.4's,
`runs/eca-pca-20261207/bits_check.py`). On the GPU the small eigenproblems (Rayleigh-Ritz inside the Chebyshev
iteration and the final one in fp64) are solved on the host by numpy's OpenBLAS on one thread, and the filter's degree
adapts: 1.0-1.4 times as fast as 0.1.4 (L40S: Lymph_Node 30 PCs 57 -> 50 ms, pbmc68k 50 PCs 48 -> 34 ms), the same
device memory, other bits than 0.1.4's, the same for any thread count on one card (45 precision cases on L40S, V100,
H100, RTX 2080 Ti and TITAN Xp). The GPU bits now depend on numpy's OpenBLAS too (version and the kernel it picks
for the CPU), as the CPU path's always did; the lock pins numpy. A GPU call raises RuntimeError when another thread
changes OpenBLAS's thread count during it, as a CPU call does; no ECA-RSI code does.
