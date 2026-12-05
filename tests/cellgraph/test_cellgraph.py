"""cellgraph (decision 0027, amended 2026-12-01): brisc's clipped PCA, neighbour search, UMAP, cxds and Scrublet's
PCA and neighbours; scanpy's graph; igraph's Leiden through leiden() and leiden_search(); eca-harmony's Harmony on the CPU and the GPU (decision 0028). Arrays in,
arrays out."""
import shutil

import anndata as ad
import numpy as np
import pytest
import scanpy as sc
import scipy.sparse as sp

import cellgraph


def populations(n=120, genes=90, seed=0, signal=4):
    """Three populations of n cells, each expressing its own third of the genes."""
    rng = np.random.default_rng(seed)
    blocks = []
    for i in range(3):
        x = rng.poisson(0.3, (n, genes))
        x[:, i * genes // 3:(i + 1) * genes // 3] += rng.poisson(signal, (n, genes // 3))
        blocks.append(x)
    return sp.csr_matrix(np.vstack(blocks).astype(np.float32)), np.repeat([0, 1, 2], n)


def run(counts):
    pcs = cellgraph.pca(counts, np.ones(counts.shape[1], dtype=bool), 10)
    return pcs, cellgraph.graph(pcs, 15, (0.5, 1.0))


def test_leiden_finds_the_planted_populations():
    counts, truth = populations()
    pcs, g = run(counts)
    assert pcs.shape == (360, 10) and pcs.dtype == np.float32
    codes, cats = g["labels"][0.5]
    assert len(cats) >= 3
    for c in range(len(cats)):
        assert np.bincount(truth[codes == c]).max() / (codes == c).sum() > 0.9, "each cluster is one population"
    assert g["umap"].shape == (360, 2) and g["distances"].shape == g["connectivities"].shape == (360, 360)
    d = g["distances"]
    assert (np.diff(d.indptr) == 14).all() and d.diagonal().sum() == 0, "14 other cells: scanpy counts the cell itself"
    assert g["neighbors"]["params"]["method"] == "umap", "scanpy's UMAP-weighted graph"


def test_results_do_not_depend_on_the_number_of_threads(monkeypatch):
    counts, _ = populations()
    monkeypatch.setattr(cellgraph, "threads", lambda: 1)
    one = run(counts)
    monkeypatch.setattr(cellgraph, "threads", lambda: 2)
    two = run(counts)
    assert np.array_equal(one[0], two[0]) and np.array_equal(one[1]["umap"], two[1]["umap"])
    assert all(np.array_equal(one[1]["labels"][r][0], two[1]["labels"][r][0]) for r in (0.5, 1.0))
    assert (one[1]["connectivities"] != two[1]["connectivities"]).nnz == 0


def test_the_stored_graph_serves_paga_and_a_restricted_leiden():
    """What osp, msp and zmip run on the stored graph: PAGA between clusters and the subcluster tools' Leiden.
    The populations overlap here, so clusters share edges (scanpy's PAGA fails on a graph without any)."""
    counts, _ = populations(signal=1.0)
    _, g = run(counts)
    a = ad.AnnData(np.zeros((360, 1), dtype=np.float32))
    cellgraph.store(a, g, {1.0: "leiden_r1.0"})
    sc.tl.paga(a, groups="leiden_r1.0")
    n = a.obs["leiden_r1.0"].nunique()
    assert a.uns["paga"]["connectivities"].shape == (n, n)
    first = a.obs["leiden_r1.0"].cat.categories[0]
    cellgraph.leiden(a, {2.0: "sub"}, restrict_to=("leiden_r1.0", [first]))
    inside = (a.obs["leiden_r1.0"] == first).to_numpy()
    assert a.obs["sub"].nunique() >= n and a.obs["sub"][inside].str.startswith(f"{first},").all(), "scanpy's names"
    assert (a.obs["sub"][~inside].astype(str) == a.obs["leiden_r1.0"][~inside].astype(str)).all()
    with pytest.raises(ValueError, match="not a valid category"):
        cellgraph.leiden(a, {2.0: "sub"}, restrict_to=("leiden_r1.0", ["no such cluster"]))


def test_leiden_runs_on_scanpys_graph_built_once_and_its_seed_fixes_the_labels():
    """leiden(): the igraph graph is the one scanpy builds (edges, weights); random.Random(seed) repeats the labels;
    obs and uns are written as scanpy's tl.leiden writes them."""
    from natsort import natsorted
    from scanpy._utils import get_igraph_from_adjacency

    counts, _ = populations()
    _, g = run(counts)
    mine, scanpys = cellgraph._igraph(g["connectivities"]), get_igraph_from_adjacency(g["connectivities"], directed=False)
    assert mine.get_edgelist() == scanpys.get_edgelist() and np.array_equal(mine.es["weight"], scanpys.es["weight"])
    runs = []
    for _ in range(2):
        a = ad.AnnData(np.zeros((360, 1), dtype=np.float32))
        a.obsp["connectivities"] = g["connectivities"]
        cellgraph.leiden(a, {0.5: "a", 3.0: "b"})
        runs.append(a)
    assert all(runs[0].obs[k].equals(runs[1].obs[k]) for k in ("a", "b")), "same seed, same labels"
    cats = list(runs[0].obs["b"].cat.categories)
    assert cats == natsorted(cats) and cats[0] == "0" and runs[0].obs["b"].nunique() > runs[0].obs["a"].nunique()
    assert runs[0].uns["a"]["params"] == {"resolution": 0.5, "random_state": 0, "n_iterations": 2}
    assert 0 < runs[0].uns["a"]["modularity"] < 1


def test_leiden_search_stops_within_the_tolerance():
    counts, _ = populations()
    _, g = run(counts)
    labels, r = cellgraph.leiden_search(g["connectivities"], 30, 0.15)
    median = np.median(np.unique(labels, return_counts=True)[1])
    assert labels.shape == (360,) and 30 / 1.15 <= median <= 30 * 1.15 and r > 1
    again, same = cellgraph.leiden_search(g["connectivities"], 30, 0.15)
    assert same == r and np.array_equal(again, labels)
    assert cellgraph.leiden_search(g["connectivities"], 200, 0.15)[1] == 0.1, "fewer than 2 x target cells"


def test_cxds_threshold_reproduces_its_calls():
    counts, _ = populations()
    doublets = counts[:20] + counts[120:140]
    score, threshold = cellgraph.doublets(sp.vstack([counts, doublets]))
    assert score.shape == (380,) and np.isfinite(threshold)
    assert (score[360:] > threshold).mean() > (score[:360] > threshold).mean()


def test_too_few_cells_are_refused():
    with pytest.raises(ValueError, match="at least"):
        cellgraph.graph(np.zeros((cellgraph.MIN_CELLS - 1, 5), dtype=np.float32), 15, (1.0,))


def test_pca_is_scanpys_clipped_pca():
    """normalize_total, log1p, scale(max_value=10) and PCA, as the kernels ran it through 0.4.22; the data has a gene
    seen in 3 cells, whose z-scores go past the clip."""
    from sklearn.decomposition import PCA

    counts, _ = populations()
    counts = counts.tolil()
    counts[:, 0] = 0
    counts[:3, 0] = 50
    counts = counts.tocsr()
    x = ad.AnnData(counts.copy())
    sc.pp.normalize_total(x, target_sum=1e4)
    sc.pp.log1p(x)
    z = np.asarray(x.X.todense())
    z = (z - z.mean(0)) / z.std(0, ddof=1)
    assert np.abs(z).max() > 10, "the test must exercise the clip"
    sc.pp.scale(x, max_value=10)
    ref = PCA(n_components=5, svd_solver="arpack", random_state=0).fit_transform(np.asarray(x.X))
    pcs = cellgraph.pca(counts, np.ones(counts.shape[1], dtype=bool), 5)
    for i in range(5):
        assert abs(np.corrcoef(ref[:, i], pcs[:, i])[0, 1]) > 0.999


def test_scrublet_follows_scanpys():
    """The same scores as sc.pp.scrublet with exact neighbours, up to the approximate search; planted doublets
    score above the cells they were made from."""
    counts, _ = populations(n=200, genes=300)
    rng = np.random.default_rng(1)
    a, b = rng.choice(200, 40), 200 + rng.choice(200, 40)
    counts = sp.vstack([counts, counts[a] + counts[b]]).tocsr()
    ref = ad.AnnData(counts.copy())
    sc.pp.scrublet(ref, n_prin_comps=30, use_approx_neighbors=False, verbose=False)
    res = cellgraph.scrublet(counts, n_prin_comps=30)
    from scipy.stats import spearmanr

    assert spearmanr(ref.obs["doublet_score"], res["doublet_score"])[0] > 0.9
    assert res["doublet_score"][600:].mean() > 2 * res["doublet_score"][:600].mean()
    assert len(res["uns"]["doublet_scores_sim"]) == 2 * 640 and res["predicted_doublet"].dtype == bool


def test_importing_brisc_or_eca_harmony_keeps_the_task_on_its_cpus():
    """brisc's __init__ (and eca-harmony's before 0.2.2) widens the CPU affinity to the whole job; the pool pins each
    task to its own CPUs (warm_pool --pin), so cellgraph puts the mask back and counts its threads from it. eca-umap pins its threads
    during a layout and gives the task its mask back afterwards."""
    import subprocess
    import sys

    code = ("import os; cpus = set(sorted(os.sched_getaffinity(0))[:2]); os.sched_setaffinity(0, cpus); import cellgraph; "
            "cellgraph._cells(5); a = os.sched_getaffinity(0) == cpus; import numpy as np, scipy.sparse as sp; "
            "x = np.random.default_rng(0).normal(size=(40, 3)); cellgraph.harmony(x, ['a', 'b'] * 20); "
            "b = os.sched_getaffinity(0) == cpus; "
            "ring = sp.csr_matrix(np.roll(np.eye(40), 1, 1) + np.roll(np.eye(40), -1, 1)); "
            "u = cellgraph.umap_layout(x, ring); "
            "print(a, b, os.sched_getaffinity(0) == cpus, cellgraph.threads() == len(cpus), u.shape == (40, 2))")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout.split()
    assert out == ["True"] * 5


def planted(n=100, seed=0):
    """Principal components of three populations of n cells, each split over batches a and b, b shifted by 4 on PC 1."""
    rng = np.random.default_rng(seed)
    pop, batch = np.repeat([0, 1, 2], n), np.tile(["a", "b"], 3 * n // 2)
    rep = rng.normal(0, 5, (3, 10))[pop] + rng.normal(0, 1, (3 * n, 10))
    rep[batch == "b", 0] += 4
    return rep.astype(np.float32), batch, pop


def corrected(z, rep, batch, pop):
    """The batch shift is mostly gone and every cell still lies nearest its own population's centre."""
    gap = lambda x: abs(x[batch == "a", 0].mean() - x[batch == "b", 0].mean())  # noqa: E731
    centres = np.stack([z[pop == p].mean(0) for p in range(3)])
    nearest = ((z[:, None] - centres[None]) ** 2).sum(-1).argmin(1)
    return z.shape == rep.shape and z.dtype == np.float32 and gap(z) < gap(rep) / 4 and (nearest == pop).mean() > 0.95


def test_harmony_mixes_the_batches_and_keeps_the_populations():
    rep, batch, pop = planted()
    z = cellgraph.harmony(rep, batch)
    assert corrected(z, rep, batch, pop)
    assert np.array_equal(z, cellgraph.harmony(rep, batch)), "same input, same result"
    assert cellgraph.harmony(rep[:50], batch[:50]).shape == (50, 10), "a few cells: one cluster, still corrected"
    rep[5, 3] = np.nan
    with pytest.raises(ValueError, match="NaN"):
        cellgraph.harmony(rep, batch)


def test_harmony_gets_one_thread_per_cpu_of_the_task(monkeypatch):
    """eca-harmony is fast only with threads (owner 2026-12-04: never its single-thread mode): it gets every CPU the
    pool gave the task, never 1 and never its own default -1 (a thread per core of the whole node)."""
    import eca_harmony

    seen = []
    monkeypatch.setattr(cellgraph, "_AFFINITY", {0, 1, 2, 3})
    monkeypatch.setattr(cellgraph, "_keep_affinity", lambda: None)
    monkeypatch.setattr(eca_harmony, "eharmonize", lambda rep, batch, **kw: seen.append(kw["num_threads"]) or rep)
    rep, batch, _ = planted()
    cellgraph.harmony(rep, batch)
    assert seen == [4]


@pytest.mark.skipif(shutil.which("nvidia-smi") is None, reason="no GPU")
def test_harmony_on_the_gpu_agrees_with_the_cpu():
    rep, batch, pop = planted()
    gpu, cpu = cellgraph.harmony_gpu(rep, batch), cellgraph.harmony(rep, batch)
    assert corrected(gpu, rep, batch, pop)
    assert np.linalg.norm(gpu - cpu) / np.linalg.norm(cpu) < 0.05, "the same model; they differ like two seeds"
