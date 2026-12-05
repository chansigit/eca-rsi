"""The embedding, neighbour graph, Leiden clusters, UMAP and doublet scores the kernels compute on the CPU (decision
0027, amended 2026-12-01): brisc runs the PCA, the neighbour search and cxds; the graph is scanpy's UMAP-weighted
graph (as before 0.4.23), built by eca-umap; Leiden is our own eca-leiden (decision 0030) through leiden() /
leiden_search(), Harmony our own eca-harmony on the CPU and on a GPU (decision 0028), the UMAP layout our own eca-umap
on that same graph (umap_layout, decision 0029), the Wilcoxon DEG our own eca-deg (wilcoxon, decision 0031). Each of
them gets a thread per CPU of the task (threads()). Arrays in,
arrays out. osp and msp import it (zmip through msp); a GPU worker keeps the RAPIDS path of its kernel. The PCA, the
graph, Harmony and the layout are the same for any number of threads; the Leiden labels are when LEIDEN_DETERMINISTIC.

pca() clips each scaled gene at SCALE_MAX, as sc.pp.scale(max_value=10) did before 0.4.23 and eca-pp's probe does:
unclipped, a gene detected in a few cells pulled them into clusters of their own (22 Leiden clusters instead of 10 on
one T-cell lineage of pbmc68k). graph() builds scanpy's UMAP-weighted graph (what sc.pp.neighbors gives, from
eca_umap.fuzzy_graph) on the neighbours brisc finds: brisc's shared-nearest-neighbour graph cut the same cells into 16
clusters and twice the standissect fragments. store() writes it in scanpy's layout, so PAGA, a Leiden restricted to
one cluster, msp's overcluster and zmip's lineage plan read it unchanged. scrublet() is scanpy's Scrublet with its PCA
and its neighbour search on brisc."""
import os

import numpy as np
import scipy.sparse as sp

# Below this many cells brisc has too little to work with (its Leiden at resolution 2 put each of 20 cells in a
# cluster of its own and stopped); callers keep their scanpy path, as they do on a GPU worker.
MIN_CELLS = 100
SCALE_MAX = 10.0  # sc.pp.scale(max_value=10): each gene's z-scores are clipped here before the PCA
# The CPUs this task may use: the pool pins each task to its own (warm_pool --pin). Read before brisc is imported, whose
# __init__ widens the affinity to every CPU of the job (os.sched_setaffinity(0, range(os.cpu_count()))); _brisc() puts
# it back, so brisc and everything after it in the process keep to the task's CPUs.
_AFFINITY = os.sched_getaffinity(0)


def threads() -> int:
    """The CPUs this process may use (its affinity mask when cellgraph was imported, not the node's core count)."""
    return max(1, len(_AFFINITY))


def _keep_affinity():
    """Put back the task's CPU mask: brisc's and eca-harmony's imports widen it to every CPU of the job."""
    if os.sched_getaffinity(0) != _AFFINITY:
        os.sched_setaffinity(0, _AFFINITY)


def _brisc():
    """brisc's SingleCell, with the task's CPU affinity restored after brisc's import widened it."""
    from brisc import SingleCell

    _keep_affinity()
    return SingleCell


def _cells(n_obs, X=None, var=None, obs=None, obsm=None):
    import polars as pl

    SingleCell = _brisc()

    X = sp.csr_array((n_obs, 1), dtype=np.float32) if X is None else sp.csr_array(X, dtype=np.float32)
    var = pl.DataFrame({"_gene": np.arange(X.shape[1]).astype(str), **(var or {})})
    obs = pl.DataFrame({"_cell": np.arange(n_obs).astype(str), **(obs or {})})
    return SingleCell(X=X, obs=obs, var=var, obsm=obsm or {}, num_threads=threads()).skip_qc()


