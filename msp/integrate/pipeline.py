"""The integration pipeline: merge per-sample files, then normalize → HVG per
batch → PCA → harmony → neighbors → leiden → UMAP → fragment / QC / DEG
evidence → integrated.h5ad and figures.

``integrate_adata`` runs the stage functions below in order; each one prints
its progress the same way the original single function did, so Slurm logs
read the same.
"""

from __future__ import annotations

import logging
import math
import os
from concurrent.futures import ThreadPoolExecutor

import numba
import numpy as np
import pandas as pd
import scanpy as sc
import scipy.sparse as sp
from sklearn.decomposition import PCA

import cellgraph

from ..compute import gpu_requested, resolve_endpoint
from ..log import ensure
from ..plots import save_single_umap, slug
from ..steps import begin_step, complete_step
from .deg import _cluster_annotations
from .fragments import _fractal_marker_heatmap, _minor_sibling_qc
from .outliers import _build_removal_mask, _cell_level_outliers, _leiden_cluster_qc_violins, _preannotation_removal_umap
from .qc import _qc_outputs

log = logging.getLogger(__name__)


def load_and_merge(inputs, batch_col, counts_layer="counts"):
    """Read per-sample clustered.h5ad files and concat them.

    Hard checks: identical var axis (they all come from one organized
    h5ad), exactly one batch value per file, globally unique barcodes —
    any violation is an error, never silently papered over.
    """
    import anndata as ad
    import h5py

    adatas, var_ref = [], None
    for path in inputs:
        # obs, var and the counts: a third of an OSP output; X, decontX, the graphs and uns are not read (X was
        # read and copied, then dropped: anndata 0.13 lists X as layers[None]). Reading OSP's X to reuse it would
        # cost 3.3 s to save 4.3 s of normalising on Lymph_Node (docs/history/PERF_20261204.md)
        with h5py.File(path, "r") as stream:
            if counts_layer not in stream.get("layers", {}):
                raise ValueError(f"{path}: missing layers[{counts_layer!r}]")
            a = ad.AnnData(obs=ad.io.read_elem(stream["obs"]), var=ad.io.read_elem(stream["var"]),
                           layers={counts_layer: ad.io.read_elem(stream["layers"][counts_layer])})
        if var_ref is None:
            var_ref = a.var_names
        elif not a.var_names.equals(var_ref):
            raise ValueError(f"{path}: var axis differs from the first input — same-unit samples must share genes")
        vals = a.obs[batch_col].astype(str).unique()
        if len(vals) != 1:
            raise ValueError(f"{path}: expected one {batch_col!r} value, found {list(vals)}")
        sample = vals[0]
        for c in a.obs.columns:
            if c.startswith("leiden_"):
                a.obs[c] = (sample + ":" + a.obs[c].astype(str)).astype("category")
        adatas.append(a)

    # Gene axes were checked above, so an outer join only widens obs metadata.
    # Missing QC/labels remain missing, never invented negative calls or zeros.
    merged = ad.concat(adatas, join="outer", merge="same")
    for col in merged.obs:
        values = merged.obs[col]
        if values.dtype == object and values.dropna().map(lambda v: isinstance(v, (bool, np.bool_))).all():
            # Nullable booleans stored as object cannot be serialized by H5AD.
            merged.obs[col] = pd.Categorical(values, categories=[False, True])
    if merged.obs_names.duplicated().any():
        n = int(merged.obs_names.duplicated().sum())
        raise ValueError(f"{n} duplicated barcodes across samples — inputs must be disjoint cells")
    total = sum(a.n_obs for a in adatas)
    if merged.n_obs != total:
        raise ValueError(f"concat lost cells: {merged.n_obs} != {total}")
    return merged


# ---------------------------------------------------------------- stages


def _validate_inputs(ad, batch_col, resolutions, n_top_genes, n_pcs, n_neighbors, counts_layer):
    if batch_col not in ad.obs:
        raise ValueError(f"missing obs[{batch_col!r}] — batch_col must name an obs column")
    if not resolutions:
        raise ValueError("resolutions must contain at least one positive value")
    if any(not math.isfinite(float(r)) or float(r) <= 0 for r in resolutions):
        raise ValueError(f"resolutions must be finite and positive, got {resolutions!r}")
    if len({float(r) for r in resolutions}) != len(resolutions):
        raise ValueError(f"resolutions must be unique, got {resolutions!r}")
    if n_top_genes <= 0 or n_pcs <= 0 or n_neighbors <= 0:
        raise ValueError("n_top_genes, n_pcs, and n_neighbors must be positive")
    if ad.n_obs < 3:
        raise ValueError(f"at least 3 cells are required for integration, found {ad.n_obs}")
    if ad.n_vars < 2:
        raise ValueError(f"at least 2 genes are required for PCA, found {ad.n_vars}")
    if n_neighbors >= ad.n_obs:
        raise ValueError(f"n_neighbors must be smaller than n_obs ({ad.n_obs}), got {n_neighbors}")
    if counts_layer not in ad.layers:
        raise ValueError(f"missing layers[{counts_layer!r}] — raw counts are required")


