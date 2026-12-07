"""Source-scoped experiment partitions, explicit cross-file merges and pool checks."""
from __future__ import annotations

import re
from pathlib import Path

from . import layout as L
from .run_state import digest, file_identity, read_json

SAMPLE_KEY = "eca_sample_id"
# `batch_key: false` declares the unit one batch: every cell gets this column with one value, so MSP and
# ZMIP skip Harmony and the per-batch HVG vote (they correct only across two or more batch values)
SINGLE_BATCH_COLUMN, SINGLE_BATCH = "eca_batch", "single_batch"
# A sample above this many cells runs per-sample QC as chunks (decision 0016): one OSP compute and one
# agent session per chunk, each inside the default 8 GiB (an 89k-nucleus PanSci sample peaked at 24.7 GiB).
# The chunks keep their sample as the batch. Sample map `chunk_cells` overrides it.
CHUNK_CELLS = 20000
CHUNK = re.compile(r"\.chunk\d+$")  # generated sample IDs end in a digest; merge IDs must not end like this


BLANK_REASON = "eca-pp-blank-sample"  # cells ECA-PP's sample column leaves blank


def normalize(values):
    """Strings stripped; empty and NA spellings become missing."""
    s = values.astype("string").str.strip()
    return s.mask(s.str.lower().isin(("", "na", "n/a", "nan", "none", "null", "<na>", "missing")))


def _validate_sample_column(decision: dict, profile: dict, *, allow_unknown: bool = False,
                            allow_na: bool = False) -> str | None:
    """None if valid, else a problem description (fix-and-resubmit style)."""
    if not isinstance(decision, dict) or "sample_column" not in decision:
        return "decision must contain sample_column"
    col = decision.get("sample_column")
    if not isinstance(decision.get("rationale"), str) or not decision["rationale"].strip():
        return "experiment decision requires a rationale"
    if col is None:
        if allow_unknown and decision.get("confirmed_single") is False:
            return None  # valid uncertainty; execution still requires an explicit partition
        return None if decision.get("confirmed_single") is True else "unknown grouping is not a confirmed single experiment"
    if not isinstance(col, str) or col in ("source_unit", "eca_source_cell_id", "eca_pp_cell_type", SAMPLE_KEY):
        return "sample_column must be an experiment column, not a bookkeeping/cell-type column"
    info = profile["obs_columns"].get(col)
    if info is None:
        return f"picked obs column {col!r}, which does not exist"
    if info["n_unique"] < 1:
        return f"sample column {col!r} has {info['n_unique']} levels — implausible for 10x runs"
    if info.get("n_na", 0) > 0 and not allow_na:
        # a column that leaves cells unassigned is not a partition: those
        # cells would become a bogus "nan" sample (the silent-garbage trap);
        # an explicit sample-map may opt in with missing_as
        return f"sample column {col!r} leaves {info['n_na']} cells NA — not a valid partition"
    return None


def read_cell_table(path):
    """Preserve numeric-looking cell labels, including leading zeros."""
    import pandas as pd
    table = pd.read_csv(path, dtype=str, keep_default_na=False)
    return table.set_index(table.columns[0])


def obs_profile(obs) -> dict:
    cols = {}
    for col in obs:
        s = normalize(obs[col])
        counts = s.value_counts()
        cols[str(col)] = {
            "dtype": str(obs[col].dtype), "n_unique": len(counts), "n_na": int(s.isna().sum()),
            "value_counts": {str(k): int(v) for k, v in counts.head(50).items()},
            "group_sizes": {"min": int(counts.min()), "max": int(counts.max()),
                            "median": float(counts.median())} if len(counts) else {},
            "values_truncated": len(counts) > 50,
        }
    return {"n_obs": len(obs), "obs_columns": cols}


