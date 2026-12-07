"""Cluster Annotations: PAGA neighbours, global and local DEG tables at the
r1.0 / r2.0 resolutions, and the dissociation-stress signature check."""

from __future__ import annotations

import logging
import os

import numpy as np
import pandas as pd
import cellgraph
from genesets import is_mito, is_stress

from ..compute import gpu_requested, resolve_endpoint

log = logging.getLogger(__name__)

# The dissociation-stress panel and the mitochondrial genes come from genesets (decision 0020): one panel with osp's
# dissociation_score, matched in any species of its table without knowing the dataset's.
STRESS_HIT_THRESHOLD = 3  # a cluster is "stress" if MORE than this many top genes hit
STRESS_CHECK_TOP_N = 10  # matches what the report displays, independent of top_n_de
# Mitochondrial genes are their own axis (owner, 2026-10-06): a SMALL cluster whose top genes against its local
# siblings include more than STRESS_HIT_THRESHOLD mitochondrial genes is "mito", as a stress cluster is. Local view only:
# against the whole dataset a cell type with a naturally high mitochondrial fraction would qualify. Small = under
# MITO_SMALL_FRAC of its siblings' pooled cells, the share msp's minor-sibling fragments use (BIG_SIBLING_FRAC).
MITO_SMALL_FRAC = 0.25
MIN_DE_GROUP_SIZE = 10  # clusters smaller than this are excluded from DE comparisons
# (both global one-vs-rest and local vs-PAGA-neighbors views)


def _is_stress_gene(symbol) -> bool:
    return is_stress(symbol)


def _stress_hits(names) -> list[str]:
    return [n for n in names if _is_stress_gene(n)]


def _mito_hits(names) -> list[str]:
    return [n for n in names if is_mito(n)]


def _stress_row(key, cluster, view, names, small=False, stress=True) -> dict:
    """One stress_clusters.csv row: the stress-gene and the mitochondrial gene hits among a view's top genes."""
    hits, mito = _stress_hits(names), _mito_hits(names)
    return {"key": key, "cluster": cluster, "view": view, "n_hits": len(hits), "hit_genes": "|".join(hits),
            "stress": stress and len(hits) > STRESS_HIT_THRESHOLD, "n_mito_hits": len(mito), "mito_genes": "|".join(mito),
            "mito": view == "local" and small and len(mito) > STRESS_HIT_THRESHOLD}


def save_deg_input(data, directory):
    """Shared read-only expression buffers; comparisons need no counts or graphs."""
    import anndata as an
    from pathlib import Path
    from scipy import sparse
    directory = Path(directory)
    directory.mkdir()
    if sparse.issparse(data.X):
        matrix = data.X.tocsr()
        for name in ("data", "indices", "indptr"):
            np.save(directory / (name + ".npy"), getattr(matrix, name))
    else:
        np.save(directory / "matrix.npy", data.X)
    an.AnnData(obs=data.obs.copy(), var=data.var.copy(),
               uns={"log1p": dict(data.uns.get("log1p", {}))}).write_h5ad(directory / "metadata.h5ad")


def load_deg_input(directory):
    import anndata as an
    from pathlib import Path
    from scipy import sparse
    directory = Path(directory)
    meta = an.read_h5ad(directory / "metadata.h5ad")
    if (directory / "matrix.npy").exists():
        matrix = np.load(directory / "matrix.npy", mmap_mode="r")
    else:
        matrix = sparse.csr_matrix(tuple(np.load(directory / (n + ".npy"), mmap_mode="r")
                                         for n in ("data", "indices", "indptr")), shape=meta.shape, copy=False)
    return an.AnnData(X=matrix, obs=meta.obs, var=meta.var, uns=meta.uns)


