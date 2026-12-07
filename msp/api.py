"""eca-rsi's contract with msp: every msp name eca-rsi and zmip use, under a public name.

Both import msp only from here (tests/test_layers.py enforces that). Renaming, removing or changing
the behaviour of a name below breaks eca-rsi; everything else in msp is free to change. Names resolve
on first use, so importing this module loads nothing beyond the msp package itself,
in particular not msp.inspect / msp.annotate and their optional agent dependencies.
"""
import importlib

# public name: (module, attribute)
_NAMES = {
    "integrate_adata": ("msp.integrate", "integrate_adata"),
    "DOUBLET_THRESHOLD": ("msp.integrate.doublets", "THRESHOLD_COL"),
    "contamination_check": ("msp.integrate.doublets", "contamination_check"),
    "library_threshold": ("msp.integrate.doublets", "library_threshold"),
    "min_background": ("msp.integrate.doublets", "min_background"),
    "overcluster": ("msp.integrate.doublets", "overcluster"),
    "doublet_above": ("msp.integrate.doublets", "doublet_above"),  # the checks of an agent's removal (0025)
    "own_gene_counts": ("msp.integrate.doublets", "own_gene_counts"),
    "OWN_GENE_IN": ("msp.integrate.doublets", "OWN_GENE_IN"),  # a sample's own genes (#73)
    "OWN_GENE_OUT": ("msp.integrate.doublets", "OWN_GENE_OUT"),
    "is_stress": ("genesets", "is_stress"),  # the stress panel zoom-in tests a lineage on (#68)
    "load_and_merge": ("msp.integrate", "load_and_merge"),
    "compute_deg": ("msp.integrate.deg", "compute_deg"),
    "load_deg_input": ("msp.integrate.deg", "load_deg_input"),
    "wilcoxon": ("cellgraph", "wilcoxon"),  # eca-deg, for zoom-in's own tests (decision 0031)
    "prepare_deg": ("msp.integrate.deg", "prepare_deg"),
    "save_deg_input": ("msp.integrate.deg", "save_deg_input"),
    "write_deg_results": ("msp.integrate.deg", "write_deg_results"),
    "qc_outputs": ("msp.integrate.qc", "_qc_outputs"),
    "DEG_SQL_DOC": ("msp.deg_tables", "DEG_SQL_DOC"),
    "DEG_TOOL_DOC": ("msp.deg_tables", "DEG_TOOL_DOC"),
    "DegTables": ("msp.deg_tables", "DegTables"),
    "check_deg": ("msp.evidence", "check_deg"),
    "gene_table": ("msp.evidence", "gene_table"),
    "gene_summary": ("msp.evidence", "gene_summary"),
    "gene_table_summary": ("msp.evidence", "gene_table_summary"),
    "load_paga_neighbors": ("msp.evidence", "load_paga_neighbors"),
    "load_removal_mask": ("msp.evidence", "load_removal_mask"),
    "plot_annotation": ("msp.evidence", "plot_annotation"),
    "qc_table": ("msp.evidence", "qc_table"),
    "palette": ("msp.evidence", "palette"),
    "INSPECTION_OPS": ("msp.inspect", "_OPS"),
    "INSPECTION_SCHEMA_DOC": ("msp.inspect", "_PROPOSAL_SCHEMA_DOC"),
    "apply_inspection": ("msp.inspect", "_apply_proposal"),
    "fill_inspection_defaults": ("msp.inspect", "_with_defaults"),  # unlisted clusters are kept (decision 0034)
    "guard_batch_actions": ("msp.inspect", "_guard_batch_actions"),
    "subcluster_once": ("msp.inspect", "_subcluster_once"),
    "validate_inspection": ("msp.inspect", "_validate_proposal"),
    "CLUSTER_SCHEMA_DOC": ("msp.annotate", "_CLUSTER_SCHEMA_DOC"),
    "CONFIDENCES": ("msp.annotate", "CONFIDENCES"),
    "REMOVE_REASONS": ("msp.annotate", "REMOVE_REASONS"),
    "apply_annotation": ("msp.annotate", "_apply"),
    "check_coarse_boundaries": ("msp.annotate", "_check_coarse_boundaries"),
    "components": ("msp.annotate", "_components"),
    "guard_batch_annotation": ("msp.annotate", "_guard_batch_annotation"),
    "plot_annotated": ("msp.annotate", "_plot"),
    "validate_annotation": ("msp.annotate", "_validate_final"),
    "validate_cluster": ("msp.annotate", "_validate_cluster"),
    "save_single_umap": ("msp.plots", "save_single_umap"),
    "slug": ("msp.plots", "slug"),
    "UMAP_DPI": ("msp.plots", "UMAP_DPI"),
    "umap_axes": ("msp.plots", "umap_axes"),
    "compose_title": ("msp.report", "compose_title"),
    "generate_report": ("msp.report", "generate_report"),
    "CSS": ("msp.report", "CSS"),
    "TOC_PIN_SCRIPT": ("msp.report", "TOC_PIN_SCRIPT"),
    "csv_table": ("msp.report", "_csv_table"),
    "img": ("msp.report", "_img"),
}
__all__ = sorted(_NAMES)


def __getattr__(name):
    if name not in _NAMES:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module, attribute = _NAMES[name]
    return getattr(importlib.import_module(module), attribute)