def _pcs(X, n_comps, scale=False) -> np.ndarray:
    """The PCA of the cells x genes matrix X on brisc (IRLBA): centred, and with `scale` each gene also scaled to unit
    variance. float32, cells x n_comps."""
    s = _cells(X.shape[0], X=X).with_uns(normalized=True)
    # match_parallel: one thread computes what several do (brisc's single-thread shortcut changes the rounding)
    s = s.pca(QC_column=None, hvg_column=None, num_PCs=int(n_comps), scale=scale, match_parallel=threads() == 1)
    return np.ascontiguousarray(s.obsm["pca"], dtype=np.float32)


def _clipped_scaled(X, max_value=SCALE_MAX):
    """Sparse Xh with X's pattern such that Xh + 1 c^T equals clip(scale(X), -max_value, max_value), scale() being
    scanpy's: zero mean, unit variance (ddof=1), a zero variance left alone. c holds the value every zero entry of a
    gene takes after scaling and clipping, one constant per column, which a centred PCA removes; so the centred,
    unscaled PCA of Xh is the PCA of the clipped scaled matrix, and nothing is densified (eca-pp's probe, the same)."""
    X = sp.csr_matrix(X, dtype=np.float64)
    n = X.shape[0]
    mean = np.asarray(X.mean(axis=0)).ravel()
    var = (np.asarray(X.multiply(X).mean(axis=0)).ravel() - mean**2) * n / (n - 1)
    std = np.sqrt(np.maximum(var, 0))
    std[std == 0] = 1
    zero = np.clip(-mean / std, -max_value, max_value)
    z = np.clip((X.data - mean[X.indices]) / std[X.indices], -max_value, max_value)
    return sp.csr_matrix(((z - zero[X.indices]).astype(np.float32), X.indices, X.indptr), shape=X.shape)


def pca(counts, hvg, n_comps) -> np.ndarray:
    """PCs of the highly variable genes `hvg` (boolean per gene): counts per 10,000 over all genes and log1p, each
    gene of `hvg` scaled to zero mean and unit variance and clipped at SCALE_MAX, then IRLBA. float32, cells x n_comps;
    the PCA of sc.pp.normalize_total, log1p, scale(max_value=10) and PCA."""
    X = sp.csr_matrix(counts, dtype=np.float32)
    size = np.asarray(X.sum(axis=1)).ravel()  # over all genes; only the HVG columns are normalised and kept
    X = sp.diags(np.divide(1e4, size, out=np.zeros_like(size), where=size > 0)) @ X[:, np.asarray(hvg, dtype=bool)]
    X.data = np.log1p(X.data)
    return _pcs(_clipped_scaled(X), n_comps)


def _finite(rep) -> np.ndarray:
    """`rep` as eca-harmony takes it, refused when not finite (eca-harmony checks too since 0.2.1; its 0.1.0 build let
    NaN through, -Ofast)."""
    rep = np.ascontiguousarray(rep, dtype=np.float32)
    if not np.isfinite(rep).all():
        raise ValueError("Harmony input has NaN or infinite values")
    return rep


# eca-harmony's own 10 iterations leave some sources unconverged (ECA-PP's rule, owner 2026-12-05: 10, then 100). It
# stops at convergence and runs the same way under either limit, so one run with 100 is that rule's result: a source
# converging within 10 gets the 10-iteration embedding bit for bit (Lymph_Node, 18 batches: 5 iterations either way).
HARMONY_MAX_ITERATIONS = 100


def harmony(rep, batch, return_info=False, **overrides):
    """Harmony2 on the embedding `rep`, one batch label per cell, by eca-harmony on the task's CPUs (decision 0028),
    up to HARMONY_MAX_ITERATIONS. `overrides` are eca-harmony's own parameters (theta, sigma, tau, alpha,
    max_iterations, ...). float32; with `return_info` also eca-harmony's dict (iterations, converged, ...)."""
    from eca_harmony import eharmonize

    _keep_affinity()
    z, info = eharmonize(_finite(rep), np.asarray(batch).astype(str), seed=0, num_threads=threads(), return_info=True,
                         **{"max_iterations": HARMONY_MAX_ITERATIONS, **overrides})
    z = np.ascontiguousarray(z, dtype=np.float32)
    return (z, info) if return_info else z


