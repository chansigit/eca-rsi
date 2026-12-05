"""msp keeps an input X that already is the log-normalised counts (owner 2026-12-05) and recomputes any other."""
import anndata as ad
import numpy as np
import scipy.sparse as sp

import msp.integrate.pipeline as pl


def _counts(n=600, genes=80, seed=0):
    rng = np.random.default_rng(seed)
    c = sp.random(n, genes, density=0.25, format="csr", random_state=seed, data_rvs=lambda k: rng.integers(1, 30, k))
    return c.astype(np.int32)


def _lognormed(counts):
    a = ad.AnnData(X=counts.copy())
    pl._lognorm(a)
    return sp.csr_matrix(a.X)


def _bits(x, y):
    x, y = sp.csr_matrix(x), sp.csr_matrix(y)
    return (x.dtype == y.dtype and np.array_equal(x.indptr, y.indptr) and np.array_equal(x.indices, y.indices)
            and np.array_equal(x.data.view(np.uint32), y.data.view(np.uint32)))


def test_a_lognormalised_x_is_kept_and_equals_the_recomputation():
    counts = _counts()
    a = ad.AnnData(X=_lognormed(counts), layers={"counts": counts.copy()})
    assert pl._reset_state(a, "counts") is True
    b = ad.AnnData(X=counts.copy(), layers={"counts": counts.copy()})
    assert pl._reset_state(b, "counts") is False
    pl._lognorm(b)
    assert _bits(a.X, b.X)


def test_a_subset_or_merge_keeps_its_bits():
    counts = _counts(900)
    whole = _lognormed(counts)
    rows = np.arange(0, 900, 3)
    assert _bits(_lognormed(counts[rows]), whole[rows])
    a = ad.AnnData(X=whole[rows], layers={"counts": counts[rows]})
    assert pl._reset_state(a, "counts") is True


def test_anything_else_is_recomputed():
    counts = _counts()
    off = _lognormed(counts)
    off.data = np.nextafter(off.data, np.float32(np.inf))  # another version's last bits
    for x in (off, counts.astype(np.float32), _lognormed(counts).toarray(), None):
        a = ad.AnnData(X=x, layers={"counts": counts.copy()}) if x is not None else ad.AnnData(
            obs={"_": np.zeros(counts.shape[0])}, layers={"counts": counts.copy()})
        assert pl._reset_state(a, "counts") is False
        assert _bits(a.X, counts)
