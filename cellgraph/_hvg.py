"""Seurat-flavour highly variable genes, scanpy's bit for bit, in one pass over X (cellgraph.hvg). Imported on first
use: numba's import stays out of `import cellgraph`."""

from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import numba
import numpy as np
import pandas as pd
import scipy.sparse as sp

CHUNK_ROWS = 8192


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


def _stats(X, codes, nb):
    """Per batch: the mean and variance (correction=1) of expm1(X) per gene, as fast_array_utils' mean_var gives them
    on scanpy's copy of the batch's rows, and the batch's cell count. One pass over X in chunks of rows: numpy's expm1
    of the chunk's values into one buffer, on the CPUs, then _add_rows on numba's threads with mean_var's partition of
    each batch's rows."""
    n, threads = X.shape[1], numba.get_num_threads()
    order = np.argsort(codes, kind="stable")  # each batch's rows in their order, as under scanpy's mask
    local = np.empty_like(order)
    local[order] = np.arange(len(order)) - np.searchsorted(codes[order], codes[order])
    cells = np.bincount(codes[codes >= 0], minlength=nb)
    # ponytail: batches x threads x genes x 2 sums (95 x 8 x 42k: 0.5 GB); per batch alone if memory binds
    sums = np.zeros((nb, threads, n, 2))
    bounds = np.r_[np.arange(0, X.shape[0], CHUNK_ROWS), X.shape[0]]
    buffer = np.empty(int(np.diff(X.indptr[bounds]).max(initial=0)), X.dtype)  # reused: a new array pays page faults
    with ThreadPoolExecutor(threads) as pool:
        for r0, r1 in zip(bounds[:-1], bounds[1:]):
            a, z = X.indptr[r0], X.indptr[r1]
            step = -(-(z - a) // threads) or 1
            list(pool.map(lambda o: np.expm1(X.data[a + o:min(a + o + step, z)], out=buffer[o:min(o + step, z - a)]),
                          range(0, z - a, step)))
            _add_rows(X.indptr[r0:r1 + 1] - a, X.indices[a:z], buffer, codes[r0:r1], local[r0:r1], sums)
    means, variances = _mean_var(sums, cells)
    for b in range(nb):
        if cells[b] != 1:  # mean_var's correction=1
            variances[b] *= cells[b] / (cells[b] - 1)
    return means, variances, cells


def _ranked(mean, var, n_top_genes):
    """scanpy's _highly_variable_genes_single_batch from its mean and variance on: dispersions, bins, normalisation,
    the n_top_genes cut (its own functions)."""
    from scanpy.preprocessing._highly_variable_genes import _get_disp_stats, _get_mean_bins, _subset_genes

    mean[mean == 0] = 1e-12
    dispersion = var / mean
    dispersion[dispersion == 0] = np.nan
    dispersion, mean = np.log(dispersion), np.log1p(mean)
    df = pd.DataFrame({"means": mean, "dispersions": dispersion})
    df["mean_bin"] = _get_mean_bins(df["means"], "seurat", 20)
    disp_stats = _get_disp_stats(df, "seurat")
    df["dispersions_norm"] = (df["dispersions"] - disp_stats["avg"]) / disp_stats["dev"]
    df["highly_variable"] = _subset_genes(SimpleNamespace(n_vars=len(df)), mean=mean,  # it reads n_vars alone
                                          dispersion_norm=df["dispersions_norm"].to_numpy(), cutoff=n_top_genes)
    return df


def hvg(X, n_top_genes, batch=None):
    """See cellgraph.hvg. X >= 0, so the genes filter_genes(min_cells=1) keeps in a batch are those of positive mean,
    and each gene's sums do not depend on the other genes, so dropping genes after them changes nothing."""
    if not (sp.issparse(X) and X.format == "csr"):  # ponytail: scanpy sums dense X / CSC otherwise (last bits)
        X = sp.csr_matrix(X)
    if batch is None:  # scanpy keeps the genes no cell expresses (mean 1e-12) in the bins
        means, variances, _ = _stats(X, np.zeros(X.shape[0], np.int8), 1)
        return _ranked(means[0], variances[0], n_top_genes)
    nb, n = len(batch.cat.categories), X.shape[1]
    means, variances, _ = _stats(X, batch.cat.codes.to_numpy(), nb)
    per = np.zeros((nb, 4, n))  # means, dispersions, dispersions_norm, highly_variable; 0 for genes not expressed
    for b in range(nb):
        expressed = means[b] > 0  # the batch's frame on its expressed genes, the rest 0 (scanpy's missing_hvg)
        df = _ranked(means[b][expressed], variances[b][expressed], n_top_genes)
        per[b][:, expressed] = df["means"], df["dispersions"], df["dispersions_norm"], df["highly_variable"]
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