LOGNORM_CHECK_ROWS = 256


def _lognorm(ad):
    """normalize_total(1e4) and log1p of X, in place."""
    sc.pp.normalize_total(ad, target_sum=1e4)
    sc.pp.log1p(ad)


def _lognorm_reusable(X, counts):
    """Whether X already is _lognorm of the counts, bit for bit, so it need not be computed again (owner 2026-12-05):
    a zoom-in lineage's subset of annotated.h5ad holds it (the merge reads only the counts). OSP's clustered.h5ad and
    msp's own outputs store exactly that, and the same software gives a
    cell the same bits whatever cells it is normalised with (one sample alone, all merged or a random third of the
    cells: identical on Lymph_Node's 122,695 cells, 1 and 4 threads). Checked on LOGNORM_CHECK_ROWS rows recomputed:
    an X written by another version differs in the last bits (0.4.20 against 0.4.29's stack: 10.7 % of the values by
    up to 2 ulp) and is recomputed, as is any other X."""
    if (not sp.issparse(X) or not sp.issparse(counts) or X.dtype != np.float32 or X.shape != counts.shape
            or X.nnz != counts.nnz):
        return False
    rows = np.sort(np.random.default_rng(0).choice(X.shape[0], min(X.shape[0], LOGNORM_CHECK_ROWS), replace=False))
    probe = sc.AnnData(X=sp.csr_matrix(counts)[rows])
    _lognorm(probe)
    want, have = sp.csr_matrix(probe.X), sp.csr_matrix(X)[rows]
    want.sort_indices()
    have.sort_indices()
    return (want.dtype == have.dtype and np.array_equal(want.indptr, have.indptr)
            and np.array_equal(want.indices, have.indices) and np.array_equal(want.data.view(np.uint32), have.data.view(np.uint32)))


def _reset_state(ad, counts_layer):
    """Start from raw counts: prior inspection decisions, old resolutions,
    embeddings, graphs and uns do not describe this run. X is the counts again
    unless it already is their log-normalisation (_lognorm_reusable); returns
    whether it was kept."""
    for key in list(ad.obs.columns):
        if key in ("_msp_action", "_msp_verdict") or key.startswith(("inspect_sub", "msp_leiden_r")):
            del ad.obs[key]
    counts = ad.layers[counts_layer]
    # int64 counts double the layer for nothing (a UMI count never nears
    # 2^31); narrow to int32 once here, the one place every input path
    # (merged osp samples, --from-h5ad, zmip lineage subsets) passes
    # through. Float counts are left alone: values would change.
    if np.issubdtype(counts.dtype, np.integer) and counts.dtype.itemsize > 4 and counts.max() <= np.iinfo(np.int32).max:
        counts = ad.layers[counts_layer] = counts.astype(np.int32)
    kept = _lognorm_reusable(ad.X, counts)
    if not kept:
        ad.X = counts.copy()
    for k in list(ad.obsm.keys()):
        del ad.obsm[k]
    for k in list(ad.obsp.keys()):
        del ad.obsp[k]
    ad.uns.clear()
    ad.raw = None  # inputs from before 0.3.6 carried a byte-identical copy of X here
    return kept


MIN_HVG_BATCH_CELLS = int(os.environ.get("MSP_HVG_MIN_BATCH_CELLS", "20"))


@numba.njit(cache=True, parallel=True)
def _add_rows(indptr, indices, values, codes, local, sums):
    """Add CSR rows (indptr from 0) to sums[b, i, gene] = (sum, sum of squares) of their batch b = codes[r] (-1: none)
    and thread class i = local[r] % threads, local[r] being the row's place in its batch: fast_array_utils'
    sparse_mean_var_minor_axis partition and sums, every class's rows in order. Flat unsigned offsets: no
    negative-index fix-ups, 2.0 against 3.8 ns per value on one thread (2026-12-05)."""
    _, threads, n, _ = sums.shape
    flat, two = sums.reshape(sums.size), numba.uint64(2)
    for i in numba.prange(threads):
        for r in range(len(indptr) - 1):
            b = codes[r]
            if b >= 0 and local[r] % threads == i:
                base = (numba.uint64(b) * numba.uint64(threads) + numba.uint64(i)) * numba.uint64(n)
                for j in range(numba.uint64(indptr[r]), numba.uint64(indptr[r + 1])):
                    value = values[j]
                    o = (base + numba.uint64(indices[j])) * two
                    flat[o] += value
                    flat[o + numba.uint64(1)] += value * value