# The image's CUDA libraries (nvidia-*-cu12 wheels), in dependency order: the GPU library is linked against them by name.
_CUDA_LIBS = ("nvjitlink/lib/libnvJitLink.so.12", "cublas/lib/libcublasLt.so.12", "cublas/lib/libcublas.so.12",
              "cusparse/lib/libcusparse.so.12", "cusolver/lib/libcusolver.so.11")


def harmony_gpu(rep, batch, return_info=False, **overrides):
    """harmony() on the GPU this task holds (eca-harmony's CUDA implementation, the same model and parameters)."""
    import ctypes

    import nvidia

    for lib in _CUDA_LIBS:
        ctypes.CDLL(os.path.join(nvidia.__path__[0], lib), mode=ctypes.RTLD_GLOBAL)
    from eca_harmony.gpu import eharmonize_gpu

    _keep_affinity()
    z, info = eharmonize_gpu(_finite(rep), np.asarray(batch).astype(str), seed=0, num_threads=threads(), return_info=True,
                             **{"max_iterations": HARMONY_MAX_ITERATIONS, **overrides})
    z = np.ascontiguousarray(z, dtype=np.float32)
    return (z, info) if return_info else z


def umap_layout(rep, connectivities) -> np.ndarray:
    """eca-umap's layout (decision 0029) of the graph `connectivities` (scanpy's, the one Leiden uses), anchored on
    `rep`: min_dist 0.5 (scanpy's default), its own epochs (500 up to 10,000 cells, else 1200), seed 0, a thread per
    CPU of the task, pinned (the same layout for any thread count). float32, cells x 2."""
    import eca_umap

    _keep_affinity()
    rep = np.ascontiguousarray(rep, dtype=np.float32)
    return eca_umap.umap(rep, graph=sp.csr_matrix(connectivities), min_dist=0.5, seed=0, num_threads=threads())


def _knn(cells, k):
    """Each cell's k nearest other cells in brisc's IVF search: (indices, Euclidean distances), cells x k."""
    s = cells.neighbors(QC_column=None, num_neighbors=int(k))
    return np.asarray(s.obsm["neighbors"], dtype=np.int64), np.sqrt(np.maximum(np.asarray(s.obsm["distances"], dtype=np.float64), 0))


def graph(rep, n_neighbors, resolutions=(), umap=True) -> dict:
    """The n_neighbors nearest neighbours of each cell in `rep` (the cell itself counted, as scanpy counts it) from
    brisc's search, UMAP's fuzzy graph on them, a Leiden clustering per resolution (eca-leiden, _communities) and,
    with `umap`, eca-umap's layout of the same graph (umap_layout). The graph is
    eca_umap.fuzzy_graph's: the one sc.pp.neighbors builds from the same neighbours, bit for bit (PBMC68k at 15 and
    30 neighbours, 5,000 and 150 cells, more neighbours than cells, duplicated cells), in 0.09 s at 67,588 cells
    where scanpy's first call of a process imports umap-learn and compiles its numba code (owner 2026-12-05).
    Returns distances and connectivities (scipy CSR, cells x cells), labels {resolution: (codes, categories)}, umap
    (cells x 2 float32 or None) and the uns['neighbors'] record as scanpy writes it."""
    import anndata as an
    import eca_umap
    import pandas as pd

    n = rep.shape[0]
    if n < MIN_CELLS:
        raise ValueError(f"cellgraph needs at least {MIN_CELLS} cells, got {n}")
    k = int(min(n_neighbors, n))
    rep = np.ascontiguousarray(rep, dtype=np.float32)
    idx, dist = _knn(_cells(n, obsm={"pca": rep}), k - 1)
    distances = sp.csr_matrix((dist.ravel(), idx.ravel(), np.arange(0, n * (k - 1) + 1, k - 1)), shape=(n, n))
    _keep_affinity()
    connectivities = eca_umap.fuzzy_graph(idx, dist, fix_self_nn=True, num_threads=threads())
    tmp = an.AnnData(obs=pd.DataFrame(index=pd.RangeIndex(n).astype(str)))
    keys = {float(r): f"_leiden_{i}" for i, r in enumerate(resolutions)}
    leiden(tmp, keys, adjacency=connectivities)
    labels = {r: (tmp.obs[k].cat.codes.to_numpy().astype(np.int32), list(tmp.obs[k].cat.categories)) for r, k in keys.items()}
    embedding = umap_layout(rep, connectivities) if umap else None
    record = {"connectivities_key": "connectivities", "distances_key": "distances",
              "params": {"n_neighbors": k, "method": "umap", "random_state": 0, "metric": "euclidean", "knn": "brisc"}}
    return {"distances": distances, "connectivities": connectivities, "labels": labels, "umap": embedding, "neighbors": record}


