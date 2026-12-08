import importlib
from types import SimpleNamespace

import anndata as ad
import numpy as np
import pandas as pd
import pytest
import scipy.sparse as sp

from osp import qc
from osp._decontx.decontx import decontx
from osp.cluster import run_one_sample_pipeline
from osp.qc import (
    _log_bins,
    _remove_stale_sample_qc_outputs,
    _safe_expm1,
    assert_single_sample,
    qc_one_sample,
)


def test_single_sample_contract_rejects_empty_missing_and_multiple_samples():
    with pytest.raises(ValueError, match="0 cells"):
        assert_single_sample(ad.AnnData(np.empty((0, 2))))

    missing = ad.AnnData(np.ones((2, 2)), obs=pd.DataFrame({"sample": ["A", None]}))
    with pytest.raises(ValueError, match="missing"):
        assert_single_sample(missing)

    multiple = ad.AnnData(np.ones((2, 2)), obs=pd.DataFrame({"sample": ["A", "B"]}))
    with pytest.raises(ValueError, match="single sample"):
        assert_single_sample(multiple)


def test_qc_supports_panels_with_fewer_than_twenty_genes():
    data = ad.AnnData(
        np.array([[2, 0, 1], [0, 3, 1], [1, 1, 1]], dtype=float),
        obs=pd.DataFrame({"sample": ["A", "A", "A"]}),
        var=pd.DataFrame(index=["G1", "G2", "G3"]),
    )
    result, summary = qc_one_sample(
        data,
        run_scrublet=False,
        run_decontx=False,
        run_dissociation_score=False,
        make_plots=False,
    )
    assert "pct_counts_in_top_20_genes" in result.obs
    assert "median_pct_top20" in summary


def test_qc_rejects_non_finite_thresholds_and_counts():
    data = ad.AnnData(np.ones((3, 3)), obs=pd.DataFrame({"sample": ["A"] * 3}))
    with pytest.raises(ValueError, match="invalid: nmads"):
        qc_one_sample(data, nmads=float("nan"), make_plots=False)

    data.X[0, 0] = -1
    with pytest.raises(ValueError, match="finite, non-negative"):
        qc_one_sample(data, run_scrublet=False, run_decontx=False, make_plots=False)


def test_qc_runs_decontx_on_the_coarse_clusters_with_seed_0(monkeypatch):
    data = ad.AnnData(
        np.array([[2, 0, 1], [1, 1, 1], [0, 2, 1], [1, 0, 2]], dtype=float),
        obs=pd.DataFrame({"sample": ["A"] * 4}),
        var=pd.DataFrame(index=["G1", "G2", "G3"]),
    )

    def fake_decontx(input_data, **kwargs):
        assert kwargs["seed"] == 0 and kwargs["verbose"] is False and list(kwargs["z"]) == [0, 0, 1, 1]
        return SimpleNamespace(
            contamination=np.full(input_data.n_obs, 0.1),
            z=np.asarray(kwargs["z"]),
            decontx_counts=sp.csc_matrix(input_data.X.T),
        )

    monkeypatch.setattr("osp._decontx.decontx", fake_decontx)
    monkeypatch.setattr(qc, "_coarse_clusters_for_decontx", lambda ad: np.array([0, 0, 1, 1]))
    result, summary = qc_one_sample(data, run_scrublet=False, run_dissociation_score=False, make_plots=False)
    assert summary["decontx_z_source"] == "leiden_fallback"
    assert summary["decontx_degenerate"] is False
    assert np.allclose(result.obs["decontX_contamination"], 0.1)


def test_qc_summary_flags_a_degenerate_decontx_fit(monkeypatch):
    data = ad.AnnData(
        np.array([[2, 0, 1], [1, 1, 1], [0, 2, 1], [1, 0, 2]], dtype=float),
        obs=pd.DataFrame({"sample": ["A"] * 4}),
        var=pd.DataFrame(index=["G1", "G2", "G3"]),
    )

    def pinned_decontx(input_data, **kwargs):
        return SimpleNamespace(
            contamination=np.full(input_data.n_obs, 0.99),
            z=np.asarray(kwargs["z"]),
            decontx_counts=sp.csc_matrix(input_data.X.T * 0.01),
        )

    monkeypatch.setattr("osp._decontx.decontx", pinned_decontx)
    monkeypatch.setattr(qc, "_coarse_clusters_for_decontx", lambda ad: np.array([0, 0, 1, 1]))
    result, summary = qc_one_sample(data, run_scrublet=False, run_dissociation_score=False, make_plots=False)
    assert result.uns["osp_decontx_degenerate"] is True
    assert summary["decontx_degenerate"] is True