@numba.njit(cache=True, parallel=True)
def _mean_var(sums, cells):
    """sparse_mean_var_minor_axis's last loop, per batch: the classes added in order (before mean_var's correction)."""
    nb, _, n, _ = sums.shape
    means, variances = np.zeros((nb, n)), np.zeros((nb, n))
    for b in range(nb):
        major_len = cells[b]
        for c in numba.prange(n):
            sum = sums[b, :, c, 0].sum()
            means[b, c] = sum / major_len
            variances[b, c] = sums[b, :, c, 1].sum() / major_len - (sum / major_len) ** 2
    return means, variances


HVG_CHUNK_ROWS = 8192


def _hvg_batched(X, batch, n_top_genes):
    """scanpy's highly_variable_genes(flavor="seurat", batch_key=..., inplace=False) frame (by gene position) on log1p
    CSR X and the batch column (categorical; NaN: in no batch), bit for bit (tests/msp/test_hvg_batched.py). scanpy
    subsets and copies the AnnData per batch, filters the genes, copies X twice more and calls fast_array_utils'
    mean_var; here one pass over X in chunks of rows: numpy's expm1 of the chunk's values into one buffer, on the CPUs,
    then _add_rows on numba's threads with mean_var's partition of each batch's rows. X >= 0, so the genes
    filter_genes(min_cells=1) keeps are those of positive mean, and each gene's sums do not depend on the other genes,
    so dropping genes after them changes nothing. Bins, normalisation, the per-batch ranking and the vote are scanpy's
    own code."""
    from types import SimpleNamespace

    from scanpy.preprocessing._highly_variable_genes import _get_disp_stats, _get_mean_bins, _subset_genes

    if not (sp.issparse(X) and X.format == "csr"):  # ponytail: scanpy sums dense X / CSC otherwise (last bits)
        X = sp.csr_matrix(X)
    codes, nb, n, threads = batch.cat.codes.to_numpy(), len(batch.cat.categories), X.shape[1], numba.get_num_threads()
    order = np.argsort(codes, kind="stable")  # each batch's rows in their order, as under scanpy's mask
    local = np.empty_like(order)
    local[order] = np.arange(len(order)) - np.searchsorted(codes[order], codes[order])
    cells = np.bincount(codes[codes >= 0], minlength=nb)
    # ponytail: batches x threads x genes x 2 sums (95 x 8 x 42k: 0.5 GB); per batch alone if memory binds
    sums = np.zeros((nb, threads, n, 2))
    bounds = np.r_[np.arange(0, X.shape[0], HVG_CHUNK_ROWS), X.shape[0]]
    buffer = np.empty(int(np.diff(X.indptr[bounds]).max(initial=0)), X.dtype)  # reused: a new array pays page faults
    with ThreadPoolExecutor(threads) as pool:
        for r0, r1 in zip(bounds[:-1], bounds[1:]):
            a, z = X.indptr[r0], X.indptr[r1]
            step = -(-(z - a) // threads) or 1
            list(pool.map(lambda o: np.expm1(X.data[a + o:min(a + o + step, z)], out=buffer[o:min(o + step, z - a)]),
                          range(0, z - a, step)))
            _add_rows(X.indptr[r0:r1 + 1] - a, X.indices[a:z], buffer, codes[r0:r1], local[r0:r1], sums)
    means, variances = _mean_var(sums, cells)
    del sums
    per = np.zeros((nb, 4, n))  # means, dispersions, dispersions_norm, highly_variable; 0 for genes not expressed
    for b in range(nb):
        mean, var = means[b], variances[b]
        if cells[b] != 1:  # mean_var's correction=1
            var *= cells[b] / (cells[b] - 1)
        expressed = mean > 0
        mean, var = mean[expressed], var[expressed]
        disp = var / mean
        disp[disp == 0] = np.nan
        df = pd.DataFrame({"means": np.log1p(mean), "dispersions": np.log(disp)})
        df["mean_bin"] = _get_mean_bins(df["means"], "seurat", 20)
        disp_stats = _get_disp_stats(df, "seurat")
        norm = ((df["dispersions"] - disp_stats["avg"]) / disp_stats["dev"]).to_numpy()
        top = _subset_genes(SimpleNamespace(n_vars=len(df)), mean=df["means"].to_numpy(), dispersion_norm=norm,
                            cutoff=n_top_genes)  # it reads n_vars alone
        per[b][:, expressed] = df["means"], df["dispersions"], norm, top
    # from here scanpy's _highly_variable_genes_batched: the batches' frames one after the other, grouped by gene
    cols = per.transpose(1, 0, 2).reshape(4, -1)
    df = pd.DataFrame(dict(zip(("means", "dispersions", "dispersions_norm", "highly_variable"), cols)),
                      index=np.tile(np.arange(n), nb))
    df["highly_variable"] = df["highly_variable"].astype(int)
    df = df.groupby(level=0).agg(dict(means="mean", dispersions="mean", dispersions_norm="mean", highly_variable="sum"))
    df["highly_variable_nbatches"] = df["highly_variable"]
    df["highly_variable_intersection"] = df["highly_variable_nbatches"] == nb
    df = df.sort_values(["highly_variable_nbatches", "dispersions_norm"], ascending=False, na_position="last")
    df["highly_variable"] = np.arange(df.shape[0]) < n_top_genes
    return df.sort_index()


def _preprocess(ad, batch_col, n_top_genes, normalized=False):
    """normalize_total(1e4) → log1p → HVG per batch. X stays the full
    log-normalized gene space from here on (HVG/scale work on copies), so
    every DE call reads X directly; no .raw copy is kept (0.3.6 — it was a
    byte-identical duplicate that cost ~28% of every h5ad downstream).

    Batches with fewer than MIN_HVG_BATCH_CELLS cells take no part in the
    per-batch HVG vote (scanpy's seurat flavor cannot rank dispersions on a
    handful of cells and dies with IndexError on an empty array, e.g. a
    lineage subset holding one cell of some sample); they are still
    integrated. With fewer than two eligible batches the vote is global.
    `normalized`: X already is the log-normalised counts (_reset_state kept it)."""
    if normalized:
        log.info("== normalize/log1p: the input's, identical (checked)")
        ad.uns["log1p"] = {"base": None}  # as sc.pp.log1p writes it
    else:
        log.info("== normalize/log1p")
        _lognorm(ad)

    key = batch_col
    eligible = None
    if key is not None:
        sizes = ad.obs[key].value_counts()
        small = sizes.index[sizes < MIN_HVG_BATCH_CELLS]
        if len(small):
            eligible = ~ad.obs[key].isin(small).to_numpy()
            log.info(
                f"== HVG: {len(small)} batch(es) below {MIN_HVG_BATCH_CELLS} cells excluded from the "
                f"per-batch vote ({int((~eligible).sum())} cells): {list(map(str, small[:5]))}"
            )
            if ad.obs.loc[eligible, key].nunique() < 2:
                log.info("== HVG: fewer than two eligible batches — global selection")
                key, eligible = None, None
    log.info(f"== HVG per batch (n_top_genes={n_top_genes})" if key else f"== HVG (n_top_genes={n_top_genes})")
    if key is None:  # scanpy's own columns, order and dtypes (dispersions_norm float32); it copies X once
        slim = sc.AnnData(X=ad.X, obs=pd.DataFrame(index=ad.obs_names), var=pd.DataFrame(index=ad.var_names))
        sc.pp.highly_variable_genes(slim, n_top_genes=n_top_genes, flavor="seurat")
        hv = slim.var
    else:  # scanpy subsets and copies per batch: 18 / 45 batches 25 / 48 s, here 2.4 / 4.1 s on 1 thread (2026-12-05)
        obs = ad.obs[[key]]
        ad.strings_to_categoricals(obs)  # scanpy's batch order: strings natsorted
        batch = obs[key] if eligible is None else obs[key].where(eligible)
        # as on scanpy's view of the eligible cells (remove_categories would sort the categories)
        hv = _hvg_batched(ad.X, batch.cat.remove_unused_categories(), n_top_genes)
        if eligible is None:  # as scanpy inplace: this column order, dispersions_norm float32
            hv = hv[["highly_variable", "means", "dispersions", "dispersions_norm", "highly_variable_nbatches",
                     "highly_variable_intersection"]].astype({"dispersions_norm": np.float32})
    for col in hv.columns:
        ad.var[col] = hv[col].to_numpy()
    ad.uns["hvg"] = {"flavor": "seurat"}


def _cellgraph(ad):
    """The CPU builds the graph through cellgraph (decision 0027) from cellgraph.MIN_CELLS cells; a GPU run keeps
    RAPIDS for it and a smaller one scanpy."""
    return not gpu_requested() and ad.n_obs >= cellgraph.MIN_CELLS


def _embed(ad, batch_col, n_pcs, n_samples, harmony_kwargs):
    """Scaled-HVG PCA, then harmony on the batch key (skipped for a single
    batch). Returns ``(n_comps, harmony_record)``."""
    n_hvg = int(ad.var.highly_variable.sum())
    n_comps = min(n_pcs, n_hvg - 1, ad.n_obs - 1)
    if n_comps < 1:
        raise ValueError(f"not enough variable genes/cells for PCA: {(ad.n_obs, n_hvg)}, n_comps={n_comps}")
    eca_pca = ad.n_obs >= cellgraph.MIN_CELLS  # on a GPU task too (decision 0033); a smaller one on scikit-learn
    log.info(f"== PCA ({n_comps} comps on {n_hvg} HVGs)" + (" [eca-pca]" if eca_pca else ""))
    # float32: neighbours/leiden/plots never use more, and float64 doubles the embedding on disk
    if eca_pca:
        ad.obsm["X_pca"] = cellgraph.pca(ad.X, ad.var.highly_variable.to_numpy(), n_comps)  # X: log-normalised
    else:
        hvg = ad[:, ad.var.highly_variable].copy()
        sc.pp.scale(hvg, max_value=10)
        ad.obsm["X_pca"] = (
            PCA(n_components=n_comps, svd_solver="arpack", random_state=0).fit_transform(hvg.X).astype(np.float32)
        )
        del hvg

    if n_samples < 2:
        # nothing to correct across: one sample / one batch level. The rest of
        # the chain (neighbors, leiden, UMAP, QC tables, agents) runs unchanged
        # on plain PCA so single-sample datasets go through the same steps
        log.info("== harmony skipped: single batch — X_pca_harmony = X_pca")
        Z = np.array(ad.obsm["X_pca"], copy=True)
        harmony_record = "skipped: single batch"
    else:
        # eca-harmony (decision 0028): on the CPU, or on the GPU of a GPU task; the overrides are its own parameters
        from importlib.metadata import version

        gpu = gpu_requested()
        log.info(
            f"== harmony (eca-harmony {version('eca-harmony')}, "
            + ("GPU" if gpu else f"{cellgraph.threads()} thread(s)")
            + (f"), overrides {harmony_kwargs}" if harmony_kwargs else ")"),
        )
        labels = ad.obs[batch_col].astype(str).to_numpy()
        Z, info = (cellgraph.harmony_gpu if gpu else cellgraph.harmony)(ad.obsm["X_pca"], labels, return_info=True, **harmony_kwargs)
        harmony_record = {k: (list(v) if isinstance(v, (list, tuple)) else v) for k, v in harmony_kwargs.items()}
        harmony_record.update(iterations=int(info["iterations"]), converged=bool(info["converged"]))
        log.info(f"== harmony: {info['iterations']} iteration(s), " + ("converged" if info["converged"] else
                 f"NOT converged within {harmony_kwargs.get('max_iterations', cellgraph.HARMONY_MAX_ITERATIONS)}"))
    if Z.shape != (ad.n_obs, n_comps):
        raise ValueError(f"harmony returned shape {Z.shape}, expected ({ad.n_obs}, {n_comps})")
    ad.obsm["X_pca_harmony"] = Z.astype(np.float32)
    return n_comps, harmony_record


def _run_cluster_cellgraph(rep: np.ndarray, n_neighbors: int, resolutions: tuple) -> dict:
    """:func:`_run_cluster` through cellgraph (decision 0027): eca-neighbors' exact search (0035), scanpy's graph and Leiden on
    those neighbours, eca-umap's layout of that graph (0029); the same return structure."""
    g = cellgraph.graph(rep, n_neighbors, resolutions)
    return {
        "obsp": {"distances": g["distances"], "connectivities": g["connectivities"]},
        "uns": {"neighbors": g["neighbors"], **{f"msp_leiden_r{r}": {"params": {"resolution": r, "random_state": 0, "n_iterations": 2}} for r in resolutions}},
        "leiden": {f"msp_leiden_r{r}": g["labels"][float(r)] for r in resolutions},
        "umap": g["umap"],
    }


def _run_cluster(rep: np.ndarray, n_neighbors: int, resolutions: tuple) -> dict:
    """Array-in/array-out: neighbors + leiden at
    every resolution + UMAP on a bare AnnData that carries only the
    embedding, so the whole graph stage can run on any ComputeEndpoint.
    Leiden partitions travel as ``(codes, categories)`` -- a pandas
    Categorical does not survive distributed's pickling -- and every uns
    entry scanpy wrote (neighbors / leiden params / umap params) comes back
    so the caller's object ends up exactly as if scanpy had run on it."""
    import anndata as an

    tmp = an.AnnData(obs=pd.DataFrame(index=pd.RangeIndex(rep.shape[0]).astype(str)), obsm={"X_pca_harmony": rep})
    sc.pp.neighbors(tmp, use_rep="X_pca_harmony", n_neighbors=n_neighbors)
    keys = {r: f"msp_leiden_r{r}" for r in resolutions}
    cellgraph.leiden(tmp, keys)
    leiden = {key: (tmp.obs[key].cat.codes.to_numpy(), list(tmp.obs[key].cat.categories)) for key in keys.values()}
    tmp.obsm["X_umap"] = cellgraph.umap_layout(rep, tmp.obsp["connectivities"])
    return {
        "obsp": {k: tmp.obsp[k] for k in tmp.obsp},
        "uns": {k: tmp.uns[k] for k in tmp.uns},
        "leiden": leiden,
        "umap": tmp.obsm["X_umap"],
    }


def _to_host(x):
    """cupy / cupyx.sparse -> numpy / scipy; anything else unchanged."""
    return x.get() if hasattr(x, "get") and not isinstance(x, dict) else x


def _run_cluster_gpu(rep: np.ndarray, n_neighbors: int, resolutions: tuple) -> dict:
    """GPU counterpart of :func:`_run_cluster` on rapids-singlecell: same
    inputs, same return structure, everything moved back to host arrays
    before it leaves the worker. Leiden uses the same CPU igraph kernel as
    the CPU path; embeddings and therefore clusters can still differ."""
    import anndata as an
    import rapids_singlecell as rsc

    tmp = an.AnnData(
        obs=pd.DataFrame(index=pd.RangeIndex(rep.shape[0]).astype(str)),
        obsm={"X_pca_harmony": np.asarray(rep, dtype=np.float32)},
    )
    rsc.pp.neighbors(tmp, use_rep="X_pca_harmony", n_neighbors=n_neighbors, rng=0)
    keys = {r: f"msp_leiden_r{r}" for r in resolutions}
    cellgraph.leiden(tmp, keys, adjacency=_to_host(tmp.obsp["connectivities"]))
    leiden = {key: (tmp.obs[key].cat.codes.to_numpy(), list(tmp.obs[key].cat.categories)) for key in keys.values()}
    tmp.obsm["X_umap"] = cellgraph.umap_layout(rep, _to_host(tmp.obsp["connectivities"]))  # on the CPU (0029)
    return {
        "obsp": {k: _to_host(tmp.obsp[k]) for k in tmp.obsp},
        "uns": {k: tmp.uns[k] for k in tmp.uns},
        "leiden": leiden,
        "umap": np.asarray(_to_host(tmp.obsm["X_umap"])),
    }


def _cluster(ad, resolutions, n_neighbors):
    """Neighbors on X_pca_harmony, leiden at every resolution, UMAP -- as one
    ComputeEndpoint task. Returns the leiden keys in resolution order."""
    leiden_keys = [f"msp_leiden_r{r}" for r in resolutions]
    gpu = gpu_requested()
    log.info(f"== neighbors (use_rep=X_pca_harmony) / leiden {leiden_keys} / umap (eca-umap)" + (" [gpu]" if gpu else " [cellgraph]" if _cellgraph(ad) else ""))
    with resolve_endpoint() as ep:
        out = ep.submit(
            _run_cluster_gpu if gpu else _run_cluster_cellgraph if _cellgraph(ad) else _run_cluster,
            ad.obsm["X_pca_harmony"],
            n_neighbors,
            tuple(resolutions),
            tier="gpu" if gpu else "cpu",
        ).result()
    for k, v in out["obsp"].items():
        ad.obsp[k] = v
    for k, v in out["uns"].items():
        ad.uns[k] = v
    for key, (codes, cats) in out["leiden"].items():
        ad.obs[key] = pd.Categorical.from_codes(codes, cats)
    ad.obsm["X_umap"] = out["umap"]
    return leiden_keys


def _dissect(ad, leiden_keys, resolutions, outdir):
    """standissect-lite (>=0.2.0): cross the RNA-side leiden with a UMAP-side
    clustering; "subcluster" (c{parent}_{rank}) is its headline per-cell
    identifier — rank 0 is always the largest fragment WITHIN that parent,
    strictly descending. That's exactly the clustering scheme we visualize
    and label, same as the leiden panels: detection only, no grey/colored
    main-vs-minor framing here — msp.inspect judges which cells matter.
    Parent comes from the LOWEST resolution: the product hunts strays
    inside broad clusters — a high-res leiden has already split them."""
    standissect_key = leiden_keys[int(np.argmin(resolutions))]
    log.info(f"== standissect-lite on {standissect_key} (leiden x umap product)")
    from standissect_lite import dissect_partition

    res = dissect_partition(ad, cluster_col=standissect_key, umap_key="X_umap", num_threads=cellgraph.threads(),
                            deterministic=cellgraph.LEIDEN_DETERMINISTIC)
    ad.obs["standissect_product"] = res.labels["subcluster"].astype("category")
    res.fragments.to_csv(os.path.join(outdir, f"fragments_{standissect_key}.csv"), index=False)
    res.overlap.to_csv(os.path.join(outdir, f"overlap_{standissect_key}.csv"))
    return res


def _osp_label_tables(ad, leiden_keys, resolutions, outdir, library_col=None):
    """osp_labels_<key>.csv for the r1.0 and r2.0 clusters: how many cells carry each per-library OSP coarse
    label (spellings differ between libraries), and in how many libraries; evidence for the type agent (#70)."""
    if "_ann_coarse" not in ad.obs:
        return
    res_to_key = dict(zip(resolutions, leiden_keys, strict=True))
    for r in (1.0, 2.0):
        key = res_to_key.get(r)
        if key is None:
            continue
        frame = pd.DataFrame({"cluster": ad.obs[key].astype(str).to_numpy(), "osp_coarse_label": ad.obs["_ann_coarse"].astype(str).to_numpy()})
        if library_col and library_col in ad.obs:
            frame["library"] = ad.obs[library_col].astype(str).to_numpy()
        groups = frame.groupby(["cluster", "osp_coarse_label"], observed=True)
        table = groups.size().rename("n_cells").reset_index()
        if "library" in frame:
            table["n_libraries"] = groups["library"].nunique().to_numpy()
        table.sort_values(["cluster", "n_cells"], ascending=[True, False]).to_csv(os.path.join(outdir, f"osp_labels_{key}.csv"), index=False)


def _evidence(ad, res, leiden_keys, resolutions, outdir, figdir, top_n_de, defer_deg=False, library_col=None):
    """Fragment QC, cell-level outliers, the pre-annotation removal union,
    then PAGA + global/local DEG on the survivors."""
    log.info("== minor-sibling QC")
    msq_df = _minor_sibling_qc(ad, res, outdir)

    log.info("== cell-level doublets (library thresholds) and decontX candidates")
    cell_outliers_df = _cell_level_outliers(ad, leiden_keys, resolutions, outdir, library_col)
    _osp_label_tables(ad, leiden_keys, resolutions, outdir, library_col)

    log.info("== leiden cluster QC violins (per-cluster cutoffs)")
    _leiden_cluster_qc_violins(ad, leiden_keys, resolutions, figdir)

    remove_mask = _build_removal_mask(ad, msq_df, cell_outliers_df, outdir)
    log.info(
        f"== pre-annotation filtering: {int(remove_mask.sum())}/{ad.n_obs} cells "
        "recommend_removal (minor-sibling fragments ∪ cell-level outliers ∪ osp _qc_action=drop)",
    )
    _preannotation_removal_umap(ad, remove_mask, figdir)

    log.info("== cluster annotations (PAGA + global/local DEG)")
    if not defer_deg:
        _cluster_annotations(ad, remove_mask, leiden_keys, resolutions, outdir, top_n_de=top_n_de)
    return remove_mask


def _figures(ad, batch_col, leiden_keys, figdir):
    log.info("== figures")
    save_single_umap(ad, batch_col, os.path.join(figdir, f"umap_{slug(batch_col)}.png"), legend_fontsize=6)
    for color in leiden_keys:  # cluster ids on the clusters, repelled apart
        save_single_umap(ad, color, os.path.join(figdir, f"umap_{slug(color)}.png"), repel=True)
    # inherited per-sample annotation — coarse only (the fine labels are far
    # too many across samples to render legibly)
    if "_ann_coarse" in ad.obs:
        # many near-duplicate labels across samples — needs a much bigger
        # canvas for repel to actually separate them
        save_single_umap(
            ad,
            "_ann_coarse",
            os.path.join(figdir, "umap__ann_coarse.png"),
            repel=True,
            repel_fontsize=7,
            figsize=(14, 14),
        )

    # the product clustering itself: every (parent, umap_cluster) cell as its
    # own category, labeled and repelled just like the leiden panels — no
    # main/minor distinction, standissect-lite only detects, msp.inspect judges
    save_single_umap(
        ad, "standissect_product", os.path.join(figdir, "standissect_product.png"), repel=True, repel_fontsize=7
    )


def _write(ad, batch_col, leiden_keys, n_samples, outdir, complete=True, h5ad=True):
    """integration_summary.csv and, with `h5ad`, integrated.h5ad (tmp + rename), then the
    step is complete. Returns the summary dict."""
    summary = {
        "n_cells": int(ad.n_obs),
        "n_genes": int(ad.n_vars),
        "n_samples": n_samples,
        "batch_col": batch_col,
        **{k: int(ad.obs[k].nunique()) for k in leiden_keys},
    }
    pd.Series(summary).to_csv(os.path.join(outdir, "integration_summary.csv"))

    if h5ad:
        tmp = os.path.join(outdir, "integrated.tmp.h5ad")
        ad.write_h5ad(tmp)  # never in place: tmp + rename
        os.replace(tmp, os.path.join(outdir, "integrated.h5ad"))
        log.info(f"== wrote {os.path.join(outdir, 'integrated.h5ad')}")
    if complete:
        complete_step(outdir, "integrate")
    return summary


def integrate_adata(
    ad,
    batch_col,
    outdir,
    species=None,
    resolutions=(0.3, 1.0, 2.0),
    n_top_genes=2000,
    n_pcs=50,
    n_neighbors=15,
    counts_layer="counts",
    top_n_de=50,
    harmony_kwargs=None,
    inputs=(),
    meta_extra=None,
    defer_deg=False,
    library_col=None,
    write=True,
):
    """The integration core on an in-memory AnnData: X is reset from
    layers[counts_layer] unless it already is their log-normalisation (checked bit
    for bit; any prior embedding on the object is discarded), then normalize → HVG per batch → PCA → harmony → neighbors
    → leiden at each resolution → UMAP → standissect-lite → QC/DEG artifacts
    → integrated.h5ad + figures in outdir. Used by run_multi_sample_pipeline
    on merged osp outputs and by zmip on one lineage subset of annotated.h5ad
    (same artifacts, same report).

    harmony_kwargs: passed straight to eca-harmony (decision 0028; eharmonize, or eharmonize_gpu on a GPU task) on
    top of msp's fixed seed=0 and the task's threads, under its own names: theta (diversity penalty, 2), sigma
    (soft-clustering bandwidth, 0.1), alpha (ridge factor, 0.2), tau (0), num_clusters (min(100, N/30)),
    max_iterations (cellgraph.HARMONY_MAX_ITERATIONS, 100), tolerance (0.01), ... Recorded in uns["msp"]["harmony"]
    with the iterations eca-harmony ran and whether it converged.
    meta_extra: extra keys merged into uns["msp"] (zmip records its lineage).
    library_col: the obs column naming each cell's OSP library (its doublet detection run); the doublet checks compare
    RNA within a cluster and library (#70). None compares within the cluster only.
    write: False leaves integrated.h5ad to the caller (zmip writes a lineage's own, without its counts)."""
    ensure()
    _validate_inputs(ad, batch_col, resolutions, n_top_genes, n_pcs, n_neighbors, counts_layer)
    harmony_kwargs = dict(harmony_kwargs or {})
    os.makedirs(outdir, exist_ok=True)
    begin_step(outdir, "integrate")
    normalized = _reset_state(ad, counts_layer)
    n_samples = ad.obs[batch_col].astype(str).nunique()
    log.info(f"== integrating: {ad.shape}, {n_samples} samples (batch={batch_col!r})")

    _preprocess(ad, batch_col, n_top_genes, normalized)
    n_comps, harmony_record = _embed(ad, batch_col, n_pcs, n_samples, harmony_kwargs)
    leiden_keys = _cluster(ad, resolutions, n_neighbors)
    primary_key = leiden_keys[min(1, len(leiden_keys) - 1)]  # middle resolution
    res = _dissect(ad, leiden_keys, resolutions, outdir)

    figdir = os.path.join(outdir, "figures")
    os.makedirs(figdir, exist_ok=True)
    remove_mask = _evidence(ad, res, leiden_keys, resolutions, outdir, figdir, top_n_de, defer_deg, library_col)
    if defer_deg:
        from .deg import prepare_deg, save_deg_input
        import json
        eligible = ad[~remove_mask]
        keys = [k for k, r in zip(leiden_keys, resolutions, strict=True) if r in (1.0, 2.0)]
        labels = {k: (eligible.obs[k].cat.codes.to_numpy(), list(eligible.obs[k].cat.categories)) for k in keys}
        deg_data, plan = prepare_deg(eligible.X, list(ad.var_names), labels,
            dict(ad.uns.get("log1p", {})), eligible.obsm["X_pca_harmony"], keys, gpu=gpu_requested())
        deg_data.obs_names = eligible.obs_names.copy()
        save_deg_input(deg_data, os.path.join(outdir, "deg_input"))
        with open(os.path.join(outdir, "deg_plan.json"), "w") as stream:
            json.dump({**plan, "keys": keys, "top_n_de": top_n_de}, stream)

    ad.uns["msp"] = {
        "batch_col": batch_col,
        "species": species or "",
        "inputs": [str(p) for p in inputs],
        "resolutions": list(resolutions),
        "n_top_genes": n_top_genes,
        "n_pcs_requested": n_pcs,
        "n_pcs": n_comps,
        "n_neighbors": n_neighbors,
        # the overrides given to eca-harmony (none: its defaults, theta 2, sigma 0.1, alpha 0.2, num_clusters
        # min(100, N/30), but up to cellgraph.HARMONY_MAX_ITERATIONS iterations), the iterations it ran and whether
        # it converged; or "skipped: single batch"
        "harmony": harmony_record,
        "n_batches": int(n_samples),
        **(meta_extra or {}),
    }

    _figures(ad, batch_col, leiden_keys, figdir)

    log.info("== QC figures/tables")
    _qc_outputs(ad, batch_col, primary_key, outdir, figdir, leiden_keys, resolutions)

    log.info("== fractal marker heatmap")
    _fractal_marker_heatmap(ad, res, outdir, figdir)

    summary = _write(ad, batch_col, leiden_keys, n_samples, outdir, complete=not defer_deg, h5ad=write)
    return ad, summary
