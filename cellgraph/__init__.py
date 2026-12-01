"""The embedding, neighbour graph, Leiden clusters, UMAP and cxds doublet scores the kernels compute on the CPU with
brisc (decision 0027): arrays in, arrays out. osp and msp import it (zmip through msp); a GPU worker keeps the RAPIDS
path of its kernel. Every result is deterministic for any number of threads.

graph() returns the graph in scanpy's layout (store() writes it into an AnnData), so PAGA, a Leiden restricted to one
cluster, msp's overcluster and zmip's lineage plan read it unchanged: obsp['distances'] holds each cell's k nearest
neighbours (Euclidean, brisc's IVF search) and obsp['connectivities'] the shared-nearest-neighbour graph (Jaccard),
on which the Leiden clusters are computed."""
import os

import numpy as np
import scipy.sparse as sp

# Below this many cells brisc has too little to work with (its Leiden at resolution 2 put each of 20 cells in a
# cluster of its own and stopped); callers keep their scanpy path, as they do on a GPU worker.
MIN_CELLS = 100


def threads() -> int:
    """The CPUs this process may use (its affinity mask, not the node's core count)."""
    return max(1, len(os.sched_getaffinity(0)))


def _cells(n_obs, X=None, var=None, obs=None, obsm=None):
    import polars as pl
    from brisc import SingleCell

    X = sp.csr_array((n_obs, 1), dtype=np.float32) if X is None else sp.csr_array(X, dtype=np.float32)
    var = pl.DataFrame({"_gene": np.arange(X.shape[1]).astype(str), **(var or {})})
    obs = pl.DataFrame({"_cell": np.arange(n_obs).astype(str), **(obs or {})})
    return SingleCell(X=X, obs=obs, var=var, obsm=obsm or {}, num_threads=threads()).skip_qc()


def pca(counts, hvg, n_comps) -> np.ndarray:
    """PCs of the highly variable genes `hvg` (boolean per gene): counts per 10,000 and log1p, each gene centred and
    scaled to unit variance as Seurat's ScaleData does, then IRLBA. float32, cells x n_comps."""
    s = _cells(counts.shape[0], X=counts, var={"hvg": np.asarray(hvg, dtype=bool)})
    s = s.normalize(QC_column=None, method="logCP10k")
    # match_parallel: one thread computes what several do (brisc's single-thread shortcut changes the rounding)
    s = s.pca(QC_column=None, hvg_column="hvg", num_PCs=int(n_comps), match_parallel=threads() == 1)
    return np.ascontiguousarray(s.obsm["pca"], dtype=np.float32)


def harmony(rep, batch) -> np.ndarray:
    """Harmony (brisc's Harmony2) on the embedding `rep`, one batch label per cell. float32."""
    s = _cells(rep.shape[0], obs={"batch": np.asarray(batch).astype(str)}, obsm={"pca": np.ascontiguousarray(rep, dtype=np.float32)})
    return np.ascontiguousarray(s.harmonize(QC_column=None, batch_column="batch").obsm["harmony"], dtype=np.float32)


def graph(rep, n_neighbors, resolutions=(), umap=True) -> dict:
    """k nearest neighbours of each cell in `rep`, the shared-nearest-neighbour graph, a Leiden clustering per
    resolution (clusters under 5 cells join their nearest larger one) and, with `umap`, a UMAP (min_dist 0.5,
    scanpy's default). Returns distances and connectivities (scipy CSR, cells x cells), labels
    {resolution: (codes, categories)}, umap (cells x 2 float32 or None) and the uns['neighbors'] record."""
    n = rep.shape[0]
    if n < MIN_CELLS:
        raise ValueError(f"cellgraph needs at least {MIN_CELLS} cells, got {n}")
    k = int(min(n_neighbors, n - 1))
    s = _cells(n, obsm={"pca": np.ascontiguousarray(rep, dtype=np.float32)})
    s = s.neighbors(QC_column=None, num_neighbors=k).shared_neighbors(QC_column=None, min_shared_neighbors=min(3, k - 1))
    resolutions = [float(r) for r in resolutions]
    labels = {}
    if resolutions:
        names = ["cluster"] if len(resolutions) == 1 else [f"cluster_{i}" for i in range(len(resolutions))]
        s = s.cluster(QC_column=None, resolution=resolutions if len(resolutions) > 1 else resolutions[0])
        for r, name in zip(resolutions, names, strict=True):
            col = s.obs[name].cast(str).to_numpy()
            cats = sorted(set(col), key=int)
            index = {c: i for i, c in enumerate(cats)}
            labels[r] = (np.array([index[c] for c in col], dtype=np.int32), cats)
    neighbors = s.obsm["neighbors"].astype(np.int64)
    distances = sp.csr_matrix((np.sqrt(np.maximum(s.obsm["distances"], 0)).ravel().astype(np.float32),
                               neighbors.ravel(), np.arange(0, n * k + 1, k)), shape=(n, n))
    connectivities = sp.csr_matrix(s.obsp["shared_neighbors"], dtype=np.float32)
    embedding = np.ascontiguousarray(s.umap(QC_column=None).obsm["umap"], dtype=np.float32) if umap else None
    record = {"connectivities_key": "connectivities", "distances_key": "distances",
              "params": {"n_neighbors": k + 1, "method": "brisc", "metric": "euclidean", "graph": "shared nearest neighbours"}}
    return {"distances": distances, "connectivities": connectivities, "labels": labels, "umap": embedding, "neighbors": record}


def store(ad, g, keys):
    """Write graph()'s result into `ad` in scanpy's layout; `keys` names the obs column of each resolution."""
    import pandas as pd

    ad.obsp["distances"], ad.obsp["connectivities"] = g["distances"], g["connectivities"]
    ad.uns["neighbors"] = g["neighbors"]
    for r, key in keys.items():
        codes, cats = g["labels"][float(r)]
        ad.obs[key] = pd.Categorical.from_codes(codes, cats)
        ad.uns[key] = {"params": {"resolution": float(r), "method": "brisc"}}
    if g["umap"] is not None:
        ad.obsm["X_umap"] = g["umap"]


def doublets(counts) -> tuple[np.ndarray, float]:
    """cxds doublet scores (co-expression of gene pairs rarely seen together) of one library and the threshold brisc
    calls doublets above: the median score of doublets simulated from random pairs of its cells. Returned as the
    highest score of a cell brisc did not call, so score > threshold is exactly its call."""
    s = _cells(counts.shape[0], X=counts).find_doublets(QC_column=None, batch_column=None)
    score = s.obs["doublet_score"].to_numpy().astype(np.float64)
    called = s.obs["doublet"].to_numpy().astype(bool)
    threshold = float(score[~called].max()) if (~called).any() else float(score.min()) - 1.0
    if not np.array_equal(score > threshold, called):
        raise ValueError("cxds calls are not a threshold on its scores")
    return score.astype(np.float32), threshold
