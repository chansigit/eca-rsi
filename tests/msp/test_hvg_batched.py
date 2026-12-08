"""msp's seurat HVG (cellgraph.hvg, per batch or global) gives scanpy's var bit for bit: columns, order, dtypes,
values."""

import anndata as ad
import numba
import numpy as np
import pandas as pd
import pytest
import scanpy as sc
import scipy.sparse as sp

import cellgraph._hvg
from msp.integrate import pipeline


def _adata(sizes, labels, n_genes=400, seed=0, categories=None, dense=False):
    rng = np.random.default_rng(seed)
    batch = np.repeat(labels, sizes)
    rng.shuffle(batch)  # batches interleaved, not one block each
    X = rng.poisson(rng.gamma(0.3, 2.0, size=n_genes), size=(len(batch), n_genes)).astype(np.float32)
    X[:, :20] = 0  # genes no cell expresses
    for i, label in enumerate(labels):  # genes only some batches express
        X[batch != label, 20 + i] = 0
    X[:, 60:80] = X[:, 40:60]  # identical genes: tied dispersions
    X = sp.csr_matrix(X)
    X.data[X.indices == 30] = 0  # stored zeros: a gene with entries and no expressing cell
    obs = pd.DataFrame({"sample": pd.Categorical(batch, categories=categories) if categories else batch},
                       index=[f"c{i}" for i in range(len(batch))])
    return ad.AnnData(X.toarray() if dense else X, obs=obs, var=pd.DataFrame(index=[f"g{i}" for i in range(n_genes)]))


def _scanpy(a, key, n_top_genes):
    """_preprocess's HVG before (adfe06f): scanpy itself."""
    sc.pp.normalize_total(a, target_sum=1e4)
    sc.pp.log1p(a)
    eligible = None
    if key is not None:
        sizes = a.obs[key].value_counts()
        small = sizes.index[sizes < pipeline.MIN_HVG_BATCH_CELLS]
        if len(small):
            eligible = ~a.obs[key].isin(small).to_numpy()
            if a.obs.loc[eligible, key].nunique() < 2:
                key, eligible = None, None
    slim = sc.AnnData(X=a.X, obs=a.obs[[key]] if key else pd.DataFrame(index=a.obs_names),
                      var=pd.DataFrame(index=a.var_names))
    if eligible is None:
        sc.pp.highly_variable_genes(slim, n_top_genes=n_top_genes, flavor="seurat", batch_key=key)
        hv = slim.var
    else:
        hv = sc.pp.highly_variable_genes(slim[eligible], n_top_genes=n_top_genes, flavor="seurat", batch_key=key,
                                         inplace=False)
    for col in hv.columns:
        a.var[col] = hv[col].to_numpy()


CASES = {  # sizes, labels, category order (None: strings, which scanpy natsorts)
    "all batches vote": ([30, 47, 120, 200, 90], ["s10", "s2", "s1", "b", "a"], None),
    "one batch below the minimum": ([5, 47, 120, 200], ["s10", "s2", "s1", "b"], None),
    "categories in their own order, one unused": ([60, 25, 140], ["z", "a", "m"], ["z", "unused", "a", "m"]),
    "one batch": ([150], ["s1"], None),
    "one eligible batch: global": ([3, 200], ["s1", "s2"], None),
}


@pytest.mark.parametrize("n_top_genes", [50, 330])  # 330: more than some batches express
@pytest.mark.parametrize("case", CASES)
def test_same_var_as_scanpy(case, n_top_genes):
    sizes, labels, categories = CASES[case]
    ours, ref = _adata(sizes, labels, categories=categories), _adata(sizes, labels, categories=categories)
    pipeline._preprocess(ours, "sample", n_top_genes)
    _scanpy(ref, "sample", n_top_genes)
    pd.testing.assert_frame_equal(ours.var, ref.var, check_exact=True)
    assert "highly_variable_nbatches" in ours.var or case == "one eligible batch: global"


@pytest.mark.parametrize("threads", [1, 3])  # numba's threads: the partition of each batch's rows
def test_thread_counts(threads, monkeypatch):
    if threads > numba.config.NUMBA_NUM_THREADS:
        pytest.skip(f"numba has {numba.config.NUMBA_NUM_THREADS} threads")
    monkeypatch.setattr(cellgraph._hvg, "CHUNK_ROWS", 37)  # chunks across batches, values not a multiple of threads
    before = numba.get_num_threads()
    numba.set_num_threads(threads)
    try:
        test_same_var_as_scanpy("all batches vote", 50)
        test_same_var_as_scanpy("one batch below the minimum", 330)
        test_same_var_as_scanpy("one eligible batch: global", 50)
        test_no_batch_is_scanpy_global()
    finally:
        numba.set_num_threads(before)


def test_dense_x_as_csr():
    ours, ref = (_adata([5, 47, 120, 200], ["s10", "s2", "s1", "b"], dense=dense) for dense in (True, False))
    pipeline._preprocess(ours, "sample", 50)
    _scanpy(ref, "sample", 50)
    pd.testing.assert_frame_equal(ours.var, ref.var, check_exact=True)


def test_no_batch_is_scanpy_global():
    ours, ref = _adata([80, 90], ["a", "b"]), _adata([80, 90], ["a", "b"])
    pipeline._preprocess(ours, None, 60)
    _scanpy(ref, None, 60)
    pd.testing.assert_frame_equal(ours.var, ref.var, check_exact=True)