def test_log_bins_are_finite_and_increasing_for_zero_counts():
    bins = _log_bins(np.zeros(4))
    assert np.isfinite(bins).all()
    assert (np.diff(bins) > 0).all()
    assert _safe_expm1(1e9) is None


def test_qc_rerun_removes_only_same_sample_generated_files(tmp_path):
    for name in (
        "A_qc_total_counts.png",
        "A_qc_overview.json",
        "A_decontx_top_genes.csv",
        "B_qc_total_counts.png",
        "keep.txt",
    ):
        (tmp_path / name).touch()
    _remove_stale_sample_qc_outputs(tmp_path, "A")
    assert not list(tmp_path.glob("A_*"))
    assert (tmp_path / "B_qc_total_counts.png").exists()
    assert (tmp_path / "keep.txt").exists()


def test_decontx_rejects_invalid_per_cell_vectors_before_fitting():
    counts = np.array([[2, 1, 0], [0, 1, 3]], dtype=float)
    z = np.array([0, 0, 1])

    with pytest.raises(ValueError, match=r"batch.*one label per cell"):
        decontx(counts, z=z, batch=["A", "A"])
    with pytest.raises(ValueError, match="missing"):
        decontx(counts, z=[0, None, 1])
    with pytest.raises(ValueError, match="negative"):
        decontx(np.array([[1, -1], [2, 3]]), z=[0, 1])
    with pytest.raises(ValueError, match="zero total counts"):
        decontx(np.array([[1, 0], [2, 0]]), z=[0, 1])


def test_decontx_valid_small_input_retains_shape():
    counts = np.array([[4, 3, 0, 0], [0, 1, 3, 4], [1, 1, 1, 1]], dtype=float)
    result = decontx(
        counts,
        z=[0, 0, 1, 1],
        max_iter=2,
        estimate_delta=False,
        seed=4,
    )
    assert result.contamination.shape == (4,)
    assert result.decontx_counts.shape == counts.shape
    assert np.isfinite(result.contamination).all()


def test_decontx_rejects_non_finite_numerical_results(monkeypatch):
    module = importlib.import_module("osp._decontx.decontx")

    def bad_em(counts, counts_colsums, theta, eta, phi, z, **kwargs):
        return {
            "phi": phi,
            "eta": eta,
            "theta": np.full_like(theta, np.nan),
            "delta": np.array([10.0, 10.0]),
            "contamination": np.full_like(theta, np.nan),
        }

    monkeypatch.setattr(module, "decontx_em", bad_em)
    counts = np.array([[4, 3, 0, 0], [0, 1, 3, 4], [1, 1, 1, 1]], dtype=float)
    with pytest.raises(FloatingPointError, match="numerical fit failed"):
        module.decontx(
            counts,
            z=[0, 0, 1, 1],
            max_iter=1,
            estimate_delta=False,
        )


def test_failed_pipeline_rerun_invalidates_old_completion_markers(tmp_path):
    (tmp_path / "report.html").touch()
    (tmp_path / "annotation_proposal.json").touch()
    data = ad.AnnData(
        np.ones((2, 3)),
        obs=pd.DataFrame({"sample": ["A", "A"]}),
        var=pd.DataFrame(index=["G1", "G2", "G3"]),
    )
    with pytest.raises(ValueError, match="at least 3"):
        run_one_sample_pipeline(
            data,
            sample_label="A",
            outdir=tmp_path,
            qc_kwargs={
                "run_scrublet": False,
                "run_decontx": False,
                "run_dissociation_score": False,
                "make_plots": False,
                "hard_min_genes": 0,
                "hard_min_counts": 0,
            },
        )
    assert not (tmp_path / "report.html").exists()
    assert not (tmp_path / "annotation_proposal.json").exists()
    assert (tmp_path / "qc_summary.csv").exists()


