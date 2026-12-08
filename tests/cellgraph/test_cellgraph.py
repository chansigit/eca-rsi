"""cellgraph (decision 0027, amended 2026-12-01): eca-pca's clipped PCA (0033), eca-neighbors' exact search (0035),
eca-doublet's Scrublet (0036); scanpy's graph (built by eca-umap); our own eca-leiden through leiden() and leiden_search() (decision
0030), eca-umap's layout (0029), eca-harmony's Harmony on the CPU and the GPU (0028). Arrays in, arrays out."""
import shutil

import anndata as ad
import numpy as np
import pandas as pd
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


def lognorm(counts):
    a = sc.AnnData(counts.copy())
    sc.pp.normalize_total(a, target_sum=1e4)
    sc.pp.log1p(a)
    return a.X


def run(counts):
    pcs = cellgraph.pca(lognorm(counts), np.ones(counts.shape[1], dtype=bool), 10)
    return pcs, cellgraph.graph(pcs, 15, (0.5, 1.0))


def test_pca_takes_eca_pcas_gpu_entry_in_a_gpu_task(monkeypatch):
    import eca_pca

    counts, _ = populations()
    seen, cpu = [], eca_pca.pca
    monkeypatch.setattr(eca_pca, "pca_gpu", lambda *a, **kw: seen.append(kw["num_threads"]) or cpu(*a, **kw))
    monkeypatch.setattr(cellgraph, "threads", lambda: 2)
    monkeypatch.delenv("CUDA_VISIBLE_DEVICES", raising=False)
    on_cpu = cellgraph.pca(lognorm(counts), np.ones(counts.shape[1], dtype=bool), 10)
    assert seen == []
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "0")  # the pool gave the task a GPU (eca-pca 0.1.x: the CPU's bytes)
    assert np.array_equal(cellgraph.pca(lognorm(counts), np.ones(counts.shape[1], dtype=bool), 10), on_cpu) and seen == [2]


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


def test_the_graph_is_the_one_scanpy_builds_from_the_same_neighbours():
    """graph() builds UMAP's fuzzy graph with eca_umap.fuzzy_graph; sc.pp.neighbors on the same neighbours gives the
    same matrix bit for bit and the same uns record, so the builder changed no cluster."""
    counts, _ = populations()
    pcs, g = run(counts)

    class Found:  # sc.pp.neighbors' transformer protocol around the neighbours graph() found
        def get_params(self, deep=True):
            return {"n_neighbors": 15}

        def fit(self, X):
            return self

        def fit_transform(self, X):
            return g["distances"]

        transform = fit_transform

    a = ad.AnnData(np.zeros((360, 1), dtype=np.float32), obsm={"X": pcs})
    sc.pp.neighbors(a, n_neighbors=15, use_rep="X", transformer=Found())
    theirs, ours = sp.csr_matrix(a.obsp["connectivities"]), g["connectivities"].copy()
    theirs.sort_indices()
    ours.sort_indices()
    assert theirs.dtype == ours.dtype == np.float32
    assert np.array_equal(theirs.indptr, ours.indptr) and np.array_equal(theirs.indices, ours.indices)
    assert theirs.data.tobytes() == ours.data.tobytes()
    record = dict(a.uns["neighbors"])
    record["params"] = {k: v for k, v in record["params"].items() if k != "use_rep"} | {"knn": "eca-neighbors"}
    assert g["neighbors"] == record


def test_results_do_not_depend_on_the_number_of_threads(monkeypatch):
    """The PCA, the graph and the layout always; the Leiden labels in eca-leiden's deterministic mode (the fast mode,
    the one in use, repeats its labels on one thread only: the next two tests)."""
    counts, _ = populations()
    monkeypatch.setattr(cellgraph, "LEIDEN_DETERMINISTIC", True)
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


