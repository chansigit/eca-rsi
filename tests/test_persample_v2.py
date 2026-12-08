import base64
import io
import json

import anndata as ad
import numpy as np
import pandas as pd
import pytest
from scipy import sparse

from ecarsi.agent.session import reference, verified
from ecarsi.stages.common import sealed
from ecarsi.stages.persample import answer, partition, save_tables, tool
from ecarsi.run_state import file_identity
from ecarsi.sample_mapping import mapping_identity
from ecarsi.files import read, save


def test_partition_preserves_confirmed_string_ids_and_batch_bound(tmp_path, monkeypatch):
    from ecarsi.stages import upstream
    monkeypatch.setattr(upstream, "verify_snapshots", lambda *a: None)
    folder = tmp_path / "unit/input"
    folder.mkdir(parents=True)
    obs = pd.DataFrame({"source_unit": ["source"] * 4, "eca_source_cell_id": ["001", "002", "003", "004"]},
                       index=["001", "002", "003", "004"])
    data = ad.AnnData(sparse.eye(4, format="csr"), obs=obs)
    data.layers["counts"] = data.X.copy()
    data.write_h5ad(folder / "organized.h5ad")
    table = pd.DataFrame({"eca_sample_id": ["a", "a", "b", "b"], "excluded_reason": [""] * 4}, index=obs.index)
    table.to_csv(folder / "mapping.csv.gz")
    save(folder / "manifest.json", {"identity": file_identity(folder / "organized.h5ad"),
        "sample_mapping": {"path": "mapping.csv.gz", "identity": file_identity(folder / "mapping.csv.gz"),
                           "mapping_identity": mapping_identity(table), "decision": {}}})
    spec = {"unit": str(folder.parent), "input_manifest": reference(folder / "manifest.json"), "run_id": "test",
            "batch_size": 1, "max_batch_bytes": 2**20, "config": {}}
    found = []
    for offset in (0, 1):
        dest = tmp_path / str(offset)
        dest.mkdir()
        partition(spec, offset, dest)
        result = read(dest / "partition.json")
        assert result["total_samples"] == 2 and result["next_offset"] == offset + 1
        assert len(result["entries"]) == 1
        bundle = verified(result["entries"][0]["bundle"])
        ids = pd.read_csv(bundle["files"]["input_cells.csv.gz"]["path"], dtype=str)
        found.extend(ids.cell_id)
        assert list(ids.source_cell_id) == list(ids.cell_id)
    assert found == ["001", "002", "003", "004"]