def _fake_scrublet(threshold, sim=None):
    """cellgraph.scrublet's result (osp runs Scrublet through it, decision 0027)."""
    def run(counts, **kwargs):
        score = np.linspace(0.0, 0.6, counts.shape[0])
        record = {} if threshold is None else {"threshold": threshold}
        if sim is not None:
            record["doublet_scores_sim"] = np.asarray(sim)
        return {"doublet_score": score, "predicted_doublet": score > threshold if threshold is not None else np.zeros(len(score), bool),
                "uns": record}

    return run


@pytest.mark.parametrize("threshold", [0.5, None])
def test_qc_summary_reports_scrublet_threshold_and_score_distribution(monkeypatch, threshold):
    monkeypatch.setattr("cellgraph.scrublet", _fake_scrublet(threshold))
    monkeypatch.setattr(qc, "MIN_CELLS_FOR_SCRUBLET", 0)  # below-threshold gate is covered separately
    data = ad.AnnData(
        np.ones((5, 3)),
        obs=pd.DataFrame({"sample": ["A"] * 5}),
        var=pd.DataFrame(index=["G1", "G2", "G3"]),
    )
    _, summary = qc_one_sample(data, run_decontx=False, run_dissociation_score=False, make_plots=False)
    assert summary["doublet_method"] == "scrublet" and summary["scrublet_threshold"] == threshold
    assert summary["n_doublet"] == (1 if threshold else 0)
    assert summary["doublets_called"] is bool(threshold) and summary["scrublet_sim_above_threshold"] is None
    assert summary["median_doublet_score"] == pytest.approx(0.3)
    assert summary["p99_doublet_score"] == pytest.approx(0.6, abs=0.03)
    assert summary["pct_doublet_score_above_0.25"] == pytest.approx(60.0)


def test_qc_skips_scrublet_below_min_cells(monkeypatch):
    calls = []
    monkeypatch.setattr("cellgraph.scrublet", lambda *a, **k: calls.append(1))
    data = ad.AnnData(
        np.ones((5, 3)),
        obs=pd.DataFrame({"sample": ["A"] * 5}),
        var=pd.DataFrame(index=["G1", "G2", "G3"]),
    )
    _, summary = qc_one_sample(data, run_decontx=False, run_dissociation_score=False, make_plots=False)
    assert not calls, "scrublet must not run below MIN_CELLS_FOR_SCRUBLET"
    assert "scrublet_threshold" not in summary
    assert summary["n_doublet"] == 0


def test_qc_skips_decontx_when_coarse_clustering_cannot_split(monkeypatch):
    def _single_cluster(*a, **k):
        raise ValueError("the coarse Leiden clustering for DecontX found a single cluster")

    monkeypatch.setattr(qc, "_coarse_clusters_for_decontx", _single_cluster)
    data = ad.AnnData(
        np.array([[2, 0, 1], [1, 1, 1], [0, 2, 1], [1, 0, 2]], dtype=float),
        obs=pd.DataFrame({"sample": ["A"] * 4}),
        var=pd.DataFrame(index=["G1", "G2", "G3"]),
    )
    result, summary = qc_one_sample(data, run_scrublet=False, run_dissociation_score=False, make_plots=False)
    assert "decontX_contamination" not in result.obs
    assert "median_contamination" not in summary
    assert "decontx_degenerate" not in summary