def test_leiden_writes_what_scanpy_writes_and_one_thread_repeats_its_labels(monkeypatch):
    """leiden(): eca-leiden on the stored graph; obs and uns are written as scanpy's tl.leiden writes them, with the
    runs eca-leiden made (2 below resolution 1, 3 from 1 on); on one thread the seed fixes the labels."""
    from natsort import natsorted

    counts, truth = populations()
    _, g = run(counts)
    monkeypatch.setattr(cellgraph, "threads", lambda: 1)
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
    assert runs[0].uns["b"]["params"]["n_iterations"] == 3
    assert 0 < runs[0].uns["a"]["modularity"] < 1
    codes = runs[0].obs["a"].cat.codes.to_numpy()
    assert all(np.bincount(truth[codes == c]).max() / (codes == c).sum() > 0.9 for c in np.unique(codes))


def test_leiden_uses_every_cpu_of_the_task_and_several_resolutions_run_side_by_side(monkeypatch):
    """What reaches eca-leiden: a thread per CPU of the task, never 1 by default; one resolution is one call, several
    go to leiden_many, which shares the threads out among them."""
    import eca_leiden

    counts, _ = populations()
    _, g = run(counts)
    seen = []
    one, many = eca_leiden.leiden, eca_leiden.leiden_many
    monkeypatch.setattr(cellgraph, "threads", lambda: 2)
    monkeypatch.setattr(eca_leiden, "leiden", lambda a, r, **kw: seen.append(("one", kw["num_threads"])) or one(a, r, **kw))
    monkeypatch.setattr(eca_leiden, "leiden_many", lambda a, rs, **kw: seen.append(("many", kw["num_threads"])) or many(a, rs, **kw))
    a = ad.AnnData(np.zeros((360, 1), dtype=np.float32))
    cellgraph.leiden(a, {0.5: "a", 1.0: "b", 2.0: "c"}, adjacency=g["connectivities"])
    cellgraph.leiden(a, {1.0: "d"}, adjacency=g["connectivities"])
    cellgraph.leiden_search(g["connectivities"], 30, 0.15)
    assert seen[:2] == [("many", 2), ("one", 2)] and set(seen[2:]) == {("one", 2)}
    assert a.obs["c"].nunique() >= a.obs["a"].nunique() >= 3


def test_leiden_search_stops_within_the_tolerance(monkeypatch):
    counts, _ = populations()
    _, g = run(counts)
    monkeypatch.setattr(cellgraph, "threads", lambda: 1)  # one thread: the fast mode repeats its labels
    labels, r = cellgraph.leiden_search(g["connectivities"], 30, 0.15)
    median = np.median(np.unique(labels, return_counts=True)[1])
    assert labels.shape == (360,) and 30 / 1.15 <= median <= 30 * 1.15 and r > 1
    again, same = cellgraph.leiden_search(g["connectivities"], 30, 0.15)
    assert same == r and np.array_equal(again, labels)
    assert cellgraph.leiden_search(g["connectivities"], 200, 0.15)[1] == 0.1, "fewer than 2 x target cells"


def test_a_few_cells_get_a_graph():
    """No floor since 0.5.0: eca-neighbors, the fuzzy graph, Leiden and the layout take two cells and more."""
    g = cellgraph.graph(np.random.default_rng(0).normal(size=(3, 5)).astype(np.float32), 15, (1.0,))
    assert g["neighbors"]["params"]["n_neighbors"] == 3 and g["labels"][1.0][0].shape == (3,) and g["umap"].shape == (3, 2)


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
    pcs = cellgraph.pca(lognorm(counts), np.ones(counts.shape[1], dtype=bool), 5)
    for i in range(5):
        assert abs(np.corrcoef(ref[:, i], pcs[:, i])[0, 1]) > 0.999