def prepare_deg(X, var_names, labels, log1p, rep, keys, gpu=False):
    """Freeze the eligible population, rebuild its graph and define comparisons."""
    import anndata as an
    import scanpy as sc  # here, not at the top: a DEG request (compute_deg, load_deg_input) needs no scanpy

    neighbors = sc.pp.neighbors
    if gpu:
        import rapids_singlecell as rsc
        neighbors = rsc.pp.neighbors
    obs = pd.DataFrame(
        {k: pd.Categorical.from_codes(*labels[k]) for k in keys}, index=pd.RangeIndex(X.shape[0]).astype(str)
    )
    ad_excl = an.AnnData(X=X, obs=obs, var=pd.DataFrame(index=pd.Index(var_names)), uns={"log1p": dict(log1p)})
    if rep is not None:
        ad_excl.obsm["X_pca_harmony"] = rep
    cpu = not gpu and rep is not None and ad_excl.n_obs >= cellgraph.MIN_CELLS  # cellgraph, decision 0027
    log.info("== cluster annotations: neighbors on the excluded subset" + (" [gpu]" if gpu else " [cellgraph]" if cpu else ""))
    if cpu:
        g = cellgraph.graph(rep, 15, umap=False)
        ad_excl.obsp["distances"], ad_excl.obsp["connectivities"] = g["distances"], g["connectivities"]
        ad_excl.uns["neighbors"] = g["neighbors"]
    elif ad_excl.n_obs > 2:
        neighbors(ad_excl, use_rep="X_pca_harmony")

    # phase 1 (sequential, cheap): PAGA + neighbour tables + the task list
    plan, paga, skipped = [], {}, {}  # per key: dict(key, cats, valid_groups, top3)
    for key in keys:
        log.info(f"== cluster annotations on {key}")
        cats = list(ad_excl.obs[key].cat.categories)
        if ad_excl.n_obs > 2 and len(cats) > 1:
            sc.tl.paga(ad_excl, groups=key)
            conn = ad_excl.uns["paga"]["connectivities"].toarray()
        else:
            conn = np.zeros((len(cats), len(cats)))

        top3, neighbor_rows = {}, []
        for i, c in enumerate(cats):
            order = np.argsort(conn[i])[::-1]
            picked = [cats[j] for j in order if j != i and conn[i, j] > 0][:3]
            top3[c] = picked
            for rank, nb in enumerate(picked, start=1):
                neighbor_rows.append(
                    {
                        "cluster": c,
                        "neighbor": nb,
                        "rank": rank,
                        "connectivity": round(float(conn[i, cats.index(nb)]), 4),
                    }
                )
        paga[key] = neighbor_rows

        # wilcoxon needs >=2 cells per group to run at all, but a cluster that
        # tiny (can survive this far when it's PAGA-connected enough not to get
        # merged) doesn't give trustworthy DE either; require MIN_DE_GROUP_SIZE
        sizes = ad_excl.obs[key].value_counts()
        valid_groups = [c for c in cats if sizes.get(c, 0) >= MIN_DE_GROUP_SIZE
                        and ad_excl.n_obs - sizes.get(c, 0) >= 2]
        skipped[key] = [c for c in cats if c not in valid_groups]
        if not valid_groups:
            continue
        plan.append({"key": key, "cats": cats, "valid": valid_groups, "top3": top3,
                     "sizes": {c: int(sizes.get(c, 0)) for c in cats}})

    return ad_excl, {"paga": paga, "skipped": skipped, "plan": plan}