def store(ad, g, keys):
    """Write graph()'s result into `ad` in scanpy's layout; `keys` names the obs column of each resolution."""
    import pandas as pd

    ad.obsp["distances"], ad.obsp["connectivities"] = g["distances"], g["connectivities"]
    ad.uns["neighbors"] = g["neighbors"]
    for r, key in keys.items():
        codes, cats = g["labels"][float(r)]
        ad.obs[key] = pd.Categorical.from_codes(codes, cats)
        ad.uns[key] = {"params": _leiden_params(float(r), 0)}
    if g["umap"] is not None:
        ad.obsm["X_umap"] = g["umap"]


# eca-leiden's mode (owner 2026-12-04: the fast one). False: threads move cells as soon as they have decided, so
# with two or more threads the labels differ from run to run about as they do between two seeds (PBMC68k, 4 threads:
# ARI between two runs 0.95 / 0.92 / 0.81 at resolution 0.3 / 1 / 2; igraph between seeds 0 and 1: 0.94 at 1, 0.60 at
# 2); one thread repeats. True: the seed fixes the labels for any number of threads, 0.05-0.1 s more per call at
# 67,588 cells. No step computes a clustering twice and expects the same labels: each is written where it is made.
LEIDEN_DETERMINISTIC = False


def _leiden_params(resolution, seed):
    import eca_leiden

    return {"resolution": resolution, "random_state": seed, "n_iterations": eca_leiden.default_iterations(resolution)}


def _communities(adjacency, resolutions, seed) -> dict:
    """{resolution: labels (int32, 0 = the largest community)} of the symmetric weighted graph `adjacency`: our own
    eca-leiden (decision 0030) on every CPU of the task, modularity with a resolution as igraph's Leiden optimised
    it, its own number of runs (2 below resolution 1, 3 from 1 on). Several resolutions run side by side
    (leiden_many shares the threads out among them: 0.66 s against 0.81 s one after another for PBMC68k's three on 4
    CPUs; igraph took 3.5-4.6 s each)."""
    import eca_leiden

    _keep_affinity()
    a = sp.csr_matrix(adjacency)
    rs = [float(r) for r in resolutions]
    kw = dict(seed=seed, num_threads=threads(), deterministic=LEIDEN_DETERMINISTIC)
    if len(rs) == 1:
        return {rs[0]: eca_leiden.leiden(a, rs[0], **kw)}
    return eca_leiden.leiden_many(a, rs, **kw) if rs else {}


