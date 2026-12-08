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


def test_partition_reads_only_its_rows_and_writes_what_a_whole_read_wrote(tmp_path):
    """Per-sample partition (organized.h5ad: X an empty placeholder, the counts in a layer): the file without its
    matrices, subset by anndata, plus each matrix's rows, writes the subset.h5ad a whole read and subset wrote (owner
    2026-12-08; obs categories a sample does not use, uns colours of a column, string and numeric obs)."""
    import h5py

    from ecarsi.stages.h5ad import without_matrices

    rng = np.random.default_rng(5)
    counts = sp.random(200, 30, density=0.3, format="csr", random_state=6, dtype=np.float64)
    counts.data = np.ceil(counts.data * 9)
    counts = counts.astype(np.int32)
    sample = np.array(["s1", "s2", "s3"])[rng.integers(0, 3, 200)]
    obs = pd.DataFrame({"sample": pd.Categorical(sample), "kind": pd.Categorical(rng.choice(["a", "b", "c"], 200)),
                        "source_cell_id": [f"x{i}" for i in range(200)], "total": rng.random(200)},
                       index=[f"c{i}" for i in range(200)])
    full = an.AnnData(sp.csr_matrix((200, 30), dtype=np.float32), obs=obs,
                      var=pd.DataFrame({"symbol": [f"G{i}" for i in range(30)]}, index=[f"g{i}" for i in range(30)]),
                      uns={"kind_colors": np.array(["#111111", "#222222", "#333333"]), "note": "placeholder"})
    full.layers["counts"] = counts
    path = tmp_path / "organized.h5ad"
    full.write_h5ad(path)

    bare, layers, has_x = without_matrices(path)
    assert layers == ["counts"] and has_x
    whole = an.read_h5ad(path)
    for s in ("s1", "s3"):
        ids = whole.obs_names[whole.obs["sample"] == s]
        old = whole[ids].copy()
        new = bare[ids].copy()
        new.X = rows(path, "X", ids)
        new.layers["counts"] = rows(path, "layers/counts", ids)
        old.write_h5ad(tmp_path / "old.h5ad")
        new.write_h5ad(tmp_path / "new.h5ad")
        with h5py.File(tmp_path / "old.h5ad") as a, h5py.File(tmp_path / "new.h5ad") as b:
            names = []
            a.visit(names.append)
            other = []
            b.visit(other.append)
            assert names == other
            for k in names:
                if isinstance(a[k], h5py.Dataset):
                    assert a[k].dtype == b[k].dtype and np.array_equal(a[k][()], b[k][()]), k
