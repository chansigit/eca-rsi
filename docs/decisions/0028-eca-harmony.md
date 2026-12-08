# 0028 Harmony is our own eca-harmony, on the CPU and on a GPU

Decided 2026-12-03 by the owner ("默认用这个我们的版本，自主可控").

**Context.** Until 0.4.26 three outside implementations ran Harmony: brisc's on the CPU from 100 cells (0027),
harmonypy below that and whenever a caller passed Harmony parameters, rapids-singlecell's on a GPU worker. The owner
wrote eca-harmony (github.com/chansigit/eca-harmony, MIT), the same Harmony2 model in a CPU implementation (Cython,
taken from brisc and made faster: cells reordered into batch-sorted blocks, centroids updated per block, two
clustering passes per iteration, half-precision storage of the two largest working arrays) and a CUDA one. On its
README's five atlases (39k-384k cells, 50 PCs) it takes 43-217 ms on the CPU where brisc takes 173-560 ms, and
6-22 ms on a GPU where rapids-singlecell takes 94-412 ms, with the same batch mixing and cell-type purity.

**Decision.** `cellgraph.harmony` (CPU) and `cellgraph.harmony_gpu` (a GPU task) call eca-harmony's `eharmonize` and
`eharmonize_gpu` with seed 0 and the task's CPUs as threads; MSP's integration (and so zoom-in's) calls one of them
whenever there are two batches or more, whatever the number of cells. `harmony_kwargs` of `integrate_adata` are
eca-harmony's own parameters now (theta, sigma, alpha, tau, num_clusters, max_iterations, ...); no stage passes any.
harmonypy and rapids-singlecell's Harmony are no longer called (harmonypy stays in the image, eca-harmony's tests
compare with it).

**Build.** `ops/build-eca-harmony.sh` (deleted in 0.5.0) built one wheel from a commit of the checkout `$CODE_HOME/src/eca-harmony`
(the version names it: 0.1.0+g2bf6b9c): the CUDA library with Sherlock's CUDA 12.4, the release of the image's
cuBLAS and cuSOLVER wheels, for sm_60 to sm_90; the CPU part for x86-64-v3 (AVX2), not the build machine's own CPU.
The wheel is a release of the repository and the science lock pins its sha256. Since 0.2.1 the image takes the
owner's own release wheel instead (below). cellgraph loads the image's CUDA libraries before the GPU library, which
names them without a path.

**Consequences.** Corrected embeddings differ from brisc's about as much as two seeds do, so clusters of a new run
or a restart from cross-sample may differ slightly. Released runs are not redone.

**Threads.** eca-harmony is fast only with threads: `cellgraph` passes `num_threads` = the CPUs the pool gave the
task (its compute budget), never 1 and never eca-harmony's default -1, which counts every core of the node
(owner 2026-12-04; `tests/cellgraph`).

**0.2.1** (owner 2026-12-04, release v0.2.1, commit e894d01; the owner's own wheel, built in manylinux_2_28 with
CUDA 12.8): 0.2.0's run-time AVX-512 / AVX2 kernels, e-means initial centroids and less memory, and NaN input refused
again (0.2.0 built with gcc 14 let it through). On 4 threads about twice as fast as 0.1.0; the result changes as a
seed does; it passes on a V100 and on an AMD CPU without AVX-512 (docs/history/PERF_20261204.md).

**0.2.2** (owner 2026-12-05, release v0.2.2, commit f0bea30): fixes from an independent code review (parameters
checked after rounding to float32, PCs too large for half precision corrected in float32, the caller's CUDA stream
respected, a NaN objective raised as an error, `import eca_harmony` keeps the CPU mask, and others); for valid input
the CPU result is bit for bit 0.2.1's.

**0.2.4** (owner 2026-12-05, release v0.2.4, commit 770cb27; 0.2.3's library is 0.2.2's byte for byte): a GPU error
names the CUDA, cuBLAS or cuSOLVER call that failed, with its code; above 2 million cells the default thread count
follows the process's CPU mask (cellgraph always passes the task's threads, so nothing changes for us); per-thread
sums no longer keep the last pass's values under OMP_DYNAMIC; NaN float32 labels count as missing. Checked by the
owner's eca-harmony session in our image 20261204-3: its CPU and GPU tests pass, and on the gate, kidney 50k and
kidney 440k inputs (2 seeds) the CPU output on 4 threads equals 0.2.3's (and so 0.2.2's) bit for bit, the GPU output
within 1e-5 to 3e-5, as two runs of one version differ. The science lock pins its cp312 wheel.