def leiden(ad, keys, *, adjacency=None, seed=0, restrict_to=None):
    """Leiden at each resolution of `keys` ({resolution: obs key}) on one graph (ad.obsp["connectivities"] unless
    `adjacency`; _communities), written as scanpy's tl.leiden writes it: obs[key] categorical with natsorted string
    categories, uns[key] {"params", "modularity"}. restrict_to=(obs key, [categories]) clusters only those cells; they
    get scanpy's labels ("3,0", "3,1"), every other cell keeps its own."""
    import eca_leiden
    import pandas as pd
    from natsort import natsorted

    adjacency = ad.obsp["connectivities"] if adjacency is None else adjacency
    inside = None
    if restrict_to is not None:
        rkey, cats = restrict_to
        for c in cats:
            if c not in ad.obs[rkey].cat.categories:
                raise ValueError(f"{c!r} is not a valid category for {rkey!r}")
        inside = ad.obs[rkey].isin(cats).to_numpy()
        adjacency = sp.csr_matrix(adjacency)[inside][:, inside]
    found = _communities(adjacency, list(keys), seed)
    for r, key in keys.items():
        m = found[float(r)]
        groups = m.astype(str)
        if inside is not None:
            whole = ad.obs[rkey].astype(str).to_numpy(dtype=object)
            whole[inside] = [f"{'-'.join(cats)},{x}" for x in groups]
            groups = whole
        ad.obs[key] = pd.Categorical(values=groups, categories=natsorted(map(str, np.unique(groups))))
        ad.uns[key] = {"params": _leiden_params(r, seed), "modularity": eca_leiden.quality(adjacency, m, float(r))}


def leiden_search(adjacency, target, tolerance, seed=0) -> tuple[np.ndarray, float]:
    """(labels, resolution): Leiden at the first resolution whose median cluster size is within `tolerance` (a
    fraction) of `target`, else the closest one tried. From resolution 1 by factors of 4 until the target is
    bracketed, then up to 5 steps that interpolate log resolution against log median size (close to a line). The
    median is not monotone in the resolution (a PBMC68k lineage: r 1.41 -> 233, 1.68 -> 344, 2 -> 193), so a finer
    search only chases noise: on PBMC68k and five lineages this takes 1-5 runs where doubling and 5 bisections took
    7-10 (owner 2026-12-04: 15 %). Fewer than 2 x target cells: resolution 0.1."""
    import math

    import eca_leiden

    _keep_affinity()
    graph = sp.csr_matrix(adjacency)  # not `a`: the interpolation below names its logs a and b
    work = eca_leiden.Workspace()  # the runs of one search share their working memory
    tried = {}

    def median(r):
        if r not in tried:
            m = eca_leiden.leiden(graph, r, seed=seed, num_threads=threads(), deterministic=LEIDEN_DETERMINISTIC, workspace=work)
            tried[r] = (float(np.median(np.bincount(m))), m)
        return tried[r][0]

    def off(r):
        return abs(math.log(tried[r][0] / target))

    tol = math.log(1 + tolerance)
    if graph.shape[0] < 2 * target:
        median(0.1)
    else:
        lo = hi = 1.0
        if median(1.0) > target:
            while median(hi) > target and off(hi) > tol and hi < 512:
                lo, hi = hi, hi * 4
        else:
            while median(lo) < target and off(lo) > tol and lo > 0.02:
                lo, hi = lo / 4, lo
        for _ in range(5):
            if min(off(r) for r in tried) <= tol:
                break
            a, b = math.log(tried[lo][0] / target), math.log(tried[hi][0] / target)
            mid = math.exp(math.log(lo) + a / (a - b) * math.log(hi / lo)) if a > 0 > b else math.sqrt(lo * hi)
            lo, hi = (mid, hi) if median(mid) > target else (lo, mid)
    best = min(tried, key=lambda r: (off(r), r))
    return tried[best][1].astype(str), best