def test_survivors_of_a_too_small_sample_are_booked_in_the_removal_ledger(tmp_path):
    """A sample that keeps one or two cells cannot be clustered, so those cells
    go nowhere. They must still appear in qc_removed.csv with a reason: the
    driver's ledger requires every input cell to be a survivor or a removal,
    and the sample is only resumable-as-finished once that holds."""
    data = ad.AnnData(
        np.array([[5.0, 4.0, 3.0], [0.0, 0.0, 0.0], [6.0, 5.0, 4.0]]),
        obs=pd.DataFrame({"sample": ["A"] * 3}, index=["keep1", "drop1", "keep2"]),
        var=pd.DataFrame(index=["G1", "G2", "G3"]),
    )
    with pytest.raises(ValueError, match="at least 3"):
        run_one_sample_pipeline(
            data,
            sample_label="A",
            outdir=tmp_path,
            qc_kwargs={
                "run_scrublet": False,
                "run_decontx": False,
                "run_dissociation_score": False,
                "make_plots": False,
                "hard_min_genes": 1,
                "hard_min_counts": 1,
            },
        )
    removed = pd.read_csv(tmp_path / "qc_removed.csv")
    assert set(removed["cell"]) == set(data.obs_names), "every input cell must be accounted for"
    assert not removed["qc_reason"].isna().any() and not removed["qc_reason"].eq("").any()
    survivors = removed.loc[removed["cell"].isin(["keep1", "keep2"]), "qc_reason"]
    assert set(survivors) == {"too_few_survivors"}
    # the QC summary stays honest: the two survivors passed QC, they are not low quality
    qc_summary = pd.read_csv(tmp_path / "qc_summary.csv", index_col=0).iloc[:, 0]
    assert int(qc_summary["n_cells"]) == 3 and int(qc_summary["n_low_quality"]) == 1


def test_lower_bounds_are_set_per_clean_cluster_and_top20_removes_nothing(monkeypatch):
    """#67: a compact low-RNA cluster keeps its cells, a compact large cluster
    loses the cells far below its own median, no upper bound fires, the
    top-20 share removes nothing and the mitochondrial bar never drops
    below the floor."""
    rng = np.random.default_rng(0)
    n_genes, n = 60, 300
    size = np.exp(rng.uniform(-0.3, 0.3, size=(n, 1)))  # a bounded spread, the same in both types
    big = rng.poisson(80 * size, size=(n, n_genes)).astype(float)  # ~4,800 counts
    big[:5] = rng.poisson(15, size=(5, n_genes))  # ~900 counts: damaged members of the big type
    small = rng.poisson(15 * size, size=(n, n_genes)).astype(float)  # ~900 counts: a compact low-RNA type
    huge = rng.poisson(400, size=(3, n_genes)).astype(float)  # 24,000 counts: large cells, no upper bound
    X = np.vstack([big, small, huge])
    X[:, 0] += X.sum(axis=1) * 3  # one gene holds 75 % of every cell's counts: a high top-20 share
    z = np.r_[np.zeros(n), np.ones(n), np.zeros(3)].astype(int)
    monkeypatch.setattr(qc, "_coarse_clusters_for_decontx", lambda ad: z)
    data = ad.AnnData(
        X,
        obs=pd.DataFrame({"sample": ["A"] * len(X)}),
        var=pd.DataFrame(index=[f"G{i}" for i in range(n_genes)]),
    )
    result, summary = qc_one_sample(
        data,
        run_scrublet=False,
        run_decontx=False,
        run_dissociation_score=False,
        make_plots=False,
        hard_min_genes=0,  # the panel has 60 genes
    )
    obs = result.obs
    table = result.uns["qc_cluster_cutoffs"]
    # every cell detects all 60 genes, so the gene-count spread is 0 and that
    # metric falls back to the sample bound (messy); the counts metric is the one under test
    assert list(table.loc[table["metric"] == "total_counts", "case"]) == ["clean", "clean"]
    assert list(table.loc[table["metric"] == "n_genes_by_counts", "case"]) == ["messy", "messy"]
    assert obs["qc_low_counts"][:5].all() and not obs["qc_low_counts"][5:].any()
    assert not obs["low_quality"][n : 2 * n].any(), "the compact low-RNA type keeps every cell"
    assert not obs["low_quality"][2 * n :].any(), "no upper bound"
    assert obs["qc_min_counts"].to_numpy()[:n].min() > obs["qc_min_counts"].to_numpy()[n : 2 * n].max()
    assert summary["n_low_counts"] == 5 and summary["n_low_quality"] == 5
    assert summary["n_clusters_clean"] == 2 and summary["n_clusters_messy"] == 2
    assert summary["mt_bar"] == 15.0 and summary["n_high_mito"] == 0 and summary["n_mito_genes"] == 0
    assert "n_mad_pct_top20" not in summary
    assert list(obs["qc_reason"][:5]) == ["low_counts"] * 5