def build_mapping(h5ad: Path, unit: Path | None, spec: dict | None,
                  column: str | None = None, single: bool = False):
    from . import policies as P
    import anndata as ad
    import pandas as pd

    a = ad.read_h5ad(h5ad, backed="r")
    try:
        obs = a.obs.copy()
    finally:
        a.file.close()
    if not obs.index.is_unique or len(obs) == 0:
        raise ValueError("sample mapping requires nonempty unique cell IDs")
    if "source_unit" in obs and normalize(obs["source_unit"]).isna().any():
        raise ValueError("missing source identity")
    sources = obs["source_unit"].astype(str) if "source_unit" in obs else pd.Series("input", index=obs.index)
    original_ids = obs["eca_source_cell_id"].astype(str) if "eca_source_cell_id" in obs else obs.index.to_series()
    upstream = read_json(L.input_manifest(unit)).get("upstream", {}) if unit and L.input_manifest(unit).is_file() else {}
    if spec is not None:
        P.check_spec_keys(spec)
        if set(spec.get("sources", {})) != set(sources):
            raise ValueError("sample-map sources must exactly cover this analysis unit's sources")
    if single and sources.nunique() != 1:
        raise ValueError("--single-sample requires one source; cross-source pooling needs sample-map merges with evidence")
    table = pd.DataFrame({"source_unit": sources, "source_cell_id": original_ids})
    table["source_value"] = ""
    table[SAMPLE_KEY] = ""
    # policy exclusions come first: excluded cells never reach a profile,
    # a partition or an OSP subset, and stay in the table with their reason
    excluded = pd.Series("", index=obs.index, dtype=object)
    rules = P.apply_rules(obs, spec.get("exclude_cells", []), excluded, "sample_map") if spec else []
    decisions, groups = {}, {}
    for source in sorted(sources.unique()):
        if spec is not None:
            decision = spec["sources"][source]
        elif column is not None:
            decision = {"sample_column": column, "rationale": "explicit --sample-column"}
        elif single:
            decision = {"sample_column": None, "confirmed_single": True, "rationale": "explicit --single-sample"}
        else:
            raise ValueError("a sample mapping needs a spec, a sample column or a single sample")
        if spec is not None and decision.get("drop_blank"):
            # ECA-PP's sample column leaves a few cells blank (upstream.ECA_PP_BLANK_MAX, #56): dropped like a rule
            col = decision["sample_column"]
            m = (sources == source) & excluded.eq("") & normalize(obs[col]).isna()
            excluded[m] = BLANK_REASON
            rules.append({"blank": [col], "reason": BLANK_REASON, "proposed_by": "eca_pp", "n_cells": int(m.sum()),
                          "rationale": f"{source}: ECA-PP's sample column leaves these cells blank"})
        part = obs.loc[(sources == source) & excluded.eq("")]
        if part.empty:
            raise ValueError(f"{source}: exclude_cells removed every cell of the source")
        evidence = upstream.get(source, {})
        profile = obs_profile(part)
        profile.update(source=source, upstream=evidence)
        derive = decision.get("derive_from_cell_id") if spec is not None else None
        missing_as = decision.get("missing_as") if spec is not None else None
        if derive is not None:
            # explicit spec only: the library name lives in the original cell ID
            # (e.g. "AdultBrain_1.<barcode>") and no obs column carries it
            if not isinstance(derive, str) or re.compile(derive).groups != 1:
                raise ValueError(f"{source}: derive_from_cell_id must be a regex with exactly one capture group")
            if not str(decision.get("rationale", "")).strip():
                raise ValueError(f"{source}: experiment decision requires a rationale")
            decision = {**decision, "sample_column": None}
            col = None
        else:
            if missing_as is not None and (not isinstance(missing_as, str) or not missing_as.strip()):
                raise ValueError(f"{source}: missing_as must be a non-empty label")
            problem = _validate_sample_column(decision, profile, allow_na=missing_as is not None)
            if problem:
                raise ValueError(f"{source}: {problem}")
            col = decision["sample_column"]

        def partition(frame, ids):
            if derive is not None:
                got = ids.astype(str).str.extract(derive, expand=False)
                if got.isna().any():
                    raise ValueError(f"{source}: derive_from_cell_id does not match {int(got.isna().sum())} cell IDs")
                return got
            if col is None:
                return pd.Series("all", index=frame.index)
            v = normalize(frame[col])
            return v.fillna(missing_as) if missing_as is not None else v

        values = partition(part, original_ids.loc[part.index])
        if values.isna().any():
            raise ValueError(f"{source}: sample partition contains missing values")
        # Full source metadata is saved before organ filtering. Check exact
        # original IDs, so a library split between tissues cannot run QC twice.
        if evidence:
            path = L.input_manifest(unit).parent / evidence["dir"] / "source_obs.csv.gz"
            if file_identity(path) != evidence["source_obs_identity"]:
                raise ValueError(f"source metadata snapshot changed: {source}")
            full = read_cell_table(path)
            full_values = partition(full, full.index.to_series())
            gone = set(original_ids[(sources == source) & excluded.ne("")])  # policy-excluded, by original ID
            for value in values.unique():
                expected = set(full.index[full_values == value]) - gone
                actual = set(original_ids.loc[values.index[values == value]])
                if expected != actual:
                    raise ValueError(f"{source}/{value}: organize split an experiment across units; complete-pool QC is required")
        for value in sorted(values.unique()):
            pair = source, str(value)
            def safe(s):
                return re.sub(r"[^A-Za-z0-9._-]+", "_", str(s))[:50]
            sid = f"{safe(source)}__{safe(value)}__{digest(pair)[:10]}"
            groups[pair] = sid
            idx = values.index[values == value]
            table.loc[idx, "source_value"] = str(value)
            table.loc[idx, SAMPLE_KEY] = sid
        decisions[source] = decision
    assigned, merge_ids = set(), set()
    for merge in (spec or {}).get("merges", []):
        sid = merge.get("sample_id")
        if (not isinstance(sid, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,119}", sid)
                or CHUNK.search(sid) or not str(merge.get("evidence", "")).strip()):
            raise ValueError("cross-source merge needs sample_id and positive experiment evidence")
        if sid in merge_ids or sid in groups.values():
            raise ValueError(f"duplicate/colliding merged sample_id: {sid}")
        members = [(m["source"], str(m["value"])) for m in merge.get("members", [])]
        if len(members) < 2 or len(set(members)) != len(members):
            raise ValueError("merge requires at least two distinct source/value members")
        for pair in members:
            if pair not in groups or pair in assigned:
                raise ValueError(f"unknown or multiply merged source group: {pair}")
            table.loc[table[SAMPLE_KEY] == groups[pair], SAMPLE_KEY] = sid
            assigned.add(pair)
        merge_ids.add(sid)
    kept = table[SAMPLE_KEY].ne("")
    if table[kept].duplicated([SAMPLE_KEY, "source_cell_id"]).any():
        raise ValueError("a merged experiment contains repeated original cell IDs; resolve overlapping source cells first")
    table["excluded_reason"] = excluded.reindex(table.index).fillna("")
    chunks = chunk(table, kept, (spec or {}).get("chunk_cells", CHUNK_CELLS))
    decision = {"sources": decisions, "merges": (spec or {}).get("merges", []), "exclude_cells": rules}
    if chunks:
        decision["chunks"] = chunks
    if spec is not None and spec.get("batch_key") is False:
        if SINGLE_BATCH_COLUMN in obs.columns:
            raise ValueError(f"batch_key false needs the obs column {SINGLE_BATCH_COLUMN!r}, which the input already has")
        decision["batch_key"] = {"column": SINGLE_BATCH_COLUMN, "single": True, "n_filled": 0,
                                 "of_sample": {str(s): SINGLE_BATCH for s in table.loc[kept, SAMPLE_KEY].unique()}}
    elif spec is not None and spec.get("batch_key") is not None:
        decision["batch_key"] = P.resolve_batch_key(obs[kept.to_numpy()], table.loc[kept, SAMPLE_KEY], spec["batch_key"])
    elif chunks:
        # batch = sample, as without a batch_key; the chunks of a sample are one batch
        if SINGLE_BATCH_COLUMN in obs.columns:
            raise ValueError(f"chunked samples need the obs column {SINGLE_BATCH_COLUMN!r}, which the input already has")
        parent = {c: sid for sid, names in chunks.items() for c in names}
        decision["batch_key"] = {"column": SINGLE_BATCH_COLUMN, "n_filled": 0,
                                 "of_sample": {str(s): parent.get(s, s) for s in table.loc[kept, SAMPLE_KEY].unique()}}
    return table, decision