@pytest.mark.parametrize("tables", [False, True])  # True: the tables of 0.5.4; False: a state written before them
def test_annotation_evidence_and_refinement_are_immutable_versions(tmp_path, monkeypatch, tables):
    from osp import annotate
    folder = tmp_path / "computed"
    folder.mkdir()
    obs = pd.DataFrame({"leiden_r1": pd.Categorical(["0"] * 6), "total_counts": [10.] * 6},
                       index=[f"00{i}" for i in range(6)])
    data = ad.AnnData(sparse.csr_matrix(np.ones((6, 3))), obs=obs,
                     var=pd.DataFrame(index=["CD3D", "MS4A1", "LYZ"]))
    data.write_h5ad(folder / "clustered.h5ad")
    (folder / "figures").mkdir()
    (folder / "figures/umap_clusters_leiden_r1.png").write_bytes(base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aMZkAAAAASUVORK5CYII="))
    for index in range(7):
        (folder / f"figures/qc_violin_{index}.png").write_bytes((folder / "figures/umap_clusters_leiden_r1.png").read_bytes())
    (folder / "de_top_genes_leiden_r1.csv").write_text("cluster,gene\n0,CD3D\n")
    bundle = sealed(folder, tmp_path / "bundle.json", sample="a")
    original = reference(folder / "clustered.h5ad")
    state = {"bundle": bundle, "data": original, "key": "leiden_r1", "version": 0,
             "seen": {"figures": [], "tables": [], "genes": False, "qc": False}}
    if tables:
        (tmp_path / "compute").mkdir()
        state["tables"] = save_tables(data, "leiden_r1", tmp_path / "compute")
    reads, read_h5ad = [], ad.read_h5ad
    monkeypatch.setattr(ad, "read_h5ad", lambda *a, **k: reads.append(a) or read_h5ad(*a, **k))
    counter = 0

    def invoke(name, arguments):
        nonlocal state, counter
        dest = tmp_path / ("tool-" + str(counter))
        counter += 1
        dest.mkdir()
        save(dest / "before.json", state)
        save(dest / "arguments.json", arguments)
        tool(name, dest / "before.json", dest / "arguments.json", dest)
        result = read(dest / "result.json")
        state = verified(result["state"])
        return result

    assert "Read all required" in invoke("submit_annotation", {"proposal_json": "{}", "version": 0})["error"]
    figures = invoke("read_evidence", {"kind": "figures", "offset": 0})
    assert len(figures["images"]) == 8 and figures["next_offset"] is None
    assert figures["images"][0].startswith("data:image/png;base64,")
    assert "fixed pages" in invoke("read_evidence", {"kind": "figures", "offset": 1})["error"]
    invoke("read_evidence", {"kind": "tables", "offset": 0})
    invoke("check_genes", {"genes": ["CD3D"]})
    invoke("check_qc_scores", {})

    def invalid_refinement(data, key, cluster, resolution, new_key):
        data.obs[new_key] = ["singleton"] * len(data)
        raise ValueError("DEG cannot compare singleton groups")
    monkeypatch.setattr(annotate, "_subcluster_once", invalid_refinement)
    assert "singleton" in invoke("subcluster", {"cluster": "0", "resolution": 1.0})["error"]
    assert state["version"] == 0 and state["key"] == "leiden_r1"
    assert reference(folder / "clustered.h5ad") == original

    def refine(data, key, cluster, resolution, new_key):
        data.obs[new_key] = pd.Categorical(["0,0"] * 3 + ["0,1"] * 3)
        return 2, "two subclusters"
    monkeypatch.setattr(annotate, "_subcluster_once", refine)
    invoke("subcluster", {"cluster": "0", "resolution": 1.0})
    assert state["version"] == 1 and state["key"] == "ann_sub1"
    assert not state["seen"]["genes"] and not state["seen"]["qc"]
    assert reference(folder / "clustered.h5ad") == original
    assert "obsolete" in invoke("submit_annotation", {"proposal_json": "{}", "version": 0})["error"]
    invoke("check_genes", {"genes": ["CD3D"]})
    invoke("check_qc_scores", {})
    proposal = {"clusters": [{"cluster": c, "label_coarse": "T", "label_fine": "T", "confidence": "low",
                              "evidence_genes": ["CD3D"], "doubts": "test"} for c in ("0,0", "0,1")], "qc_actions": []}
    result = invoke("submit_annotation", {"proposal_json": json.dumps(proposal), "version": 1})
    assert result["accepted"] and result["proposal"]["cluster_key"] == "ann_sub1"
    assert len(reads) == (2 if tables else 9)  # with tables only the two subcluster calls read the clustering


def test_tables_answer_as_the_clustering_does(tmp_path):
    from osp.api import gene_table, qc_table, validate_proposal
    rng = np.random.default_rng(0)
    X = sparse.random(60, 5, density=0.4, format="csr", random_state=1, dtype=np.float32)
    X.data = np.round(X.data * 8) / 4  # quarters: float32 and float64 means agree to the last digit
    obs = pd.DataFrame({"leiden_r1": pd.Categorical(rng.choice(["0", "1", "10", "2"], 60)),
                        "total_counts": rng.integers(500, 5000, 60).astype(float),
                        "n_genes_by_counts": rng.integers(200, 2000, 60), "pct_counts_mt": rng.random(60) * 10,
                        "batch": pd.Categorical(["b"] * 60)}, index=[f"c{i}" for i in range(60)])
    data = ad.AnnData(X, obs=obs, var=pd.DataFrame(index=["CD3D", "MS4A1", "LYZ", "Nkg7", "GNLY"]))
    state = {"key": "leiden_r1", "tables": save_tables(data, "leiden_r1", tmp_path)}
    genes = ["cd3d", "NKG7", "LYZ", "NOPE"]
    assert answer("check_genes", state, {"genes": genes}) == gene_table(data, genes, "leiden_r1")
    assert answer("check_genes", state, {"genes": ["NOPE"]}) == gene_table(data, ["NOPE"], "leiden_r1")
    assert answer("check_qc_scores", state, {}) == qc_table(data, "leiden_r1")
    action = {"cluster": "1", "scope": "cells", "action": "flag", "reason": "low_quality", "note": ""}
    proposal = {"clusters": [{"cluster": "0", "label_coarse": "T", "label_fine": "T", "confidence": "low",
                              "evidence_genes": ["CD3D"], "doubts": ""}, {"cluster": "9"}],
                "qc_actions": [{**action, "metric": m} for m in ("total_counts", "batch", "absent", "n_genes_by_counts")]}
    problems = answer("submit_annotation", state, {"proposal": proposal})
    assert problems and problems == validate_proposal(proposal, sorted(set(obs["leiden_r1"].astype(str))), obs)


def test_large_figures_reach_the_model_as_a_palette_png(tmp_path):
    from PIL import Image
    from ecarsi.stages.common import png_url
    rng = np.random.default_rng(0)
    Image.fromarray(rng.integers(0, 255, (600, 600, 4), dtype=np.uint8), "RGBA").save(tmp_path / "big.png")
    Image.new("RGB", (8, 8)).save(tmp_path / "small.png")
    big = base64.b64decode(png_url(tmp_path / "big.png").split(",", 1)[1])
    assert len(big) < (tmp_path / "big.png").stat().st_size and Image.open(io.BytesIO(big)).size == (600, 600)
    assert base64.b64decode(png_url(tmp_path / "small.png").split(",", 1)[1]) == (tmp_path / "small.png").read_bytes()


def test_figures_above_the_provider_pixel_limit_are_scaled_to_fit(tmp_path, monkeypatch):
    from PIL import Image
    from ecarsi.stages import common
    monkeypatch.setattr(common, "MAX_IMAGE_PIXELS", 10_000)
    Image.new("RGB", (100, 300), "white").save(tmp_path / "tall.png")  # small in bytes, too many pixels
    width, height = Image.open(io.BytesIO(base64.b64decode(common.png_url(tmp_path / "tall.png").split(",", 1)[1]))).size
    assert width * height <= 10_000 and (width, height) == (57, 173)
