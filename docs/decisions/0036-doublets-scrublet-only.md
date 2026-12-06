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
