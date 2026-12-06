"""ecarsi.stages.h5ad.rows: a lineage's rows of X or counts straight from the cross-sample file (owner 2026-12-05)."""

import anndata as an
import numpy as np
import pandas as pd
import pytest
import scipy.sparse as sp

from ecarsi.stages.h5ad import rows


@pytest.fixture
def h5ad(tmp_path):
    rng = np.random.default_rng(3)
    counts = sp.random(
        300, 40, density=0.2, format="csr", random_state=4, dtype=np.float64
    )
    counts.data = np.ceil(counts.data * 9).astype(np.int32)
    counts = counts.astype(np.int32)
    counts[17] = 0  # an empty row
    counts.eliminate_zeros()
    data = an.AnnData(
        sp.csr_matrix(np.log1p(counts.astype(np.float32))),
        obs=pd.DataFrame(index=[f"cell-{i}" for i in range(300)]),
    )
    data.layers["counts"] = counts
    data.layers["dense"] = counts.toarray()
    path = tmp_path / "annotated.h5ad"
    data.write_h5ad(path)
    names = list(data.obs_names[rng.permutation(300)[:120]]) + ["cell-17"]
    return path, data, names


@pytest.mark.parametrize("chunk", [1, 7, 1 << 24])
def test_rows_equal_the_files_rows_in_the_order_asked(h5ad, chunk):
    path, data, names = h5ad
    for key, matrix in (("X", data.X), ("layers/counts", data.layers["counts"])):
        got = rows(path, key, names, chunk=chunk)
        want = matrix[data.obs_names.get_indexer(names)]
        assert (
            sp.issparse(got) and got.dtype == matrix.dtype and got.shape == want.shape
        )
        assert (got != want).nnz == 0
        assert (
            rows(
                path, key, sorted(names, key=data.obs_names.get_loc), chunk=chunk
            ).shape
            == want.shape
        )


def test_rows_of_a_dense_matrix_and_unknown_cells(h5ad):
    path, data, names = h5ad
    assert np.array_equal(
        rows(path, "layers/dense", names),
        data.layers["dense"][data.obs_names.get_indexer(names)],
    )
    with pytest.raises(ValueError, match="1 cells not in the file"):
        rows(path, "X", names + ["nobody"])