def test_scrublet_follows_scanpys():
    """The scores of sc.pp.scrublet with exact neighbours (eca-doublet's are exact; the PCAs differ); planted doublets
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


def test_cellgraph_keeps_the_task_on_its_cpus():
    """eca-harmony's __init__ before 0.2.2 (and brisc's, used until eca-doublet) widened the CPU affinity to the whole
    job; the pool pins each task to its own CPUs (warm_pool --pin), so cellgraph puts the mask back and counts its threads from it. eca-umap pins its threads
    during a layout and gives the task its mask back afterwards, as eca-leiden does after a clustering."""
    import subprocess
    import sys

    code = ("import os; cpus = set(sorted(os.sched_getaffinity(0))[:2]); os.sched_setaffinity(0, cpus); import cellgraph; "
            "import eca_doublet; a = os.sched_getaffinity(0) == cpus; import numpy as np, scipy.sparse as sp; "
            "x = np.random.default_rng(0).normal(size=(40, 3)); cellgraph.harmony(x, ['a', 'b'] * 20); "
            "b = os.sched_getaffinity(0) == cpus; "
            "ring = sp.csr_matrix(np.roll(np.eye(40), 1, 1) + np.roll(np.eye(40), -1, 1)); "
            "u = cellgraph.umap_layout(x, ring); c = os.sched_getaffinity(0) == cpus; "
            "import anndata; t = anndata.AnnData(np.zeros((40, 1), dtype=np.float32)); "
            "cellgraph.leiden(t, {0.5: 'a', 1.0: 'b'}, adjacency=ring); cellgraph.leiden_search(ring, 5, 0.15); "
            "cellgraph.wilcoxon(sp.csr_matrix(np.abs(x)), ['a', 'b'] * 20, names=['p', 'q', 'r']); "
            "print(a, b, c, os.sched_getaffinity(0) == cpus, cellgraph.threads() == len(cpus), u.shape == (40, 2))")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout.split()
    assert out == ["True"] * 6


def test_wilcoxon_runs_scanpys_test_on_every_cpu_of_the_task(monkeypatch):
    """What reaches eca-deg: a thread per CPU of the task, scanpy's statistic (no tie correction); the table does not
    depend on the number of threads. keep leaves cells out of every group and reference without a copy, a reference
    list pools its groups, a cell without a label is in every rest."""
    import eca_deg

    counts, labels = populations()
    X = sp.csr_matrix(np.log1p(counts))
    names = [f"g{i}" for i in range(X.shape[1])]
    labels = labels.astype(str)
    seen, real = [], eca_deg.wilcoxon
    monkeypatch.setattr(eca_deg, "wilcoxon", lambda *a, **kw: seen.append((kw["n_threads"], kw["tie_correct"], kw["device"]))
                        or real(*a, **{**kw, "device": "cpu"}))
    monkeypatch.delenv("CUDA_VISIBLE_DEVICES", raising=False)
    tables = []
    for n in (1, 3):
        monkeypatch.setattr(cellgraph, "threads", lambda n=n: n)
        tables.append(cellgraph.wilcoxon(X, labels, names=names, top_n=10))
    released = []  # after a GPU call eca-deg's pool gives its device memory back, after a CPU call there is none
    monkeypatch.setattr(eca_deg, "release_gpu_memory", lambda: released.append(len(seen)))
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "0")  # the pool gave the task a GPU: eca-deg's GPU engine, the same bytes
    cellgraph.wilcoxon(X, labels, names=names, top_n=10)
    monkeypatch.setattr(cellgraph, "threads", lambda: 16)  # a GPU call takes at most 8
    cellgraph.wilcoxon(X, labels, names=names, top_n=10)
    assert seen == [(1, False, "cpu"), (3, False, "cpu"), (3, False, "gpu"), (8, False, "gpu")] and released == [3, 4]
    pd.testing.assert_frame_equal(tables[0], tables[1])
    t = tables[0]
    assert t.names.dtype == object
    assert list(t.columns) == ["group", "names", "scores", "logfoldchanges", "pvals", "pvals_adj", "pct_nz_group", "pct_nz_reference"]
    assert t.groupby("group").size().to_dict() == {"0": 10, "1": 10, "2": 10}
    assert set(t.query("group == '1'").names) <= set(names[30:60]), "population 1 expresses the second third"

    keep = labels != "2"
    kept = cellgraph.wilcoxon(X, labels, [("0", None)], keep=keep, names=names)
    pooled = cellgraph.wilcoxon(X, labels, [("0", ["1"])], names=names)
    subset = cellgraph.wilcoxon(X[keep], labels[keep], [("0", None)], names=names)
    pd.testing.assert_frame_equal(kept, subset)
    pd.testing.assert_frame_equal(pooled, subset)
    unlabelled = np.where(labels == "2", None, labels)
    pd.testing.assert_frame_equal(cellgraph.wilcoxon(X, unlabelled, [("0", None)], names=names),
                                  cellgraph.wilcoxon(X, labels, [("0", None)], names=names))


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
    monkeypatch.setattr(cellgraph.os, "sched_getaffinity", lambda pid: {0, 1, 2, 3})
    monkeypatch.setattr(eca_harmony, "eharmonize", lambda rep, batch, **kw: (seen.append(kw["num_threads"]), (rep, {}))[1])
    rep, batch, _ = planted()
    cellgraph.harmony(rep, batch)
    assert seen == [4]


def test_harmony_runs_up_to_100_iterations_with_the_same_result(monkeypatch):
    """ECA-PP's rule (owner 2026-12-05): 10 iterations, then 100 when Harmony has not converged. eca-harmony stops at
    convergence, so a run up to 100 iterations is that rule: within 10 the same embedding, beyond them the longer run."""
    import eca_harmony

    rep, batch, _ = planted()
    z, info = cellgraph.harmony(rep, batch, return_info=True)
    assert info["converged"] and info["iterations"] < 10
    assert np.array_equal(z, cellgraph.harmony(rep, batch, max_iterations=10))
    seen = []
    monkeypatch.setattr(eca_harmony, "eharmonize", lambda rep, batch, **kw: (seen.append(kw["max_iterations"]), (rep, {}))[1])
    cellgraph.harmony(rep, batch)
    cellgraph.harmony(rep, batch, max_iterations=7)
    assert seen == [100, 7]


@pytest.mark.skipif(shutil.which("nvidia-smi") is None, reason="no GPU")
def test_harmony_on_the_gpu_agrees_with_the_cpu():
    rep, batch, pop = planted()
    gpu, cpu = cellgraph.harmony_gpu(rep, batch), cellgraph.harmony(rep, batch)
    assert corrected(gpu, rep, batch, pop)
    assert np.linalg.norm(gpu - cpu) / np.linalg.norm(cpu) < 0.05, "the same model; they differ like two seeds"


@pytest.mark.parametrize("threads", [1, 3])  # numba's threads: mean_var's partition of the rows
def test_hvg_is_scanpys_seurat_frame_without_batch(threads, monkeypatch):
    """cellgraph.hvg(X, n) is scanpy's highly_variable_genes(flavor="seurat", inplace=False) frame bit for bit (osp's
    two calls, msp's global one): genes no cell expresses (mean 1e-12, in the bins), a gene with stored zeros only,
    tied dispersions, chunks of rows ending inside the matrix, CSR or dense X, more top genes than genes."""
    import numba

    import cellgraph._hvg

    if threads > numba.config.NUMBA_NUM_THREADS:
        pytest.skip(f"numba has {numba.config.NUMBA_NUM_THREADS} threads")
    rng = np.random.default_rng(1)
    X = rng.poisson(rng.gamma(0.3, 2.0, size=300), size=(250, 300)).astype(np.float32)
    X[:, :15] = 0
    X[:, 50:60] = X[:, 30:40]
    X = sp.csr_matrix(X)
    X.data[X.indices == 20] = 0
    a = ad.AnnData(X)
    sc.pp.normalize_total(a, target_sum=1e4)
    sc.pp.log1p(a)
    monkeypatch.setattr(cellgraph._hvg, "CHUNK_ROWS", 37)
    before = numba.get_num_threads()
    numba.set_num_threads(threads)
    try:
        for n_top in (40, 400):
            ref = sc.pp.highly_variable_genes(a, n_top_genes=n_top, flavor="seurat", inplace=False)
            for x in (a.X, a.X.toarray()):
                pd.testing.assert_frame_equal(cellgraph.hvg(x, n_top).set_axis(ref.index), ref, check_exact=True)
    finally:
        numba.set_num_threads(before)