@pytest.mark.parametrize("sim_above, called", [(0.3, True), (0.1, False)])
def test_qc_trusts_scrublet_threshold_only_when_enough_simulated_doublets_exceed_it(monkeypatch, sim_above, called):
    """#67 follow-up: a threshold in the tail of the simulated-doublet scores calls almost nothing
    (pbmc68k per library: 2-4 % of simulated doublets above it); below SCRUBLET_MIN_SIM_ABOVE it
    counts as failed, no cell is called and the scores stay."""
    sim = np.r_[np.full(int(100 * sim_above), 0.9), np.full(100 - int(100 * sim_above), 0.1)]
    monkeypatch.setattr("cellgraph.scrublet", _fake_scrublet(0.5, sim))
    monkeypatch.setattr(qc, "MIN_CELLS_FOR_SCRUBLET", 0)
    data = ad.AnnData(
        np.ones((5, 3)),
        obs=pd.DataFrame({"sample": ["A"] * 5}),
        var=pd.DataFrame(index=["G1", "G2", "G3"]),
    )
    result, summary = qc_one_sample(data, run_decontx=False, run_dissociation_score=False, make_plots=False)
    assert summary["doublets_called"] is called
    assert summary["scrublet_sim_above_threshold"] == pytest.approx(sim_above)
    assert summary["n_doublet"] == (1 if called else 0)
    assert "doublet_score" in result.obs


def test_messy_and_small_clusters_get_the_lower_of_sample_and_own_bound(monkeypatch):
    """#67 follow-up: classical monocytes (median 646 counts) sharing a messy cluster with cDC2
    (2,618) lost a fifth of their cells to the sample bound set by T cells; a messy or small
    cluster now takes the lower of the sample bound and its own median - 5 x typical spread."""
    rng = np.random.default_rng(1)
    n_genes = 60
    size = np.exp(rng.uniform(-0.3, 0.3, size=(300, 1)))
    t_cells = rng.poisson(22 * size, size=(300, n_genes)).astype(float)  # ~1,300 counts, 3 clean clusters
    wide = np.exp(rng.uniform(-0.6, 0.6, size=(250, 1)))  # monocytes vary in size: twice the T-cell spread
    mono = rng.poisson(14 * wide, size=(250, n_genes)).astype(float)  # ~840 counts, most of the cluster
    cdc2 = rng.poisson(44 * size[:50], size=(50, n_genes)).astype(float)  # ~2,600 counts, same cluster: messy
    X = np.vstack([t_cells, t_cells, t_cells, mono, cdc2])
    z = np.r_[np.zeros(300), np.ones(300), np.full(300, 2), np.full(300, 3)].astype(int)
    monkeypatch.setattr(qc, "_coarse_clusters_for_decontx", lambda ad: z)
    data = ad.AnnData(X, obs=pd.DataFrame({"sample": ["A"] * len(X)}), var=pd.DataFrame(index=[f"G{i}" for i in range(n_genes)]))
    result, summary = qc_one_sample(
        data, run_scrublet=False, run_decontx=False, run_dissociation_score=False, make_plots=False,
        hard_min_genes=0,
    )
    table = result.uns["qc_cluster_cutoffs"]
    messy = table[(table["metric"] == "total_counts") & (table["cluster"] == 3)].iloc[0]
    assert messy["case"] == "messy"
    sample_bound = summary["min_counts_sample"]
    assert messy["cutoff"] < sample_bound, "the messy cluster's bound is below the T-cell sample bound"
    counts = result.obs["total_counts"].to_numpy()[900:]
    assert messy["cutoff"] >= 400
    assert messy["removed"] == int((counts < messy["cutoff"]).sum()) < int((counts < sample_bound).sum())
    assert int(result.obs["low_quality"][900:].sum()) == messy["removed"], "nothing else removes a monocyte or cDC2"


def test_osp_flags_scrublet_doublets_and_keeps_them_for_cross_sample(monkeypatch):
    """#70: a trusted Scrublet call sets qc_doublet but removes nothing; MSP decides doublets after integration,
    where the flagged ones mark the cluster the missed ones gather in."""
    sim = np.r_[np.full(30, 0.9), np.full(70, 0.1)]
    monkeypatch.setattr("cellgraph.scrublet", _fake_scrublet(0.5, sim))
    monkeypatch.setattr(qc, "MIN_CELLS_FOR_SCRUBLET", 0)
    data = ad.AnnData(np.ones((5, 3)), obs=pd.DataFrame({"sample": ["A"] * 5}), var=pd.DataFrame(index=["G1", "G2", "G3"]))
    result, summary = qc_one_sample(data, run_decontx=False, run_dissociation_score=False,
                                    make_plots=False, hard_min_genes=0, hard_min_counts=0)
    assert summary["doublets_called"] is True and summary["n_doublet"] == 1
    assert result.obs["qc_doublet"].sum() == 1 and not result.obs["low_quality"].any()
    assert set(result.obs["qc_reason"]) == {"pass"}