def wilcoxon(X, labels, comparisons=None, *, names, keep=None, top_n=None):
    """Wilcoxon rank-sum tests of groups of cells for every gene, on our own eca-deg (decision 0031), as the table
    sc.get.rank_genes_groups_df gave with pts: group, names, scores, logfoldchanges, pvals, pvals_adj
    (Benjamini-Hochberg over all genes of X), pct_nz_group, pct_nz_reference; the comparisons in their order, each
    by score, highest first, its top_n rows or all of them.

    X: cells x genes, log-normalised, CSR or dense. labels: one per cell; a cell without one (NaN) is in no group and
    in every "rest". comparisons: [(group, reference)], reference None = every other cell, else the groups pooled
    (a name that is no group counts for nothing); default every group that has cells against the rest. keep: boolean mask of the cells that take part at all; the
    others are in no group and no reference, and nothing is copied to leave them out.

    The scores are scanpy's default (the normal approximation without tie correction: every threshold here was set
    on them), on values compared to two decimals. One pass over X computes every comparison, on a thread per CPU of
    the task, or on its GPU when the pool gave it one (CUDA_VISIBLE_DEVICES; eca-deg 0.1.1's GPU engine gives the
    same bytes); the result depends on neither."""
    import eca_deg
    import pandas as pd

    _keep_affinity()
    cat = pd.Categorical(labels)
    groups = np.asarray(cat.categories, dtype=object)
    codes = cat.codes.astype(np.int32)
    codes[codes < 0] = len(groups)
    if keep is not None:
        codes[~np.asarray(keep, dtype=bool)] = -1
    at = {g: i for i, g in enumerate(groups)}
    if comparisons is None:
        sizes = np.bincount(codes[codes >= 0], minlength=len(groups))[: len(groups)]
        comparisons = [(g, None) for g in groups[sizes > 0]]
    pairs = [(at[g], None if ref is None else [at[r] for r in ref if r in at and r != g]) for g, ref in comparisons]
    if sp.issparse(X) and X.format == "csr" and not X.has_sorted_indices:
        X = X.sorted_indices()  # eca-deg reads each row's genes in order
    device = "gpu" if os.environ.get("CUDA_VISIBLE_DEVICES") else "cpu"  # the pool sets it, empty on a CPU task
    result = eca_deg.wilcoxon(X, codes, pairs, tie_correct=False, n_threads=threads(), device=device)
    table = result.table(top_n=top_n or 0, full=top_n is None, names=np.asarray(names, dtype=object), n_threads=threads())
    group = np.asarray([g for g, _ in comparisons], dtype=object)[table["comparison"].to_numpy()]
    return pd.DataFrame({  # names as strings: eca-deg 0.1.1 gives the genes as a Categorical
        "group": group, "names": table["gene"].to_numpy(dtype=object), "scores": table["z"], "logfoldchanges": table["logfc"],
        "pvals": table["pval"], "pvals_adj": table["pval_adj"], "pct_nz_group": table["pct1"],
        "pct_nz_reference": table["pct2"]})


def doublets(counts) -> tuple[np.ndarray, float]:
    """cxds doublet scores (co-expression of gene pairs rarely seen together) of one library and the threshold brisc
    calls doublets above: the median score of doublets simulated from random pairs of its cells. Returned as the
    highest score of a cell brisc did not call, so score > threshold is exactly its call."""
    s = _cells(counts.shape[0], X=counts).find_doublets(QC_column=None, batch_column=None)
    score = s.obs["doublet_score"].to_numpy().astype(np.float64)
    called = s.obs["doublet"].to_numpy().astype(bool)
    threshold = float(score[~called].max()) if (~called).any() else float(score.min()) - 1.0
    if not np.array_equal(score > threshold, called):
        raise ValueError("cxds calls are not a threshold on its scores")
    return score.astype(np.float32), threshold


