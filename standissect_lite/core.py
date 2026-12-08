"""standissect_lite.core — minor-sibling detection inside existing clusters.

Why this exists (出发点)
------------------------
Single-cell annotation and QC lean on clustering, yet clustering followed by
subset-and-recluster often fails to cleanly separate tiny subpopulations and
low-quality subgroups from their parent cluster — so in practice analysts
fall back on the UMAP and lasso suspicious islands by hand. UMAP is rightly
criticised against over-interpretation; still, local separations in the
embedding can provide useful candidate structure, because UMAP is built to
preserve aspects of the high-dimensional neighbourhood graph. Analysts
already treat UMAP islands as hypotheses — this module turns that visual
heuristic into a systematic candidate-detection procedure, and explicitly
leaves validation to downstream evidence: whether a fragment is biologically
meaningful (or a doublet pocket / low-quality tail) is not decided here. The
full `standissect` package adds that interpretation layer (DEG, QC drift,
LLM diagnosis, reports); this module is the detection step alone, extracted
so other projects can reuse it without the heavy stack: no scanpy, no DEG,
no diagnosis, no server.

What it does
------------
Cross two partitions of the same cells:

1. the **precomputed RNA-side Leiden clustering** — read as-is from
   ``adata.obs[cluster_col]``, never recomputed here;
2. a **UMAP-side clustering** computed by this module — kNN graph on the 2-D
   UMAP coordinates + Leiden on that graph.

Their overlap table (the "cartesian product" of the two labelings) splits each
RNA cluster into fragments, ranked by size: rank 0 is the cluster's clean
**main core**, every other fragment is a **minor sibling** of that core —
"sibling" because it carries the same RNA label as the main core (same parent
cluster), not some other small cluster elsewhere.

Every tuning knob steers the UMAP-side clustering and is prefixed ``umap_``;
the RNA side contributes nothing but its labels (and, through the default
``umap_target_k``, its cluster count — the granularity matching that keeps
the two partitions comparable). Knob-by-knob detail lives in one place: the
:func:`dissect_partition` docstring.

Usage
-----
    import anndata as ad
    from standissect_lite import dissect_partition

    adata = ad.read_h5ad("data.h5ad")      # needs obs['leiden'] + obsm['X_umap']
    res = dissect_partition(adata, cluster_col="leiden", umap_key="X_umap")
    # or hand a precomputed UMAP matrix directly (obsm not consulted):
    res = dissect_partition(adata, cluster_col="leiden", umap_Nx2_mat=xy)

    res.fragments[res.fragments.is_minor_sibling]  # minor siblings, one row each
    res.overlap                            # RNA-cluster × UMAP-cluster cell counts
    # opt-in write-back (this module never touches adata itself):
    adata.obs["original_cluster_split"] = res.labels["subcluster"]
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd


# VENDORED from standissect/cluster.py (canonical source). Since 2026-12-05 the
# Leiden here is eca-leiden (standissect's is leidenalg): the same objective and
# search, other labels, so the two packages no longer name the same fragments.
# Parameters here
# carry no ``umap_`` prefix: the function name already scopes everything to the
# UMAP side (``dissect_partition``'s ``umap_*`` knobs forward 1:1 onto these).
def umap_leiden_partition(
    umap_xy: np.ndarray,
    *,
    target_k: int | None = None,
    resolution: float = 0.5,
    n_neighbors: int = 30,
    tol: int = 2,
    max_iter: int = 12,
    random_state: int = 0,
    num_threads: int | None = None,
    deterministic: bool = False,
) -> tuple[pd.Series, dict]:
    """kNN+Leiden on UMAP-2D for all cells. Returns (labels Series, info dict).

    If ``target_k`` is given, binary-search ``resolution`` so the result has
    ``target_k ± tol`` clusters (up to ``max_iter`` iterations). Otherwise use
    ``resolution`` directly.

    Leiden is eca-leiden on the unweighted kNN graph: modularity with a
    resolution, the objective leidenalg's RBConfigurationVertexPartition
    optimised here before (one thread, 26 s of the search on 67,588 cells).
    ``num_threads``: threads for the neighbour search and Leiden (None: the
    CPUs this process may use). ``deterministic``: eca-leiden's mode whose
    labels depend on the seed only; the default, faster one may give other
    labels from run to run on several threads.
    """
    import os

    import eca_leiden
    import eca_neighbors
    import scipy.sparse as sp
    threads = int(num_threads) if num_threads else len(os.sched_getaffinity(0))
    n = len(umap_xy)
    k = min(n_neighbors, max(2, n - 1))
    # each cell's k nearest other cells, exact, ties by index: sklearn's kneighbors_graph(include_self=False) before
    # 2026-12-08 (owner: one neighbour search everywhere; the same graph but where distances tie)
    idx, _ = eca_neighbors.knn(np.asarray(umap_xy, dtype=np.float32), k, num_threads=threads)
    knn = sp.csr_matrix((np.ones(n * k), idx.ravel(), np.arange(0, n * k + 1, k)), shape=(n, n))
    knn = knn.maximum(knn.T)
    work = eca_leiden.Workspace()  # the runs of the search share their working memory

    def _run(res):
        return eca_leiden.leiden(knn, res, seed=random_state, num_threads=threads,
                                 deterministic=deterministic, workspace=work)

    history = []
    if target_k is None:
        labels_raw = _run(resolution)
        final_res = resolution
    else:
        lo, hi = 1e-3, 10.0
        cur_res = resolution
        labels_raw = _run(cur_res)
        n = len(np.unique(labels_raw))
        history.append((cur_res, n))
        for _ in range(max_iter):
            if abs(n - target_k) <= tol:
                break
            if n < target_k:
                lo = cur_res
                cur_res = cur_res * 1.5 if hi == 10.0 else (cur_res + hi) / 2
            else:
                hi = cur_res
                cur_res = cur_res * 0.5 if lo == 1e-3 else (cur_res + lo) / 2
            labels_raw = _run(cur_res)
            n = len(np.unique(labels_raw))
            history.append((cur_res, n))
        final_res = cur_res

    # Size-rank rename so label '0' is largest etc.
    ranked = pd.Series(labels_raw).value_counts()
    remap = {orig: rank for rank, (orig, _) in enumerate(ranked.items())}
    labels = pd.Series([remap[x] for x in labels_raw])
    info = {
        'final_resolution': float(final_res),
        'n_clusters': int(labels.nunique()),
        'history': history,
    }
    return labels, info


def _coordinates(adata, umap_key, umap_Nx2_mat):
    """The 2-D coordinates to cluster: ``umap_Nx2_mat`` if given, else
    ``obsm[umap_key]``. Validated, never silently subset — dropping rows here
    would misalign every downstream label with ``obs_names``."""
    if umap_Nx2_mat is not None:
        xy, src = np.asarray(umap_Nx2_mat, dtype=float), "umap_Nx2_mat"
        if xy.ndim != 2 or xy.shape[0] != adata.n_obs:
            raise ValueError(f"umap_Nx2_mat must have one row per cell "
                             f"({adata.n_obs}), got shape {xy.shape}")
    else:
        if umap_key not in adata.obsm:
            raise KeyError(f"umap_key {umap_key!r} not in adata.obsm")
        xy, src = np.asarray(adata.obsm[umap_key], dtype=float), f"obsm[{umap_key!r}]"
    if xy.ndim != 2 or xy.shape[1] < 2:
        raise ValueError(f"{src} must be 2-D with >=2 columns, got shape {xy.shape}")
    xy = xy[:, :2]
    n_bad = int((~np.isfinite(xy)).any(axis=1).sum())
    if n_bad:
        raise ValueError(
            f"{n_bad} cells have non-finite coordinates in {src} — clean or "
            f"subset them first (silently dropping rows would misalign labels "
            f"with obs_names)")
    return xy


@dataclass
class PartitionResult:
    """Return value of :func:`dissect_partition` — plain tables, no side effects.

    labels
        DataFrame indexed by ``adata.obs_names``: ``subcluster``
        (``c{cluster}_{rank}`` — THE per-cell identifier; within each RNA
        cluster, rank 0 is always its largest fragment, rank 1 the next, and
        so on strictly descending by size), ``rank`` (int) and ``is_main``
        (bool, ``rank == 0``). Write back with e.g.
        ``adata.obs["split"] = res.labels["subcluster"]``.

        Also carries ``_umap_partition`` (``u0`` …) — the RAW UMAP-side
        clustering used to build the product, ranked by size GLOBALLY across
        the whole embedding, not within any one RNA cluster. Two fragments
        of *different* RNA clusters can share a ``_umap_partition`` id, and
        ``u0`` is *not* generally each RNA cluster's largest fragment — do
        not use it as a per-parent rank (that footgun is exactly why it's
        underscore-prefixed and excluded from the headline API; use
        ``subcluster``/``rank`` for anything ranking-related).
    overlap
        RNA-cluster × UMAP-cluster crosstab of cell counts — the "cartesian
        product" the split is derived from. Columns are the raw
        ``_umap_partition`` ids (see the caveat above — a crosstab needs a
        shared column axis across all RNA clusters, which only the raw,
        globally-ranked partition can provide).
    fragments
        One row per non-empty (RNA cluster, UMAP fragment) combination:
        ``parent``, ``subcluster``, ``umap_label`` (the raw
        ``_umap_partition`` id this fragment came from — same global-rank
        caveat as above), ``n_cells``, ``frac_of_parent``, ``rank``,
        ``is_main``, ``is_minor_sibling``. ``is_minor_sibling`` = rank > 0
        **and** n_cells >= ``min_subcluster_size`` — a small fragment
        carrying the *same* RNA label as its main core (hence sibling), the
        direct answer to "which tiny same-label fragments hide in my
        clusters?".
    info
        UMAP-side clustering diagnostics: ``final_resolution``, ``n_clusters``
        and the (resolution, k) binary-search ``history``.
    """
    labels: pd.DataFrame
    overlap: pd.DataFrame
    fragments: pd.DataFrame
    info: dict = field(default_factory=dict)


def dissect_partition(
    adata,
    *,
    cluster_col: str,
    umap_key: str = "X_umap",
    umap_Nx2_mat: np.ndarray | None = None,
    umap_n_neighbors: int = 30,
    umap_resolution: float = 0.5,
    umap_target_k: int | None = None,
    umap_target_tol: int = 2,
    umap_random_state: int = 0,
    min_subcluster_size: int = 50,
    num_threads: int | None = None,
    deterministic: bool = False,
) -> PartitionResult:
    """Split each precomputed RNA cluster into a main core + minor siblings.

    Crosses the **precomputed** RNA-side clustering in ``adata.obs[cluster_col]``
    with a UMAP-side clustering computed here (kNN + Leiden on
    ``adata.obsm[umap_key][:, :2]``). Within each RNA cluster its UMAP fragments
    are ranked by size and named ``c{cluster}_{rank}``: rank 0 is the clean
    main core, the rest are its minor siblings. Pure function — ``adata`` is
    read-only and never modified; write-back is the caller's one-liner.

    Parameters
    ----------
    adata
        AnnData with ``obs[cluster_col]`` (the precomputed clustering — this
        function never re-clusters the RNA side) and a 2-D embedding in
        ``obsm[umap_key]``.
    cluster_col
        Name of the precomputed RNA-side cluster column in ``obs``.
    umap_key
        Key of the 2-D UMAP coordinates in ``obsm`` (extra columns ignored).
    umap_Nx2_mat
        Alternative to ``umap_key``: a precomputed UMAP coordinate matrix
        passed directly, one row per cell in ``adata`` order (>=2 columns,
        extra columns ignored). When given it takes precedence over
        ``umap_key`` and ``obsm`` is not touched; row count must equal
        ``adata.n_obs`` (``ValueError`` otherwise).
    umap_n_neighbors, umap_resolution, umap_random_state
        UMAP-side clustering knobs (kNN graph size, Leiden resolution / seed
        on that graph). Defaults are sane; rarely worth touching.
    umap_target_k, umap_target_tol
        Granularity matching. ``umap_target_k=None`` (default) targets the
        RNA side's own cluster count: the UMAP-side resolution is
        binary-searched until the UMAP partition has ``umap_target_k ±
        umap_target_tol`` clusters, so both partitions have comparable
        granularity — too fine chops cores into fake siblings, too coarse
        swallows real ones. Pass an int to override the target explicitly.
    min_subcluster_size
        Not a clustering knob: fragments with rank > 0 and at least this many
        cells get ``is_minor_sibling=True`` in the fragment table.
    num_threads, deterministic
        Threads and mode of the UMAP-side clustering (``umap_leiden_partition``).

    Returns
    -------
    PartitionResult
        ``labels`` / ``overlap`` / ``fragments`` / ``info`` (see its docstring).

    Raises
    ------
    KeyError
        ``cluster_col`` not in ``obs`` or ``umap_key`` not in ``obsm``.
    ValueError
        Embedding has fewer than 2 columns, or contains non-finite
        coordinates (count reported; clean or subset first — silently
        dropping rows would misalign labels with ``obs_names``).
    """
    # 1 — inputs: precomputed RNA labels + validated 2-D coordinates
    if cluster_col not in adata.obs.columns:
        raise KeyError(f"cluster_col {cluster_col!r} not in adata.obs")
    rna = adata.obs[cluster_col].astype(str).values
    xy = _coordinates(adata, umap_key, umap_Nx2_mat)

    # 2 — UMAP-side clustering, granularity-matched to the RNA side by default
    if umap_target_k is None:
        umap_target_k = len(pd.unique(rna))
    raw, info = umap_leiden_partition(
        xy, target_k=umap_target_k, resolution=umap_resolution,
        n_neighbors=umap_n_neighbors, tol=umap_target_tol,
        random_state=umap_random_state, num_threads=num_threads,
        deterministic=deterministic)
    umap_lab = np.array([f"u{int(x)}" for x in raw])

    # 3 — the cartesian product: RNA-cluster × UMAP-cluster cell counts.
    # "_umap_partition": leading underscore flags it as the raw, globally
    # size-ranked UMAP-side clustering — NOT ranked within any one RNA
    # cluster, so it must never be mistaken for a per-parent rank (that mixup
    # is exactly the footgun step 4 exists to route around).
    overlap = pd.crosstab(rna, umap_lab)
    overlap.index.name = cluster_col
    overlap.columns.name = "_umap_partition"

    # 4 — within each RNA cluster, rank fragments by size (desc; ties broken
    #     by the crosstab's column order — deterministic) → c{parent}_{rank}
    frag_rows, name_of = [], {}
    for parent, row in overlap.iterrows():
        row = row[row > 0].sort_values(ascending=False, kind="stable")
        total = int(row.sum())
        for rank, (ulab, n) in enumerate(row.items()):
            name_of[(parent, ulab)] = (f"c{parent}_{rank}", rank)
            frag_rows.append({
                "parent": parent, "subcluster": f"c{parent}_{rank}",
                "_umap_partition": ulab, "n_cells": int(n),
                "frac_of_parent": float(n) / total,
                "rank": rank, "is_main": rank == 0,
                "is_minor_sibling": rank > 0 and int(n) >= min_subcluster_size,
            })
    fragments = pd.DataFrame(frag_rows, columns=[
        "parent", "subcluster", "_umap_partition", "n_cells", "frac_of_parent",
        "rank", "is_main", "is_minor_sibling"])

    # 5 — per-cell labels, aligned to obs_names. subcluster/rank/is_main are
    # the headline API (rank strictly descends by size within each parent);
    # _umap_partition trails last — raw, globally-ranked, kept for
    # traceability only (see the PartitionResult docstring's footgun note).
    subs, ranks = zip(*(name_of[(p, u)] for p, u in zip(rna, umap_lab)))
    labels = pd.DataFrame({
        "subcluster": list(subs),
        "rank": list(ranks),
        "is_main": [r == 0 for r in ranks],
        "_umap_partition": umap_lab,
    }, index=adata.obs_names.copy())

    return PartitionResult(labels=labels, overlap=overlap,
                           fragments=fragments, info=info)