**0.2.5** (owner 2026-12-06, release v0.2.5, commit d3347d9; pinned the same day): device arrays on a GPU other than
the current one run on their own GPU after the caller's stream, and the current device stays as it was; NumPy input
taken to the GPU is pinned in pieces of at most 64 MiB instead of whole (1.9 GB at 10 million cells and 50 PCs);
contiguous int32 batch codes 0..B-1 are used without a copy. Per its session: interface and defaults unchanged; on
the gate, kidney 50k and 440k inputs (2 seeds, half and float32) the CPU output equals 0.2.4's bit for bit, the GPU
output within 1e-5, as two runs of one version differ.

**0.2.6** (2026-12-07, release v0.2.6, commit f5f255d, cp312 wheel sha256 19e63fe6...b0a8; per its session): interface
and defaults unchanged. The CPU output moves once: 1/sqrt, row norms and the e-means centroid norms and updates are
computed in double (against 0.2.5 on one CPU, relative: 7,652 cells 6e-3 to 1.2e-2, 50,000 cells 2e-7 to 2.3e-5,
440,000 cells 5e-7 to 2.8e-4; another seed moves it 2e-2 to 5e-2; the same iterations); across CPU types and its two
wheel builds it now differs by at most 6.7e-7. The GPU code is unchanged. When `num_threads` equals the CPUs of the
affinity mask (as cellgraph calls it) each thread is pinned to one CPU during the iterations and the mask restored
after. Checked here (`runs/eca-harmony-20261207`, 20,000 synthetic cells x 30 dims, 8 batches, sh02-08n56): 0.2.6
against 0.2.5 at 4 threads max abs 4.8e-6 (relative norm 1.25e-7); the same thread count twice gives the same bits,
but 2, 4 or 8 threads against 1 differ by up to 3.8e-6 (0.2.5: up to 5.7e-6), short of the owner's rule of the same
bits at any thread count (reported to its session 2026-12-07).

**0.2.7** (2026-12-08, release v0.2.7, commit b631546, cp312 wheel sha256 adf78c6f...0c82; per its session): the CPU
sums run in groups fixed independently of the thread count, merged in a fixed order, in its main loop and its k-means:
the same bits for any `num_threads` on one machine (its session: 1-16 threads, Intel and AMD; here
`runs/eca-harmony-20261207/threads_check.py`: 1, 2, 4 and 8 threads equal). The CPU output moves once against 0.2.6
(per its session 1e-7 to 2.3e-6 relative, the same iterations; here at 4 threads max abs 5.7e-6, relative norm
1.7e-7); 0-9 % more CPU time at 440,000 cells, 15-27 %
(0.01-0.02 s) at 50,000. Interface, defaults and the GPU code unchanged.

**Iterations** (owner 2026-12-05, with ECA-PP 0.6.6): eca-harmony's 10 iterations leave some sources unconverged
(baietal/SCP259's 83 SampleIDs converge at 11, SCP1884 at 14). ECA-PP runs 10 and, without convergence, 100; msp runs
up to `cellgraph.HARMONY_MAX_ITERATIONS` = 100 at once, which is that rule's result: eca-harmony stops at convergence
and runs the same way under either limit (Lymph_Node, 18 batches: 5 iterations under both limits, embeddings bit for
bit equal). `uns["msp"]["harmony"]` records the iterations and whether it converged; ECA-PP's new corrections
`not_converged` (100 iterations did not converge in its trial; listed in needs_review `upstream_review`) and
`ineffective` (no mixing gain) leave the batch uncorrected, as `unnecessary` does.

**Amended 2026-12-06 (0.5.0).** `harmony_kwargs` of `integrate_adata` is gone (no stage passed any), harmonypy left the image, and cellgraph no longer checks Harmony's input for NaN: eca-harmony refuses it itself.