def chunk(table, kept, size: int) -> dict:
    """Split every sample above `size` cells into ceil(n / size) chunks, in place, by a stable hash of
    the original cell ID; {sample: [chunk IDs]}.
    ponytail: random chunks; chunk by round-1 well if doublet rates ever ask for it."""
    import numpy as np
    import pandas as pd

    if not isinstance(size, int) or isinstance(size, bool) or size < 1000:
        raise ValueError("chunk_cells must be an integer of at least 1000")
    out = {}
    for sid, n in table.loc[kept, SAMPLE_KEY].value_counts().items():
        k = -(-int(n) // size)
        if k < 2:
            continue
        rows = table.index[table[SAMPLE_KEY] == sid]
        ids = (table.loc[rows, "source_unit"].astype(str) + "\t" + table.loc[rows, "source_cell_id"].astype(str))
        part = pd.util.hash_array(ids.to_numpy(dtype=object)) % np.uint64(k)
        names = np.array([f"{sid}.chunk{j + 1:02d}" for j in range(k)])
        table.loc[rows, SAMPLE_KEY] = names[part.astype(np.int64)]
        out[str(sid)] = sorted(set(names[part.astype(np.int64)]))
    return out


def mapping_identity(table) -> str:
    return digest([[str(idx), *map(str, row)] for idx, row in zip(table.index, table.to_numpy())])