def scrublet(counts, n_prin_comps=30, seed=0) -> dict:
    """sc.pp.scrublet at the defaults osp ran through 0.4.22 (one library, 2 simulated doublets per cell, expected
    doublet rate 0.05), with its two slow steps on brisc: the PCA (fitted to the observed cells, the simulated doublets
    projected onto its axes, as Scrublet does) and the neighbour search (approximate, Scrublet's own default; as in
    scanpy, a point's score counts its k_adj - 1 nearest other points over k_adj). Returns doublet_score (NaN for a cell
    scanpy's filter drops: under 3 genes), predicted_doublet (all False when no threshold is found) and the
    uns['scrublet'] record osp and msp read: doublet_scores_sim, parameters, and threshold when one was found."""
    import anndata as an
    import scanpy as sc
    from skimage.filters import threshold_minimum

    expected_rate = 0.05
    n_cells = counts.shape[0]
    a = an.AnnData(sp.csr_matrix(counts, dtype=np.float32))
    a.obs_names = np.arange(n_cells).astype(str)
    sc.pp.filter_genes(a, min_cells=3)
    sc.pp.filter_cells(a, min_genes=3)
    kept = a.obs_names.astype(int)
    # the doublets are simulated from raw counts of the genes left after normalisation and variable-gene selection
    a.layers["raw"] = a.X.copy()
    sc.pp.normalize_total(a)
    a.layers["log1p"] = a.X.copy()
    sc.pp.log1p(a, layer="log1p")
    sc.pp.highly_variable_genes(a, layer="log1p")
    a = a[:, a.var["highly_variable"].to_numpy()].copy()
    sim = sc.pp.scrublet_simulate_doublets(a, layer="raw", sim_doublet_ratio=2.0, synthetic_doublet_umi_subsampling=1.0, random_seed=seed)
    sc.pp.normalize_total(a, target_sum=1e6)
    sc.pp.normalize_total(sim, target_sum=1e6)
    obs, simx = sp.csr_matrix(a.X, dtype=np.float64), sp.csr_matrix(sim.X, dtype=np.float64)
    n_obs, n_sim = obs.shape[0], simx.shape[0]
    # the PCA of the z-scores with the observed cells' gene means and deviations (ddof=1), z = y - mean/sd with
    # y = X/sd: brisc scales and centres the observed cells itself (fast; any other ddof only scales every PC by one
    # factor, and the distances with it), and the axes come back from its PCs (pcs = centred(y) @ axes), so the
    # simulated doublets project onto the same axes
    mean = np.asarray(obs.mean(axis=0)).ravel()
    sd = np.sqrt((np.asarray(obs.multiply(obs).mean(axis=0)).ravel() - mean**2) * n_obs / (n_obs - 1))
    sd[sd == 0] = 1
    y, y_sim = obs @ sp.diags(1 / sd), simx @ sp.diags(1 / sd)
    pcs = _pcs(obs, min(n_prin_comps, n_obs - 1, y.shape[1] - 1), scale=True).astype(np.float64)
    axes = (y.T @ pcs) / (pcs**2).sum(axis=0)
    shift = (mean / sd) @ axes
    manifold = np.vstack([y @ axes - shift, y_sim @ axes - shift]).astype(np.float32)
    k = round(0.5 * np.sqrt(n_obs))
    k_adj = round(k * (1 + n_sim / float(n_obs)))
    idx, _ = _knn(_cells(n_obs + n_sim, obsm={"pca": manifold}), k_adj - 1)
    n_sim_neigh = (idx >= n_obs).sum(axis=1)
    # Scrublet's Bayesian score: the doublet likelihood from the share of simulated doublets among the neighbours
    rho, r, nn = expected_rate, n_sim / float(n_obs), float(k_adj)
    q = (n_sim_neigh + 1) / (nn + 2)
    score = q * rho / r / (1 - rho - q * (1 - rho - rho / r))
    score_obs, score_sim = score[:n_obs], score[n_obs:]
    record = {"doublet_scores_sim": score_sim,
              "parameters": {"expected_doublet_rate": expected_rate, "sim_doublet_ratio": 2.0, "n_neighbors": k,
                             "random_state": seed, "pca": "brisc", "neighbours": "brisc"}}
    doublet_score = np.full(n_cells, np.nan)
    doublet_score[kept] = score_obs
    predicted = np.zeros(n_cells, dtype=bool)
    try:
        threshold = float(threshold_minimum(score_sim))
    except Exception:  # noqa: BLE001 -- scanpy's rule: no threshold, nothing called, the scores stay
        threshold = None
    if threshold is not None:
        record["threshold"] = threshold
        predicted[kept] = score_obs > threshold
    return {"doublet_score": doublet_score, "predicted_doublet": predicted, "uns": record}