def compute_deg(ad_excl, items, top_n=None):
    """Every comparison of the plan items (resolutions) given, on eca-deg in one call (cellgraph.wilcoxon_sets,
    decision 0031): per item {None: the global table (each valid cluster against the rest), cluster: its local table
    (against its PAGA neighbours, pooled), or None for a cluster without neighbours or under MIN_DE_GROUP_SIZE cells};
    each cluster's top_n genes, or all. Every gene is tested and pvals_adj is corrected over all of them; the input is
    not changed."""
    columns, sets, locals_ = {"pct_nz_group": "pct1", "pct_nz_reference": "pct2"}, [], []
    for item in items:
        labels = ad_excl.obs[item["key"]]
        sizes = labels.value_counts()
        local = [(c, item["top3"].get(c, [])) for c in item["cats"]]
        local = [(c, neighbors) for c, neighbors in local if neighbors and sizes.get(c, 0) >= MIN_DE_GROUP_SIZE]
        sets.append((labels, [(c, None) for c in item["valid"]] + local))
        locals_.append(local)
    tables = cellgraph.wilcoxon_sets(ad_excl.X, sets, names=ad_excl.var_names, top_n=top_n) if sets else []
    out = []
    for item, local, table in zip(items, locals_, tables, strict=True):
        table, n = table.rename(columns=columns), len(item["valid"])
        frames = {c: None for c in item["cats"]}
        frames[None] = table[table["comparison"] < n].drop(columns="comparison").reset_index(drop=True)
        parts = dict(list(table[table["comparison"] >= n].groupby("comparison", sort=False)))
        for i, (c, neighbors) in enumerate(local):
            frames[c] = parts[n + i].drop(columns="comparison").reset_index(drop=True).assign(neighbors="|".join(neighbors))
        out.append(frames)
    return out


def _compute_de(X, var_names, labels, log1p, rep, keys, gpu=False):
    """Legacy combined endpoint: the plan and every comparison in one call."""
    ad_excl, out = prepare_deg(X, var_names, labels, log1p, rep, keys, gpu=gpu)
    out["results"] = []
    for item, frames in zip(out["plan"], compute_deg(ad_excl, out["plan"]), strict=True):
        out["results"].append((item["key"], "global", None, frames[None]))
        out["results"] += [(item["key"], "local", c, frames[c]) for c in item["cats"]]
    return out


def _cluster_annotations(ad, remove_mask, leiden_keys, resolutions, outdir, top_n_de=50):
    """Cluster Annotations: for the r1.0 and r2.0 leiden clusterings, two DE
    views per cluster — global (one-vs-rest, as before) and local (one-vs-
    its-top-3-PAGA-neighbors, pooled). remove_mask (see
    _preannotation_removal, the union of minor_sibling_qc fragments and
    cell-level doublet/ambient outliers) is excluded from BOTH views (and
    from the PAGA graph itself) — this is a computation-only exclusion, msp
    never drops cells from ad or the written h5ad.

    Each (key, cluster) is also checked for a dissociation-stress signature
    (genesets.is_stress) among its top STRESS_CHECK_TOP_N genes, in each view
    separately, and in its local view, if it is small next to its siblings,
    for a mitochondrial one (genesets.is_mito) — if EITHER hits the threshold, the
    whole (key, cluster) is recommend_removal, written to stress_clusters.csv. Same rule as everywhere else in msp:
    propose, never remove cells directly.

    The Wilcoxon tests run on eca-deg (compute_deg): every comparison of both
    resolutions in one pass over the matrix, on the CPUs of the task, also
    on a GPU worker."""
    keep_mask = ~remove_mask
    n_excluded = int((~keep_mask).sum())
    ad_excl = ad[keep_mask].copy()
    log.info(
        f"== cluster annotations: excluding {n_excluded} recommend_removal cells ({ad_excl.n_obs}/{ad.n_obs} remain)",
    )

    res_to_key = dict(zip(resolutions, leiden_keys, strict=True))
    target = [(r, res_to_key[r]) for r in (1.0, 2.0) if r in res_to_key]
    if not target:
        log.warning("== cluster annotations: neither r1.0 nor r2.0 in resolutions — skipping")
        return

    # phases 1+2 run as one ComputeEndpoint task on arrays only (see
    # pipeline._run_harmony); categoricals travel as (codes, categories).
    # ponytail: ships the whole log-normalized X of the survivors through the
    # endpoint (~1 GB at 60k cells); stage a file path instead if a remote pool
    # ever makes that transfer the bottleneck.
    keys = [key for _, key in target]
    labels = {k: (ad_excl.obs[k].cat.codes.to_numpy(), list(ad_excl.obs[k].cat.categories)) for k in keys}
    rep = ad_excl.obsm.get("X_pca_harmony", None)
    gpu = gpu_requested()
    with resolve_endpoint() as ep:
        out = ep.submit(
            _compute_de,
            ad_excl.X,
            list(ad_excl.var_names),
            labels,
            dict(ad_excl.uns.get("log1p", {})),
            rep,
            keys,
            gpu=gpu,
            tier="gpu" if gpu else "cpu",
        ).result()
    write_deg_results(out, keys, outdir, top_n_de)


