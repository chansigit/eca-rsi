"""Concat per-sample osp outputs and integrate with Harmony.

Pipeline (conventions mirror osp where they apply): raw counts → normalize_total(1e4) → log1p → HVG per batch
(flavor="seurat", batch_key) → PCA of the scaled HVGs clipped at 10 (cellgraph.pca, eca-pca) → Harmony on the batch
key (eca-harmony) → neighbours on X_pca_harmony → Leiden at several resolutions → UMAP (eca-umap) → fragment/QC
evidence → the DEG stage's input (PAGA neighbours, global/local comparisons; the pool's DEG requests compute the
tables, msp.integrate.deg). No cells are removed; msp proposes candidates for later steps.

Inherited per-sample columns (QC metrics, _ann_*, _qc_action, doublet
calls) ride along in obs. Sample-local leiden labels are prefixed with the
sample value ("H12inner:3") so they stay meaningful after the merge; the
integrated clusterings get their own msp_leiden_r* keys.

Submodules: ``pipeline`` (merge and the staged ``integrate_adata``),
``fragments`` (minor-sibling QC, fractal marker dot plot), ``outliers``
(cell-level outliers, removal union), ``deg`` (PAGA, global/local DEG,
stress signature), ``qc`` (QC UMAPs and tables). The names below are
re-exported for ``from msp.integrate import ...`` (msp.api and the tests).
"""

import importlib

_SOURCES = {  # name: the submodule that defines it, imported on first use
    **dict.fromkeys(['STRESS_HIT_THRESHOLD', '_is_stress_gene', '_stress_hits'], 'deg'),
    **dict.fromkeys(['BIG_SIBLING_FRAC', 'BIG_SIBLING_N', 'MIN_N_FOR_TEST', '_minor_sibling_qc', '_mwu_greater', '_select_fractal_markers'], 'fragments'),
    **dict.fromkeys(['_build_removal_mask', '_cell_level_outliers', '_leiden_cluster_qc_violins'], 'outliers'),
    **dict.fromkeys(['integrate_adata', 'load_and_merge'], 'pipeline'),
    **dict.fromkeys(['_qc_outputs'], 'qc'),
}


def __getattr__(name):
    """The re-exported names resolve on first use (PEP 562), so importing one submodule (a DEG request imports
    msp.integrate.deg) does not load the others: their scanpy, matplotlib and figure code cost a DEG request 18 s
    (2026-12-06)."""
    if name not in _SOURCES:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(importlib.import_module("." + _SOURCES[name], __name__), name)
    globals()[name] = value
    return value


__all__ = sorted(_SOURCES)
