"""Cross-sample's and zoom-in's DEG on eca-deg (msp.integrate.deg.compute_deg, decision 0031): scanpy's Wilcoxon
tables (its default, no tie correction) for every gene, where values differ by more than eca-deg's 0.01 levels (log1p
of whole counts here, so the ranks are the same). The log fold changes are of the means of those levels: within 0.01
of scanpy's here (PBMC68k: 1.1e-2 at most, 1e-3 where both means exceed 0.01)."""

import anndata as an
import numpy as np
import pandas as pd
import scanpy as sc
from scipy import sparse

from msp.integrate.deg import compute_deg

COLUMNS = ["scores", "pvals", "pvals_adj", "pct1", "pct2"]


def data():
    rng = np.random.default_rng(0)
    counts = rng.poisson(0.3, (300, 60)).astype(np.float32)
    counts[:, :10] = 0  # expressed by no cell
    counts[:100, 10] = rng.poisson(3, 100) + 1  # on in a only: the strongest marker
    counts[100:, 10] = 0
    counts[:200, 14] = 0  # expressed in c only
    obs = pd.DataFrame({"k": pd.Categorical(np.repeat(["a", "b", "c"], 100))}, index=[str(i) for i in range(300)])
    var = pd.DataFrame(index=[f"g{i}" for i in range(60)])
    return an.AnnData(X=sparse.csr_matrix(np.log1p(counts)), obs=obs, var=var, uns={"log1p": {}})


def scanpy_table(ad, **kwargs):
    work = ad.copy()
    sc.tl.rank_genes_groups(work, "k", method="wilcoxon", use_raw=False, pts=True, **kwargs)
    group = kwargs["groups"][0] if "reference" in kwargs else None
    df = sc.get.rank_genes_groups_df(work, group=group)
    if group is not None:
        df.insert(0, "group", group)
    return df.rename(columns={"pct_nz_group": "pct1", "pct_nz_reference": "pct2"})


def same(new, old):
    assert len(new) == len(old) == 60 * new["group"].nunique(), "every gene is tested"
    both = new.merge(old, on=["group", "names"], suffixes=("", "_scanpy"))
    assert len(both) == len(new)
    for column in COLUMNS:
        np.testing.assert_allclose(both[column], both[column + "_scanpy"], rtol=1e-4, atol=1e-6, err_msg=column)
    np.testing.assert_allclose(both["logfoldchanges"], both["logfoldchanges_scanpy"], atol=0.01)
    for _, rows in new.groupby("group"):
        assert (np.diff(rows["scores"].to_numpy()) <= 0).all(), "by score, highest first"


def test_global_and_local_tables_are_scanpys_and_the_input_is_not_changed():
    ad = data()
    before = ad.X.copy()
    item = {"key": "k", "cats": ["a", "b", "c"], "valid": ["a", "b", "c"], "top3": {"a": ["b"], "b": ["a", "c"], "c": []}}
    frames = compute_deg(ad, [item])[0]
    same(frames[None], scanpy_table(ad, groups=["a", "b", "c"]))
    same(frames["a"].drop(columns="neighbors"), scanpy_table(ad[ad.obs["k"].isin(["a", "b"])], groups=["a"], reference="rest"))
    same(frames["b"].drop(columns="neighbors"), scanpy_table(ad, groups=["b"], reference="rest"))
    assert frames["c"] is None, "no neighbours, no local view"
    assert set(frames["a"]["neighbors"]) == {"b"} and set(frames["b"]["neighbors"]) == {"a|c"}
    assert frames[None].query("group == 'a'").iloc[0]["names"] == "g10"
    assert (ad.X != before).nnz == 0


def test_top_n_is_the_head_of_each_table_and_small_clusters_get_no_local_view():
    ad = data()
    item = {"key": "k", "cats": ["a", "b", "c"], "valid": ["a", "b"], "top3": {"a": ["b"], "b": ["a"], "c": ["a"]}}
    full, top = compute_deg(ad, [item])[0], compute_deg(ad, [item], top_n=5)[0]
    assert set(full[None]["group"]) == {"a", "b"}
    pd.testing.assert_frame_equal(top[None], full[None].groupby("group", sort=False).head(5).reset_index(drop=True))
    pd.testing.assert_frame_equal(top["a"], full["a"].head(5))
    small = ad[:205].copy()  # c keeps 5 cells
    assert compute_deg(small, [item])[0]["c"] is None, "under MIN_DE_GROUP_SIZE cells"


def test_resolutions_in_one_call_are_each_alone():
    """compute_deg takes a stage's resolutions together (one eca-deg call): each item's tables are the ones it gets
    alone, a cluster's global and local tables apart though both are its group."""
    ad = data()
    ad.obs["k2"] = pd.Categorical(np.repeat(["x", "y", "z", "w"], 75))
    one = {"key": "k", "cats": ["a", "b", "c"], "valid": ["a", "b", "c"], "top3": {"a": ["b"], "b": ["a", "c"], "c": []}}
    two = {"key": "k2", "cats": ["x", "y", "z", "w"], "valid": ["x", "y", "w"], "top3": {"x": ["y"], "y": [], "z": ["w"], "w": ["z", "x"]}}
    both = compute_deg(ad, [one, two], top_n=7)
    for item, frames in zip([one, two], both, strict=True):
        alone = compute_deg(ad, [item], top_n=7)[0]
        assert frames.keys() == alone.keys()
        for c, frame in alone.items():
            assert (frame is None) == (frames[c] is None), c
            if frame is not None:
                pd.testing.assert_frame_equal(frames[c], frame)
    assert set(both[0]["a"]["group"]) == {"a"} and len(both[0]["a"]) == 7 and len(both[0][None]) == 21
