# 0036 Doublet detection is Scrublet only

Decided 2026-12-05 by the owner ("双细胞检测只用 Scrublet 同意"), before our own doublet detection (eca-doublet) is
built.

**Context.** Since decision 0027 OSP could detect doublets two ways (`per_sample.config.doublet_method`):
- Scrublet: the default again since 0.4.24;
- cxds: brisc's co-expression score, the default in 0.4.23 only.

The PBMC68k release test of 0.4.23 showed what cxds does:
- It called 16.2 % of the cells doublets. Cross-sample round 1 removed 11,042 cells as doublets, against 1,219 with
  Scrublet (0.4.22) and 1,215 with Scrublet again (0.4.24).
- The calls fell by cell type: 97.8 % of the plasma cells removed, 62.5 % of NK cells, 31 % of dendritic cells and
  of megakaryocytes, 10.7 % of T cells, 1.1 % of B cells.
- 54,216 cells were kept, against 64,739 (0.4.22) and 65,695 (0.4.24).

**Decision.**
- **One method:** OSP detects doublets with Scrublet only (`cellgraph.scrublet`).
- **The option goes:**
  - `doublet_method` accepts only `scrublet`;
  - a spec with `cxds` is rejected;
  - `cellgraph.doublets` (cxds on brisc) is deleted.
- **Old outputs still read:** OSP outputs written with cxds (0.4.23-0.4.29) still give cross-sample their recorded
  threshold. MSP's doublet checks are unchanged.
- **eca-doublet:** our own package builds Scrublet only.

**eca-doublet 0.1.0 runs it** (2026-12-06; release v0.1.0, commit 7ad0fd3, built by its own session after eca-pca
0.1.0, as the owner ordered). `cellgraph.scrublet` calls `eca_doublet.scrublet(counts, n_prin_comps, seed,
num_threads)`: scanpy's steps and defaults as before (2 simulated doublets per cell, expected rate 0.05), the PCA by
eca-pca, each point's simulated doublets among its exact nearest neighbours counted by eca-neighbors' `knn_counts`
(brisc's approximate search before), the same result for 1, 2 and 4 threads. Against `cellgraph.scrublet` before, both
on eca-pca 0.1.0 (Xeon E5-2640 v4, 4 threads; per its session): cells, HVGs and normalised matrices identical; the
thresholds of four libraries b3k 0.256538 / 0.256538, ln10k 0.373862 / 0.361093, fat14k 0.507649 / 0.504915, liver20k
0.622807 / 0.622807; the calls identical on the first three, on liver20k 8 against 7 (3 cells differ), all from the
neighbours. 3.0-8.4x faster with 4 threads, 1.4-3.9x with one. Its record says `"pca": "eca-pca", "neighbours":
"eca-neighbors"`. brisc and polars are no longer imported by ECA-RSI and left the science lock (owner, the same
day: "好，去掉"). Every experiment with its numbers is in eca-doublet's docs/experiments.md.

**Amended 2026-12-06 (0.5.0, owner: "以后我们不用cxds").** Old outputs are no longer read the cxds way: every library gets Scrublet's threshold, so a cxds-era OSP output reused by restart-from has no doublet calls. `doublet_method` is no longer an OSP parameter; the dataset spec still accepts `scrublet`.