def test_qc_overview_of_a_two_cell_sample_writes_null_for_what_two_cells_cannot_give(tmp_path):
    """05_Fuetal (2026-10-25): barcode-suffix samples of 1-3 cells; the overview JSON held a NaN and its strict
    writer failed the sample, so the run."""
    import json

    rng = np.random.default_rng(0)
    data = ad.AnnData(
        rng.poisson(3, size=(2, 40)).astype(float),
        obs=pd.DataFrame({"sample": ["A", "A"]}, index=["c1", "c2"]),
        var=pd.DataFrame(index=[f"MT-G{i}" if i < 3 else f"G{i}" for i in range(40)]),
    )
    qc_one_sample(data, sample_label="A", run_scrublet=False, run_dissociation_score=False, figdir=str(tmp_path))
    overview = json.loads((tmp_path / "A_qc_overview.json").read_text())
    assert overview["median_total_counts"] > 0


def test_clustering_reuses_qcs_normalisation_bit_for_bit(monkeypatch):
    """run_one_sample_pipeline normalises a sample once (QC's dissociation score and coarse clusters); cluster_and_deg
    takes the passing cells' rows of it. The same result as normalising the passing cells again, and the layer stays
    out of the outputs."""
    import cellgraph
    from genesets import is_stress
    from osp.qc import LOGNORM_LAYER

    monkeypatch.setattr(cellgraph, "LEIDEN_DETERMINISTIC", True)  # the two runs' clusterings (decontX's too) compared

    rng = np.random.default_rng(3)
    genes = ["FOS", "JUN", "EGR1", "IER2", "HSPA1A", "MT-CO1", "MT-ND1"] + [f"G{i}" for i in range(293)]
    assert sum(map(is_stress, genes)) >= 4
    # overlapping populations: PAGA needs edges between clusters
    centers = rng.gamma(0.4, 3.0, size=len(genes)) * rng.uniform(0.5, 1.5, size=(3, len(genes)))
    rows = rng.integers(0, 3, 420)
    counts = rng.poisson(centers[rows] * rng.uniform(0.5, 2.0, size=(420, 1))).astype(np.int32)
    counts[:15] = 0  # cells QC drops
    counts[:15, :3] = 1
    data = ad.AnnData(sp.csr_matrix(counts).astype(np.float32), var=pd.DataFrame(index=genes),
                      obs=pd.DataFrame({"sample": "A"}, index=[f"c{i}" for i in range(420)]))
    data.layers["counts"] = sp.csr_matrix(counts)
    runs = []
    for keep in (True, False):
        qc_kwargs = {"run_scrublet": False, "make_plots": False, "hard_min_genes": 10, "hard_min_counts": 20,
                     "keep_lognorm": keep}
        runs.append(run_one_sample_pipeline(data.copy(), sample_label="A", qc_kwargs=qc_kwargs, cluster_kwargs={
            "make_plots": False, "resolutions": (1.0,), "primary_resolution": 1.0}))
    (a, de_a, *_), (b, de_b, *_) = runs
    assert "dissociation_score" in a.obs and "decontX_contamination" in a.obs and a.n_obs < 420
    assert LOGNORM_LAYER not in a.layers and list(a.layers) == list(b.layers) and list(a.uns) == list(b.uns)
    assert a.X.dtype == b.X.dtype and (a.X != b.X).nnz == 0
    pd.testing.assert_frame_equal(a.obs, b.obs, check_exact=True)
    pd.testing.assert_frame_equal(a.var, b.var, check_exact=True)
    for key in b.obsm:
        assert np.array_equal(a.obsm[key], b.obsm[key])
    pd.testing.assert_frame_equal(de_a, de_b, check_exact=True)