def write_deg_results(out, keys, outdir, top_n_de=50, stress=True):
    """Single writer for legacy and scheduled comparison outputs. stress=False (cross-sample, #68) keeps the
    stress-gene hits in stress_clusters.csv for reading but marks no cluster stress: a stress state is defined
    against cells of the same type, which a cross-lineage comparison cannot give. The mito rule stays."""
    plan, results = out["plan"], out["results"]
    for key in keys:
        # Keep the existing columns even when this graph has no positive edges.
        pd.DataFrame(out["paga"][key], columns=["cluster", "neighbor", "rank", "connectivity"]).to_csv(
            os.path.join(outdir, f"paga_neighbors_{key}.csv"), index=False
        )
        if out["skipped"][key]:
            log.info(
                f"== cluster annotations: skipping global DE for undersized "
                f"(<{MIN_DE_GROUP_SIZE} cells) cluster(s) {out['skipped'][key]} in {key}",
            )

    # phase 3 (sequential): write tables + stress rows in the old loop's order
    stress_rows = []
    for item in plan:
        key = item["key"]
        gdf = next(res for k, view, c, res in results if k == key and view == "global")
        gdf.groupby("group", observed=True).head(top_n_de).reset_index(drop=True).to_csv(
            os.path.join(outdir, f"deg_global_{key}.csv"), index=False
        )
        for c, sub in gdf.groupby("group", observed=True).head(STRESS_CHECK_TOP_N).groupby("group", observed=True):
            stress_rows.append(_stress_row(key, c, "global", sub["names"].tolist(), stress=stress))
        sizes = item.get("sizes", {})  # a plan made before the mito axis has none: no cluster counts as small
        local_rows = []
        for k, view, c, ldf in results:
            if k != key or view != "local" or ldf is None:
                continue
            siblings = sum(sizes.get(n, 0) for n in item["top3"].get(c, []))
            small = c in sizes and sizes[c] < MITO_SMALL_FRAC * siblings
            stress_rows.append(_stress_row(key, c, "local", ldf.head(STRESS_CHECK_TOP_N)["names"].tolist(), small, stress))
            local_rows.append(ldf.head(top_n_de))
        if local_rows:
            pd.concat(local_rows, ignore_index=True).to_csv(os.path.join(outdir, f"deg_local_{key}.csv"), index=False)

    if stress_rows:
        stress_df = pd.DataFrame(stress_rows)
        # a cluster is recommend_removal overall if EITHER its global or its
        # local view hit the stress threshold, or its local view the mito one — not judged per-view
        overall = (
            (stress_df["stress"] | stress_df["mito"]).groupby([stress_df["key"], stress_df["cluster"]])
            .any()
            .rename("recommend_removal")
            .reset_index()
        )
        stress_df = stress_df.merge(overall, on=["key", "cluster"])
        stress_df.to_csv(os.path.join(outdir, "stress_clusters.csv"), index=False)
        n_removal = int(overall["recommend_removal"].sum())
        log.info(
            f"== cluster annotations: {n_removal}/{len(overall)} (key, cluster) pairs "
            f"recommend_removal (stress or mitochondrial signature)",
        )
