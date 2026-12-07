"""Versioned zoom-in worker operations, using ZMIP/MSP numerical kernels."""

import argparse
import json
import os
import re
from pathlib import Path

from ..files import immutable, reference, verified
from . import PROMPTS
from .contract import (
    LOOKUP_NOTE,
    NO_ARGUMENTS,
    amended,
    checklist,
    deg_lookup_schema,
    evidence_paths,
    json_hint,
    lookup_arguments,
    proposal as parse_proposal,
    schema,
)
from .common import artifact, assemble, check_bundle, deg, deg_batch, publish_bundle, sealed
from .common import save_gene_summary
from . import tools
from .tools import LITERATURE_TOOL, literature_root
from .common import (
    RETAINED,
    REMOVAL_CHECK_POLICY,
    STRESS_HOST_POLICY,
    comparison_cells,
    dying_evidence,
    fragment_reasons,
    fragment_table,
    guard_removal,
    guard_stress,
    removal_evidence,
    mark_retained,
    soft_fragments,
    stress_flags,
    stress_policy,
)
from ..files import digest, read, save
from ..sample_mapping import SAMPLE_KEY


def data_from(bundle, name='integrated.h5ad', backed=None):
    import anndata as an

    return an.read_h5ad(artifact(bundle, name), backed=backed)


def accepted_plan(prepared, decision):
    value = verified(decision)
    if value.get('accepted') is not True or value['evidence'] != prepared:
        raise ValueError('Plan was not accepted for this input')
    return value['proposal']


def prepare(spec, destination):
    from zmip.api import lineage_evidence

    publication = check_bundle(spec['input'])
    if publication.get('state') != 'complete':
        raise ValueError('Zoom-in requires a completed cross-sample publication')
    data = data_from(publication, 'annotated.h5ad')
    if len(data) != publication['n_survived'] or not data.obs_names.is_unique:
        raise ValueError('Cross-sample membership changed')
    cfg = spec['config']
    counts, _, _, _ = lineage_evidence(data, 'msp_ann_coarse', cfg['batch_col'], str(destination))
    sealed(
        destination,
        destination / 'prepared.json',
        spec=spec,
        input=spec['input'],
        counts={str(k): int(v) for k, v in counts.n_cells.items()},
        n_input=len(data),
    )


def markers(prepared, decision, destination):
    from zmip.api import lineage_markers

    plan = accepted_plan(prepared, decision)
    source = verified(prepared)
    data = data_from(verified(source['input']), 'annotated.h5ad')
    owners = {label: line['name'] for line in plan['lineages'] for label in line['coarse_labels']}
    data.obs['zmip_lineage'] = data.obs.msp_ann_coarse.astype(str).map(owners).astype('category')
    result = lineage_markers(data, 'zmip_lineage', str(destination))
    sealed(destination, destination / 'markers.json', prepared=prepared, decision=decision, markers=result)


def subset(prepared, decision, index, destination):
    import anndata as an
    import h5py
    from anndata.io import read_elem
    from zmip.api import subset_for
    from .h5ad import rows

    plan = accepted_plan(prepared, decision)
    line = plan['lineages'][index]
    if not line['zoom']:
        raise ValueError('The plan did not authorize this lineage computation')
    source = verified(prepared)
    # obs, var and the lineage's rows of X, nothing else (owner 2026-12-05): compute gathers the counts from the
    # cross-sample file, and its integration drops embeddings, graphs and uns. A backed read loaded every layer whole.
    path = artifact(verified(source['input']), 'annotated.h5ad')
    with h5py.File(path, 'r') as f:
        obs, var = read_elem(f['obs']), read_elem(f['var'])
    sub = subset_for(an.AnnData(obs=obs, var=var), line['coarse_labels'], 'msp_ann_coarse', 'msp_ann_fine')
    sub.X = rows(path, 'X', sub.obs_names)
    if len(sub) != line['n_cells']:
        raise ValueError('Lineage membership changed')
    sub.write_h5ad(destination / 'subset.h5ad')
    sealed(destination, destination / 'subset.json', prepared=prepared, decision=decision, lineage=line, index=index)


def compute(subset_ref, marker_ref, destination):
    from zmip.api import compute_lineage

    source, shared = check_bundle(subset_ref), check_bundle(marker_ref)
    if any(source[key] != shared[key] for key in ('prepared', 'decision')):
        raise ValueError('Lineage and markers belong to different plans')
    cfg = verified(source['prepared'])['spec']['config']
    backend = os.environ.get('RSI_COMPUTE_BACKEND', 'cpu')
    if cfg['compute_backend'] not in {'auto', backend}:
        raise ValueError('Backend differs from the Pool grant')
    os.environ['MSP_COMPUTE_GPU'] = '1' if backend == 'rapids' else '0'
    line = source['lineage']
    data = data_from(source, 'subset.h5ad')
    if 'counts' not in data.layers:  # subsets since 2026-12-05: the counts stay in the cross-sample file
        from .h5ad import rows

        # its path, not artifact(): the subset step checked this file's digest, and hashing it again would read the
        # whole cross-sample file once more per lineage; rows() fails on a cell the file lacks
        cross = verified(verified(source['prepared'])['input'])['files']['annotated.h5ad']['path']
        data.layers['counts'] = rows(cross, 'layers/counts', data.obs_names)
    foreign = compute_lineage(
        data,
        line['name'],
        line['coarse_labels'],
        shared['markers'],
        destination,
        batch_col=cfg['batch_col'],
        species=cfg['species'],
        n_top_genes=cfg['n_top_genes'],
        n_pcs=cfg['n_pcs'],
        n_neighbors=cfg['n_neighbors'],
        library_col=SAMPLE_KEY,  # the doublet checks compare RNA within a cluster and OSP library (#70)
    )
    from zmip.api import TYPE_KEY, QUALITY_KEY

    save_gene_summary(data, [TYPE_KEY, QUALITY_KEY], destination)
    plan = read(destination / 'deg_plan.json')
    tasks = [dict(plan_index=i, cluster=c) for i, item in enumerate(plan['plan']) for c in [None, *[c for c in item['valid'] if item['top3'].get(c)]]]
    sealed(
        destination,
        destination / 'prepared.json',
        source=subset_ref,
        shared=marker_ref,
        planning=source['prepared'],
        decision=source['decision'],
        lineage=line,
        version=0,
        tasks=tasks,
        n_input=len(data),
        backend=backend,
        foreign_columns=foreign,
    )


def lineage_policy(bundle):
    return stress_policy(verified(bundle['planning'])['spec'])


STRESS_RULE = ('zoom-in removes stress by its own rule (#68, stress_cells.csv): the stress cells of the 2.0 clusters '
               'not kept with keep_stress go; an agent removal for stress or dissociation does not')


def stress_table(bundle):
    """stress_by_cluster.csv of the lineage, {2.0 cluster: row}; None for evidence from before #68."""
    import pandas as pd

    if 'stress_by_cluster.csv' not in bundle['files']:
        return None
    table = pd.read_csv(artifact(bundle, 'stress_by_cluster.csv'), dtype={'cluster': str}, keep_default_na=False)
    return {str(r['cluster']): r for r in table.to_dict('records')}


def stress_reasons(bundle, data, keep=()):
    """The host's stress removals of a lineage (#68): {cell: [reason]} for the stress cells of stress_cells.csv,
    and {cell: 'stress'} for the ones that stay instead, labelled: all of them under the stress policy keep, and
    those of the 2.0 clusters the agent kept with keep_stress. Evidence from before #68 has neither."""
    import pandas as pd
    from zmip.api import QUALITY_KEY

    if 'stress_cells.csv' not in bundle['files']:
        return {}, {}
    table = pd.read_csv(artifact(bundle, 'stress_cells.csv'), dtype={'cell': str, 'stress_overcluster': str},
                        keep_default_na=False).set_index('cell')
    hit = table[table.stress.astype(str).str.lower().eq('true')]
    q = data.obs[QUALITY_KEY].astype(str)
    kept = {str(e['cluster_id']) for e in keep}
    policy = lineage_policy(bundle)
    removed, retained = {}, {}
    for cell, row in hit.iterrows():
        if policy == 'keep' or q.get(cell) in kept:
            retained[cell] = 'stress'
        else:
            removed[cell] = [dict(code='stress', detail=dict(overcluster=row['stress_overcluster'], score=round(float(row['stress_score']), 4),
                             threshold=round(float(row['stress_threshold']), 4)), evidence=bundle['files']['stress_cells.csv'])]
    return removed, retained


def keep_stress_problems(keep, bundle):
    """Why the host refuses a proposal's keep_stress (#68, owner's option B: the rule sets the most that goes, the
    agent may keep a cluster's stress cells on evidence that the panel genes are that cell type's own biology)."""
    table = stress_table(bundle)
    if not isinstance(keep, list):
        return ['keep_stress must be a list of {"cluster_id", "evidence"}']
    problems, seen = [], set()
    for e in keep:
        cid = str(e.get('cluster_id', '')) if isinstance(e, dict) else ''
        if not cid or not isinstance(e.get('evidence'), str) or not e['evidence'].strip():
            problems.append('keep_stress entries need a cluster_id and specific evidence')
        elif cid in seen:
            problems.append(f'keep_stress names cluster {cid} twice')
        elif table is None or int(table.get(cid, {}).get('n_stress') or 0) == 0:
            problems.append(f'keep_stress: 2.0 cluster {cid} has no stress cells in stress_by_cluster.csv')
        seen.add(cid)
    return problems


def host_reasons(bundle, data, keep=()):
    """numerical_reasons and stress_reasons together: what the host removes and what it keeps labelled."""
    pre, retained = numerical_reasons(bundle, data)
    stress, kept = stress_reasons(bundle, data, keep)
    for cell, reasons in stress.items():
        pre.setdefault(cell, []).extend(reasons)
    retained.update({c: s for c, s in kept.items() if c not in pre})
    return pre, retained


def numerical_reasons(bundle, data):
    """Why the numerical pre-annotation removes each cell of a lineage, and {cell: state} of the cells the
    stress policy keep retains instead: those whose only reason is a fragment removed by its dissociation
    or mitochondrial test (decision 0017). No reason here comes from OSP's agent: its advice is a flag
    (decision 0026); a cell removed for a reason not listed here fails loudly rather than be recorded vaguely."""
    import pandas as pd
    from msp.api import load_removal_mask

    mask = load_removal_mask(artifact(bundle, 'preannotation_removal.csv').parent, data)
    fragments = fragment_table(bundle)
    bad = set(fragments.loc[fragments.recommend_removal.str.lower().eq('true'), 'subcluster']) if 'recommend_removal' in fragments else set()
    soft = soft_fragments(fragments) if lineage_policy(bundle) == 'keep' else {}
    tests = fragment_reasons(fragments)
    outliers = (
        pd.read_csv(artifact(bundle, 'cell_outliers.csv'), dtype=str, keep_default_na=False).set_index('cell')
        if 'cell_outliers.csv' in bundle['files']
        else pd.DataFrame()
    )
    result, retained = {}, {}
    for cell in data.obs_names[mask]:
        reasons, product = [], str(data.obs.loc[cell].get('standissect_product'))
        if product in bad and product not in soft:
            reasons.append(dict(code='fragment_qc', detail=tests.get(product, {}), evidence=bundle['files']['minor_sibling_qc.csv']))
        if cell in outliers.index and str(outliers.loc[cell].get('recommend_removal')).lower() == 'true':
            reasons.append(dict(code='cell_outlier', detail=outliers.loc[cell].to_dict(), evidence=bundle['files']['cell_outliers.csv']))
        if reasons:
            result[cell] = reasons
        elif product in soft:
            retained[cell] = soft[product]
        else:
            raise ValueError('Numerical removal lacks a supported reason: ' + cell)
    return result, retained


REASSIGN_OWN_MARKER_FRACTION = 0.5  # a reassigned population may keep at most half of the lineage's own-marker positivity


def own_marker_positivity(data, genes, cells=None):
    """Mean fraction of (cell, marker) pairs with expression > 0 over this lineage's markers present in the matrix."""
    import scipy.sparse as sp

    present = [g for g in genes if g in data.var_names]
    if not present:
        return None
    matrix = data[cells if cells is not None else slice(None), present].X
    matrix = matrix.toarray() if sp.issparse(matrix) else matrix
    return float((matrix > 0).mean())


def previous_reassignment(obs):
    """An earlier round's zoom-in already moved at least half of these cells and a later global round clustered
    them here again: a population bouncing between lineages. Matched on the cells (every round's
    `rNN_zmip_reassigned_from`), not on labels: renamed targets and a quiet round in between hid 1,312 repeat
    movers of batches 1-2 (#55). The round named is the latest one that moved any of them."""
    columns = sorted(c for c in obs.columns if re.fullmatch(r'r\d+_zmip_reassigned_from', c))
    if not columns or not len(obs):
        return None
    moves = obs[columns].astype(str).replace({'nan': '', 'None': '', '<NA>': ''}).ne('')
    moved = moves.any(axis=1)
    share = float(moved.mean())
    if share < 0.5:
        return None
    latest = [c for c in columns if moves[c].any()][-1]
    return dict(round=latest[: -len('_zmip_reassigned_from')], share=round(share, 3), cells=int(moved.sum()))


def reassign_problems(groups, data, own_markers, core):
    """Every reassignment the host refuses, one line each, so a proposal with several bad entries costs one
    rejection (65 lineage sessions spent a turn per entry, #55); records `recurring` and `n_cells` on each entry."""
    from zmip.api import TYPE_KEY, QUALITY_KEY

    t, q = data.obs[TYPE_KEY].astype(str), data.obs[QUALITY_KEY].astype(str)
    problems = []
    for group in groups:
        for entry in group['decisions']:
            if entry['action'] != 'reassign':
                continue
            ids = data.obs.index[q.eq(group['cluster_id']) & t.isin(entry['type_clusters'])]
            previous = previous_reassignment(data.obs.loc[ids])
            if previous:
                entry['recurring'] = previous
            entry['n_cells'] = len(ids)
            problem = reassign_problem(len(ids), own_marker_positivity(data, own_markers, ids), core, entry['reassign_to'], previous)
            if problem:
                problems.append(f"[{group['cluster_id']}:{','.join(entry['type_clusters'])}] {problem}")
    return problems


def reassign_problem(n_cells, share, core, target, previous):
    """Why the host refuses a reassignment. A population that still expresses this lineage's own markers while
    carrying another lineage's is a doublet, not a misassigned clean population (Lee2020 colorectal: 69 T+macrophage
    doublets were reassigned Myeloid -> T cell in seven consecutive rounds, 2026-09-24)."""
    if share is None or not core or share < REASSIGN_OWN_MARKER_FRACTION * core:
        return ''
    text = (
        f'Reassignment to {target!r} rejected: these {n_cells} cells still express this lineage\'s own markers '
        f'({share:.0%} of cell-marker pairs positive; {core:.0%} across the lineage). A population carrying this '
        f'lineage\'s markers together with another lineage\'s is a doublet, not a misassignment: submit remove with '
        f'remove_reason "doublet", or keep it in this lineage with evidence.'
    )
    if previous:
        text += f' {previous["share"]:.0%} of these cells were already reassigned in {previous["round"]} and clustered back here.'
    return text


def quality_guard(bundle, data, proposal, t, q, pre, own_markers, core):
    """Decisions 0017 and 0025 on the removals of a quality proposal, in place; what stayed, for the tool reply.
    The stress-gene rule looks at the 2.0 cluster and the decision's 1.0 types; the dying check compares the
    target with the rest of its 1.0 types that no decision removes; any other removal's check compares all its
    cells, the host's own removals (`pre`) included (#73), with the lineage's cells nothing removes, its own genes
    against the 1.0 types, and its other lineages' markers with the lineage's own (`own_markers`, positivity `core`)."""
    import numpy as np
    from zmip.api import TYPE_KEY, QUALITY_KEY

    policy, flags, mito = lineage_policy(bundle), stress_flags(bundle), stress_flags(bundle, 'mito')
    rule = STRESS_RULE if stress_table(bundle) is not None else None
    hosted = data.obs_names.isin(list(pre))
    counts = data.layers['counts'] if 'counts' in data.layers else data.X
    foreign = [c for c in bundle.get('foreign_columns') or [] if c in data.obs]
    targets = [
        (group['cluster_id'], entry, (q.eq(group['cluster_id']) & t.isin(entry['type_clusters'])).to_numpy())
        for group in proposal['clusters']
        for entry in group['decisions']
    ]
    removing = np.zeros(len(t), dtype=bool)
    for _, entry, target in targets:
        if entry['action'] == 'remove':
            removing |= target
    rest = ~removing & ~hosted
    retained = []
    for cid, entry, target in targets:
        flagged = (QUALITY_KEY, cid) in flags or any((TYPE_KEY, c) in flags for c in entry['type_clusters'])
        marked = (QUALITY_KEY, cid) in mito or any((TYPE_KEY, c) in mito for c in entry['type_clusters'])
        same = t.isin(entry['type_clusters']).to_numpy()
        if guard_stress(
            entry, policy, int(target.sum()), flagged, lambda: dying_evidence(data.obs, target, comparison_cells(data.obs, same, removing)), marked,
            rule,
        ) or guard_removal(
            entry, int(target.sum()), lambda: removal_evidence(
                entry['remove_reason'], data.obs, target, rest, counts, t,
                (foreign, own_marker_positivity(data, own_markers, data.obs_names[target]), core)),
        ):
            retained.append(dict(cluster=cid, type_clusters=entry['type_clusters'], **entry['host_adjustment']))
    return retained


def apply_lineage(evidence, decision, destination):
    from zmip.api import TYPE_KEY, QUALITY_KEY, apply_decisions

    bundle, accepted = check_bundle(evidence), verified(decision)
    if accepted.get('accepted') is not True or accepted['evidence'] != evidence:
        raise ValueError('Lineage decision belongs to different evidence')
    data = data_from(bundle)
    own, other = lineage_labels(bundle)
    pre, retained = host_reasons(bundle, data, accepted['quality'].get('keep_stress', []))
    obs, removed, reassigned, _ = apply_decisions(data.obs, accepted['types'], accepted['quality'], own, other, bundle['lineage']['name'], pre)
    data.obs = obs
    t, q = data.obs[TYPE_KEY].astype(str), data.obs[QUALITY_KEY].astype(str)
    for group in accepted['quality']['clusters']:
        for entry in group['decisions']:
            if entry.get('host_adjustment', {}).get('policy') in (STRESS_HOST_POLICY, REMOVAL_CHECK_POLICY):
                ids = data.obs_names[q.eq(group['cluster_id']) & t.isin(entry['type_clusters'])]
                retained.update({cell: entry['host_adjustment']['state'] for cell in ids})
    import anndata as an

    # The survivors' obs (and UMAP, for the report) only: the merge reads nothing else from a lineage, and the
    # matrices stay in the lineage's integrated.h5ad (owner 2026-12-05: a lineage's matrices were written twice).
    keep = data.obs.msp_ann_action.astype(str).eq('keep').to_numpy()
    kept = an.AnnData(obs=data.obs[keep].copy(), obsm={k: data.obsm[k][keep] for k in ('X_umap',) if k in data.obsm})
    before = set(kept.obs_names[kept.obs[RETAINED].astype(str).ne('')]) if RETAINED in kept.obs else set()
    mark_retained(kept.obs, retained)
    new = kept.obs.loc[~kept.obs_names.isin(list(before)), RETAINED].astype(str)
    new[new.ne('')].rename_axis('cell').rename('state').reset_index().to_csv(destination / 'annotation_retained.csv', index=False)
    removed['reasons'] = removed.reasons.map(json.dumps)
    removed.to_csv(destination / 'annotation_removed.csv', index=False)
    reassigned.to_csv(destination / 'annotation_reassigned.csv', index=False)
    ledger = removed.rename(columns={'cell': 'cell_uid', 'reasons': 'reason'}).copy()
    for target, source in [('source_id', 'source_unit'), ('source_cell_id', 'eca_source_cell_id')]:
        if source not in data.obs:
            raise ValueError('Lineage input lacks original cell identity: ' + source)
        ledger[target] = ledger.cell_uid.map(data.obs[source].astype(str))
    ledger['stage'] = 'zoom-in'
    ledger['operation'] = 'zoom-in.apply'
    ledger['input_version'] = evidence['sha256']
    ledger['decision'] = json.dumps(decision)
    ledger.to_csv(destination / 'cell_exclusions.csv.gz', index=False)
    save(destination / 'annotation_proposal.json', accepted)
    degraded = lineage_report(bundle, data, kept, destination)
    kept.write_h5ad(destination / 'annotated.h5ad')
    disk = an.read_h5ad(destination / 'annotated.h5ad', backed='r')
    try:
        if not disk.obs_names.equals(kept.obs_names):
            raise ValueError('Serialized lineage cell identities changed')
    finally:
        disk.file.close()
    sealed(
        destination,
        destination / 'final.json',
        state='complete',
        evidence=evidence,
        decision=decision,
        lineage=bundle['lineage'],
        n_input=len(data),
        n_survived=len(kept),
        n_removed=len(removed),
        **({'degraded': degraded} if degraded else {}),
    )


def lineage_report(bundle, data, kept, destination):
    """The per-lineage page generation 1 always wrote: an MSP report of this lineage's own
    evidence and of what the agent decided about it. Generation 1 computed and annotated a
    lineage in one directory; here they are two requests, so the evidence a reader wants
    (QC tables, DEG tables, embeddings) is staged next to the decision first. Rendering is
    the last thing a lineage does and the least important: a report that will not draw must
    not throw away an accepted annotation. Returns the degradations (ecarsi.degraded)."""
    import anndata as an
    from msp.api import plot_annotated
    from msp.api import generate_report
    from .contract import copy_light
    from ..degraded import note

    name, notes = bundle['lineage']['name'], []
    try:
        notes = copy_light(bundle['files'], destination)
        # msp draws categorical labels (and recolours what it draws); zmip's apply_decisions
        # returns plain strings, so every lineage report failed here (2026-10-02, #26).
        # Draw from a light copy: annotated.h5ad is written from kept, untouched.
        labels = kept.obs[['msp_ann_coarse', 'msp_ann_fine']].astype('category')
        plot_annotated(data, an.AnnData(obs=labels, obsm={'X_umap': kept.obsm['X_umap']}), str(destination / 'figures'))
        generate_report(str(destination), title=f'{name} — zoom-in lineage (zmip)')
    except Exception as exc:  # noqa: BLE001 - any drawing failure, never fatal
        notes.append(note(f'report of lineage {name}', exc))
    return notes


def lineage_labels(bundle):
    plan = verified(bundle['decision'])['proposal']
    own = bundle['lineage']['coarse_labels']
    return own, sorted({label for line in plan['lineages'] for label in line['coarse_labels']} - set(own))


def plan_without(plan, skipped):
    """The accepted plan with the skipped lineages (both agent sessions died) no longer zoomed:
    merge_back keeps their cross-sample labels, exactly as for lineages the plan never zoomed."""
    names = {s['name']: s for s in skipped}
    zoomed = {line['name'] for line in plan['lineages'] if line['zoom']}
    if not names.keys() <= zoomed:
        raise ValueError('Skipped lineages must be zoomed lineages of the plan: ' + ', '.join(sorted(names.keys() - zoomed)))
    # Every lineage carries a reason: the agent states one where it declines to zoom, the
    # host states one where it skipped, and zmip's round report prints the column for all.
    return {
        **plan,
        'lineages': [
            {**line, 'zoom': False, 'reason': 'annotation agent failed twice; cross-sample labels kept: ' + str(names[line['name']].get('error', ''))[:300]}
            if line['name'] in names
            else {'reason': '', **line}
            for line in plan['lineages']
        ],
    }


def merge(prepared, decision, results, destination, skipped=()):
    import pandas as pd
    from zmip.api import merge_back
    from zmip.api import slug
    from .contract import copy_light

    plan = plan_without(accepted_plan(prepared, decision), skipped)
    source = verified(prepared)
    data = data_from(verified(source['input']), 'annotated.h5ad')
    accepted, ledgers, degraded, retained = {}, [], [], {}
    for ref in results:
        result = check_bundle(ref)
        evidence = verified(result['evidence'])
        if evidence['planning'] != prepared or evidence['decision'] != decision or result['state'] != 'complete':
            raise ValueError('A lineage belongs to a different plan or is incomplete')
        name = result['lineage']['name']
        if name in accepted:
            raise ValueError('Repeated lineage result')
        accepted[name] = dict(
            dir=str(artifact(result, 'annotated.h5ad').parent),
            removed=pd.read_csv(artifact(result, 'annotation_removed.csv'), dtype=str, keep_default_na=False),
            reassigned=pd.read_csv(artifact(result, 'annotation_reassigned.csv'), dtype=str, keep_default_na=False),
        )
        if 'annotation_retained.csv' in result['files']:
            table = pd.read_csv(artifact(result, 'annotation_retained.csv'), dtype=str, keep_default_na=False)
            retained.update(zip(table.cell, table.state))
        ledgers.append(pd.read_csv(artifact(result, 'cell_exclusions.csv.gz'), dtype=str, keep_default_na=False))
        # The report looks a lineage up at <destination>/<slug>/ and links there: generation 1
        # computed each lineage in that subdirectory, generation 2 in a pool request of its own.
        # Without this copy every zoomed lineage renders "(not run yet)" and its link is dead.
        degraded += [{**d, 'scope': name} for d in result.get('degraded', [])]
        degraded += [{**d, 'scope': name} for d in copy_light(result['files'], destination / slug(name))]
    save(destination / 'zmip_plan.json', plan)
    mark_retained(data.obs, retained)  # merge_back writes the survivors of `data`
    # with_report: zmip's own global page for the round, as generation 1 always published.
    kept, removed, _ = merge_back(data, plan, accepted, str(destination), with_report=True)
    ledger = (
        pd.concat(ledgers, ignore_index=True)
        if ledgers
        else pd.DataFrame(columns=['cell_uid', 'source_id', 'source_cell_id', 'reason', 'stage', 'operation', 'input_version'])
    )
    if (
        ledger.cell_uid.duplicated().any()
        or set(ledger.cell_uid) != set(removed.cell)
        or set(kept.obs_names) & set(ledger.cell_uid)
        or set(kept.obs_names) | set(ledger.cell_uid) != set(data.obs_names)
    ):
        raise ValueError('Global zoom-in cell conservation failed')
    ledger.to_csv(destination / 'cell_exclusions.csv.gz', index=False)
    sealed(
        destination,
        destination / 'final.json',
        state='complete',
        input=source['input'],
        planning=prepared,
        decision=decision,
        lineages=results,
        skipped_lineages=list(skipped),
        n_input=len(data),
        n_survived=len(kept),
        n_removed=len(ledger),
        **({'degraded': degraded} if degraded else {}),
    )


def intersections(bundle):
    """2.0 cluster -> {1.0 cluster: cells}, from the table the assemble step writes."""
    import pandas as pd

    table = pd.read_csv(artifact(bundle, 'type_quality_intersections.csv'), index_col=0)
    return {str(q): {str(t): int(n) for t, n in row.items() if n} for q, row in table.iterrows()}


def cluster_order(name):
    return (0, int(name)) if name.isdigit() else (1, name)


def inline_context(bundle, kind):
    """What list_evidence and annotation_status answer at turn 0, so the first turn reads evidence."""
    from zmip.api import TYPE_KEY, QUALITY_KEY

    paths = evidence_paths(bundle)
    lines = [
        'Evidence files (read_evidence paths): ' + json.dumps(paths),
        'UMAP figures: ' + json.dumps([p for p in paths if p.endswith('.png') and 'umap' in p]),
    ]
    if kind != 'plan' and 'type_quality_intersections.csv' in bundle['files']:
        table = intersections(bundle)
        types = sorted({t for row in table.values() for t in row}, key=cluster_order)
        lines.append(f'Pending type clusters for submit_types (cluster_key {TYPE_KEY}): {json.dumps(types)}')
        lines.append(
            f'Quality clusters (cluster_key {QUALITY_KEY}) with their type intersections and cell counts; submit_quality lists only '
            f'removals, reassignments and keeps of low confidence you want reviewed, everything left out is kept: {json.dumps(table)}'
        )
    stress = stress_table(bundle) if kind != 'plan' else None
    if stress is not None:
        hits = {c: dict(n_stress=int(r['n_stress']), n_cells=int(r['n_cells']), panel_genes=r['panel_genes'])
                for c, r in stress.items() if int(r['n_stress'] or 0)}
        lines.append('Stress cells the host removes at the end unless you keep them with keep_stress (stress_by_cluster.csv; '
                     'the rule in the checklist), by 2.0 cluster: ' + (json.dumps(hits) if hits else 'none'))
    return '\n'.join(lines)


def agent_spec(spec, evidence, kind, parent):
    from zmip.api import PLAN_SCHEMA_DOC
    from zmip.api import CLUSTER_SCHEMA_DOC
    from zmip.api import TYPE_KEY
    from msp.api import DEG_TOOL_DOC, DEG_SQL_DOC

    bundle = verified(evidence)
    props = {
        'list_evidence': (
            schema({'offset': {'type': 'integer', 'minimum': 0}}),
            'List evidence paths (the prompt already lists the first ones). Follow next_offset until null.',
            False,
        ),
        'read_evidence': (
            schema({'path': {'type': 'string'}, 'offset': {'type': 'integer', 'minimum': 0}}),
            'Read an assigned figure or 16000 characters of text.',
            True,
        ),
    }
    if kind == 'plan':
        prompt = PROMPTS.joinpath('zoomin-plan.md').read_text()
        prompt += '\nConfirmed counts: ' + json.dumps(bundle['counts'])
        prompt += '\nMinimum lineage size: ' + str(spec['config']['min_cells'])
        props['submit_plan'] = (schema({'proposal_json': {'type': 'string'}}), 'Submit the lineage plan: ' + PLAN_SCHEMA_DOC, False)
        completion = 'submit_plan'
    else:
        prompt = PROMPTS.joinpath('zoomin-annotation.md').read_text()
        own, other = lineage_labels(bundle)
        prompt += '\nLineage labels: ' + json.dumps(own) + '\nOther permitted labels: ' + json.dumps(other)
        prompt += '\nEvidence version: ' + evidence['sha256']
        props.update(
            {
                'subcluster': (
                    schema(
                        {
                            'target': {'type': 'string', 'enum': ['type', 'quality']},
                            'cluster': {'type': 'string'},
                            'resolution': {'type': 'number', 'exclusiveMinimum': 0},
                            'reason': {'type': 'string'},
                        }
                    ),
                    'Refine the selected partition only when evidence is inadequate; compute matching DEG and '
                    'return a new evidence version. Quality refinement preserves accepted types.',
                    False,
                ),
                'annotation_status': (
                    NO_ARGUMENTS,
                    'Accepted type and quality entries, the pending type clusters and every 2.0 cluster with its '
                    'type intersections (the prompt already lists them).',
                    False,
                ),
                'deg_lookup': (deg_lookup_schema(), DEG_TOOL_DOC + LOOKUP_NOTE % ('the type key ' + TYPE_KEY), False),
                'deg_sql': (schema({'query': {'type': 'string'}}), DEG_SQL_DOC, False),
                'check_genes': (
                    schema(
                        {
                            'key': {'type': 'string'},
                            'cluster': {'type': 'string'},
                            'genes': {'type': 'array', 'items': {'type': 'string'}, 'minItems': 1, 'maxItems': 80},
                        }
                    ),
                    'Read expression by the explicitly selected clustering.',
                    False,
                ),
                'check_qc_scores': (schema({}), 'Read QC for resolution 2.0.', False),
                'submit_types': (
                    schema({'proposal_json': {'type': 'string'}}),
                    'Save {"cluster_key":"msp_leiden_r1.0","clusters":[entries]}. Use action=keep for identity; '
                    'quality controls removals/reassignments. Each entry: '
                    + CLUSTER_SCHEMA_DOC,
                    False,
                ),
                'submit_quality': (
                    schema({'proposal_json': {'type': 'string'}}),
                    'Save {"cluster_key":"msp_leiden_r2.0","clusters":[{"cluster_id":"QC id",'
                    '"decisions":[{"type_clusters":["type ids"],"evidence":"specific evidence","rationale":"reason",'
                    '"action":"remove|reassign|keep","confidence":"high|medium|low"}]}]}: list only what you do not '
                    'simply keep: removals, reassignments, and keeps of low confidence you want reviewed. Every QC '
                    'group you leave out, and every 1.0 cluster of a listed group that no decision names, is kept '
                    '(confidence high); "clusters":[] keeps everything. A decision names 1.0 clusters present in its '
                    'QC group, disjoint from the group\'s other decisions: all of them when the whole group needs the '
                    'action, else only the part that does. Write evidence and rationale first, then decide. remove '
                    'needs remove_reason (doublet|low-quality|ambient|stress|dissociation|dying|batch|other); a '
                    'removal of 10 or more cells stands only when the code check of its reason supports it (see the '
                    'checklist), else its cells stay, labelled. reassign needs reassign_to and fine_label. '
                    'Optional "keep_stress":[{"cluster_id":"QC id",'
                    '"evidence":"why its stress cells are this cell type\'s own biology"}] keeps the host\'s stress '
                    'cells of those clusters. After a budget warning add removal_review explaining evidence and '
                    'scope. An accepted quality proposal completes the session.',
                    False,
                ),
            }
        )
        completion = 'submit_quality'
        props['search_literature'] = LITERATURE_TOOL
    prompt += '\nTissue/species and integration context: ' + json.dumps(spec['config'])
    if kind != 'plan':
        prompt += '\nStress policy: ' + stress_policy(spec)
    prompt += '\nUse the registered tools; no local execution or direct file editing is available.'
    prompt += '\n\n' + inline_context(bundle, kind) + '\n\n' + checklist('zoomin-plan' if kind == 'plan' else 'zoomin-annotation')
    session = 'zoom-' + digest([spec['run_id'], kind, evidence])[:24]
    root = Path(spec['output_root']) / session
    root.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    state = immutable(
        root.with_suffix('.state.json'), dict(evidence=evidence, kind=kind, read=[], lookups=[], qc=False, types=None, quality=None, types_complete=False,
                                              literature=literature_root(spec) if 'search_literature' in props else None)
    )
    tools = []
    for name, (parameters, description, multimodal) in props.items():
        tools.append(
            dict(
                name=name,
                description=description,
                read_only=name in {'read_evidence', 'list_evidence', 'annotation_status', 'deg_lookup', 'deg_sql', 'check_genes', 'check_qc_scores',
                                   'search_literature'},
                parameters=parameters,
                args=['-m', 'ecarsi.stages.zoomin', 'tool', name, '{state}', '{arguments}'],
                # subcluster clusters on the compute CPUs; its memory is a tool's (compute's is a rule's)
                **(dict(spec['compute_budget'], memory_mb=spec['tool_budget']['memory_mb']) if name == 'subcluster' else spec['tool_budget']),
                inputs=[reference(Path(__file__).with_name(n)) for n in ('zoomin.py', 'common.py', 'contract.py')],
                outputs=['result.json'],
                result_file='result.json',
                multimodal=multimodal,
            )
        )
    return dict(
        session_id=session,
        dataset_id=spec['dataset_id'],
        prompt=prompt,
        tools=tools,
        max_turns=100,
        pool_root=spec['pool_root'],
        bridge_root=spec['bridge_root'],
        output_root=str(root),
        completion_tool=completion,
        tool_state=state,
        planner='ecarsi.stages.evidence',
        trace=dict(workflow_id='zoom-in/' + spec['run_id'], dataset_id=spec['dataset_id'], unit_id='zoom-in.' + kind, depends_on=[parent]),
    )


def coverage_hint(obs, state, own, other):
    from zmip.api import TYPE_KEY, QUALITY_KEY, partitions

    table = partitions(obs)
    intersections = {str(q): {str(t): int(n) for t, n in row.items() if n} for q, row in table.iterrows()}
    if state.get('types_complete'):
        types = 'Type coverage is already accepted; do not resubmit types.'
    else:
        scope = state.get('type_scope') or sorted(obs[TYPE_KEY].astype(str).unique())
        types = 'submit_types: cluster_key ' + TYPE_KEY + ', exactly these pending clusters: ' + json.dumps(scope) + '.'
    return (
        'Required coverage. ' + types + ' submit_quality: cluster_key ' + QUALITY_KEY + ', only the 2.0 clusters with a '
        'removal, a reassignment or a keep of low confidence, each with decisions over disjoint type clusters present in '
        'it (all of them when the whole cluster needs the action); what you leave out is kept; intersections with cell counts: '
        + json.dumps(intersections)
        + '. coarse_label for keep must be one of '
        + json.dumps(own)
        + '; reassign_to must be one of '
        + json.dumps(other)
        + '.'
    )


def island_hint(bundle):
    import pandas as pd

    if 'lineage_islands.csv' not in bundle['files']:
        return ''
    islands = pd.read_csv(artifact(bundle, 'lineage_islands.csv'), index_col=0)
    names = [c for c in islands.columns if c != 'noise']
    return (
        'Island names in this evidence: ' + json.dumps(names) + '. shared_island_reviews keys must be island '
        'names whose coarse labels your plan splits across lineages; omit the key when nothing is split.'
    )


def error_hint(name, content, state, bundle, args=None):
    """What a rejected submission was missing, so the next turn can be the corrected one."""
    if content.startswith('Complete required checks'):
        return 'Do the listed reads first (they can be batched in one turn), then resubmit the same proposal.'
    if content.startswith('Read the lineage UMAP'):
        return 'Figures: ' + json.dumps([p for p in evidence_paths(bundle) if p.endswith('.png')])
    if json_hint(content):
        return json_hint(content, (args or {}).get('proposal_json'))
    if name in {'submit_types', 'submit_quality'}:
        own, other = lineage_labels(bundle)
        return coverage_hint(data_from(bundle).obs, state, own, other)
    if name == 'submit_plan' and 'island' in content:
        return island_hint(bundle)
    return ''


def refine_evidence(state, args, destination):
    from msp.api import subcluster_once
    from msp.api import load_removal_mask
    from msp.api import prepare_deg, save_deg_input
    from msp.api import qc_outputs
    from msp.api import save_single_umap, slug
    from zmip.api import TYPE_KEY, QUALITY_KEY, partitions
    from zmip.api import components
    import math

    if type(args['resolution']) not in (int, float) or not math.isfinite(args['resolution']) or args['resolution'] <= 0:
        raise ValueError('Resolution must be finite and positive')
    bundle = verified(state['evidence'])
    data = data_from(bundle)
    cfg = verified(bundle['planning'])['spec']['config']
    if bundle['version'] >= cfg['max_refinements']:
        raise ValueError('Refinement limit reached; use available evidence and explicit uncertainty')
    if not args['reason'].strip() or not state['lookups']:
        raise ValueError('Query existing evidence and explain why refinement is necessary')
    key = TYPE_KEY if args['target'] == 'type' else QUALITY_KEY
    if args['cluster'] not in set(data.obs[key].astype(str)):
        raise ValueError('Refinement must name a cluster of the selected partition')
    mask = load_removal_mask(artifact(bundle, 'preannotation_removal.csv').parent, data)
    count, message = subcluster_once(data, key, args['cluster'], args['resolution'], '_zoom_refined')
    if not count:
        return message
    previous = {str(e['cluster_id']): e for e in (state['types'] or {}).get('clusters', [])}
    affected = {args['cluster']} if args['target'] == 'type' else set()
    if args['target'] == 'type' and args['cluster'] in previous:
        affected.update(components(previous)[args['cluster']])
    data.obs[key] = data.obs.pop('_zoom_refined')
    kept_types = {c: e for c, e in previous.items() if c not in affected}
    scope = sorted(set(data.obs[TYPE_KEY].astype(str)) - set(kept_types))
    output = destination / 'refined'
    output.mkdir()
    keys = [TYPE_KEY, QUALITY_KEY]
    eligible = data[~mask]
    labels = {k: (eligible.obs[k].cat.codes.to_numpy(), list(eligible.obs[k].cat.categories)) for k in keys}
    values, plan = prepare_deg(eligible.X, list(data.var_names), labels, dict(data.uns.get('log1p', {})), eligible.obsm['X_pca_harmony'], keys)
    values.obs_names = eligible.obs_names.copy()
    save_deg_input(values, output / 'deg_input')
    save(output / 'deg_plan.json', {**plan, 'keys': keys, 'top_n_de': 50})
    figures = output / 'figures'
    figures.mkdir()
    qc_outputs(data, data.uns['msp']['batch_col'], 'standissect_product', str(output), str(figures), keys, [1.0, 2.0])
    from zmip.api import score_foreign

    shared = verified(bundle['shared'])
    score_foreign(data, shared['markers'], bundle['lineage']['name'], keys, str(output), str(figures))
    for k in keys:
        save_single_umap(data, k, str(figures / ('umap_' + slug(k) + '.png')), repel=True)
    partitions(data.obs).to_csv(output / 'type_quality_intersections.csv')
    data.obs[keys].rename_axis('cell').to_csv(output / 'cell_partitions.csv.gz')
    data.write_h5ad(output / 'integrated.h5ad')
    save_gene_summary(data, keys, output)
    tasks = [dict(plan_index=i, cluster=c) for i, item in enumerate(plan['plan']) for c in [None, *[c for c in item['valid'] if item['top3'].get(c)]]]
    metadata = {k: v for k, v in bundle.items() if k not in {'files', 'prepared', 'comparisons', 'tasks', 'version'}}
    prepared = publish_bundle(output, 'prepared.json', state['evidence'], **metadata, version=bundle['version'] + 1, tasks=tasks)
    comparisons = []
    for i in range(len(tasks)):
        folder = destination / ('deg-' + str(i))
        folder.mkdir()
        deg(prepared, i, folder)
        comparisons.append(reference(folder / 'result.json'))
    assembled = destination / 'evidence'
    assembled.mkdir()
    assemble(prepared, comparisons, assembled)
    state['evidence'] = reference(assembled / 'evidence.json')
    state['types'] = {'cluster_key': TYPE_KEY, 'clusters': list(kept_types.values())}
    state['type_scope'] = scope
    state['types_complete'] = not scope
    state['quality'] = None
    state['lookups'] = []
    state['read'] = []
    state['qc'] = False
    state.pop('budget_warning', None)
    return {'message': message, 'version': bundle['version'] + 1, 'type_scope': scope, 'evidence': state['evidence']}


def tool(name, state_path, args_path, destination):
    # Kernel names are imported in the branch that uses them: a file lookup pays no scanpy import (~6 s)
    state, args = read(state_path), read(args_path)
    if name == 'deg_lookup':
        from zmip.api import TYPE_KEY

        args = lookup_arguments(args, TYPE_KEY)
    bundle = verified(state['evidence'])
    tools.run(
        name,
        state,
        destination,
        lambda: answer(name, state, args, bundle, destination),
        {'submit_types', 'submit_quality'},
        lambda content: error_hint(name, content, state, bundle, args),
    )


def answer(name, state, args, bundle, destination):
    """The response of one zoom-in tool call, or the ValueError that rejects it."""
    if name == 'list_evidence':
        return tools.list_evidence(bundle, args)
    if name == 'read_evidence':
        return tools.read_evidence(state, args, artifact(bundle, args['path']))
    if name == 'submit_plan':
        import pandas as pd
        from zmip.api import validate_plan

        if not any(p.endswith('.png') for p in state['read']):
            raise ValueError('Read the lineage UMAP before planning')

        def frame(name):
            return pd.read_csv(artifact(bundle, name), index_col=0) if name in bundle['files'] else None

        counts = frame('lineage_counts.csv')
        problems, plan = validate_plan(
            parse_proposal(args), list(counts.index), counts, bundle['spec']['config']['min_cells'], frame('lineage_islands.csv'), frame('lineage_knn.csv')
        )
        if problems:
            raise ValueError('; '.join(problems))
        return dict(accepted=True, evidence=state['evidence'], proposal=plan)
    if name in {'deg_lookup', 'deg_sql'}:
        from zmip.api import TYPE_KEY, QUALITY_KEY

        if name == 'deg_lookup' and args['key'] not in {TYPE_KEY, QUALITY_KEY}:
            raise ValueError('Use this lineage version and its explicit 1.0 or 2.0 key')
        return tools.deg_query(bundle, name, args, state, TYPE_KEY)
    if name == 'check_genes':
        from zmip.api import TYPE_KEY, QUALITY_KEY

        if args['key'] not in {TYPE_KEY, QUALITY_KEY}:
            raise ValueError('Unknown clustering key')
        return tools.check_genes(bundle, args, args['key'], data_from)
    if name == 'search_literature':
        return tools.search_literature(state, args)
    if name == 'check_qc_scores':
        from zmip.api import QUALITY_KEY

        return tools.check_qc_scores(bundle, state, QUALITY_KEY)
    if name == 'subcluster':
        return dict(content=refine_evidence(state, args, destination))
    if name == 'annotation_status':
        from zmip.api import TYPE_KEY, partitions

        data = data_from(bundle)
        table = partitions(data.obs)
        return dict(
            types=(state['types'] or {}).get('clusters', []),
            quality=(state['quality'] or {}).get('clusters', []),
            type_scope=state.get('type_scope', sorted(data.obs[TYPE_KEY].astype(str).unique())),
            intersections={str(q): {str(t): int(n) for t, n in row.items() if n} for q, row in table.iterrows()},
            next_offset=None,
            version=bundle['version'],
        )
    if name == 'submit_types':
        return submit_types(state, args, bundle)
    if name == 'submit_quality':
        return submit_quality(state, args, bundle)
    raise ValueError('Unknown zoom-in tool')


def required(state, checks):
    missing = [name for name, done in checks if not done]
    if missing:
        raise ValueError('Complete required checks: ' + ', '.join(missing))


def submit_types(state, args, bundle):
    from zmip.api import TYPE_KEY, validate_types

    data = data_from(bundle)
    own, _ = lineage_labels(bundle)
    required(
        state, [('deg_lookup or deg_sql', bool(state['lookups'])), ('read_evidence on a lineage PNG figure', any(p.endswith('.png') for p in state['read']))]
    )
    proposal = amended(args, state, 'submit_types')
    if not isinstance(proposal, dict):
        raise ValueError('Type proposal must be an object')
    submitted = proposal.get('clusters', [])
    scope = (
        [str(e['cluster_id']) for e in submitted] if state.get('types_complete') else state.get('type_scope', sorted(data.obs[TYPE_KEY].astype(str).unique()))
    )
    if len(submitted) != len(scope) or {str(e['cluster_id']) for e in submitted} != set(scope):
        raise ValueError('Submit exactly the pending type_scope clusters; preserved types remain valid')
    preserved = {str(e['cluster_id']): e for e in (state['types'] or {}).get('clusters', []) if str(e['cluster_id']) not in scope}
    proposal['clusters'] = list(preserved.values()) + submitted
    validate_types(proposal, data.obs, own)
    state['types'] = proposal
    state['types_complete'] = True
    state['type_scope'] = []
    state['quality'] = None
    state.pop('budget_warning', None)
    return dict(content='Type coverage accepted; continue quality review at resolution 2.0.')


def amendment_losses(args, draft):
    """What an amendment of submit_quality would silently lose: an amended 2.0 cluster replaces all its decisions, and
    since decision 0034 the type clusters it leaves out are kept by default, so a removal, reassignment or
    low-confidence keep the last submission made there would vanish (archived sessions amended clusters in part:
    136 times, 39 of them leaving out such a decision). Checked before the draft changes."""
    value = parse_proposal(args)
    if not (isinstance(value, dict) and value.get('amend') is True and isinstance(value.get('clusters'), list)
            and isinstance(draft, dict) and isinstance(draft.get('clusters'), list)):
        return []
    before = {str(g.get('cluster_id')): g for g in draft['clusters'] if isinstance(g, dict)}

    def types(decisions, keep_too):
        return {c for d in decisions if isinstance(d, dict) and (keep_too or d.get('action') != 'keep' or d.get('confidence') == 'low')
                for c in (d.get('type_clusters') if isinstance(d.get('type_clusters'), list) else []) if isinstance(c, str)}

    lost = []
    for group in value['clusters']:
        old = before.get(str(group.get('cluster_id'))) if isinstance(group, dict) else None
        if old is None or not isinstance(group.get('decisions'), list) or not isinstance(old.get('decisions'), list):
            continue
        missing = sorted(types(old['decisions'], False) - types(group['decisions'], True))
        if missing:
            lost.append(f'2.0 cluster {group.get("cluster_id")}: an amended cluster replaces all its decisions, and this '
                        f'one leaves out type clusters {missing} that your last submission removed, reassigned or kept with '
                        f'low confidence; resend every decision of that cluster, with an explicit keep for a type cluster you now keep.')
    return lost


def submit_quality(state, args, bundle):
    from zmip.api import TYPE_KEY, QUALITY_KEY, REMOVE_BUDGET, validate_quality, apply_decisions

    required(
        state,
        [
            ('submit_types', state.get('types_complete')),
            ('check_qc_scores', state['qc']),
            ('deg_lookup or deg_sql', bool(state['lookups'])),
            ('read_evidence on a lineage PNG figure', any(p.endswith('.png') for p in state['read'])),
        ],
    )
    lost = amendment_losses(args, state.get('drafts', {}).get('submit_quality'))
    if lost:
        raise ValueError('\n'.join(lost))
    data = data_from(bundle)
    own, other = lineage_labels(bundle)
    proposal = amended(args, state, 'submit_quality')
    proposal['clusters'] = validate_quality(proposal, data.obs, other)
    lineage = bundle['lineage']['name']
    own_markers = verified(bundle['shared'])['markers'].get(lineage, []) if bundle.get('shared') else []
    core = own_marker_positivity(data, own_markers)
    problems = reassign_problems(proposal["clusters"], data, own_markers, core) + keep_stress_problems(proposal.get('keep_stress', []), bundle)
    if problems:
        raise ValueError('\n'.join(problems))
    t, q = data.obs[TYPE_KEY].astype(str), data.obs[QUALITY_KEY].astype(str)
    pre, _ = host_reasons(bundle, data, proposal.get('keep_stress', []))
    retained = quality_guard(bundle, data, proposal, t, q, pre, own_markers, core)
    _, removed, _, _ = apply_decisions(data.obs, state['types'], proposal, own, other, lineage, pre)
    fraction = len(set(removed.cell) - set(pre)) / len(data)
    if fraction > REMOVE_BUDGET:
        if not state.get('budget_warning'):
            state['budget_warning'] = True
            raise ValueError(
                f'Removal review required: {fraction:.1%} beyond numerical exclusions. '
                'Review evidence and exact scope under the stress policy in the prompt. '
                'Resubmit with a specific removal_review explanation.'
            )
        if not isinstance(proposal.get('removal_review'), str) or not proposal['removal_review'].strip():
            raise ValueError('Explain the reviewed removal evidence and scope in removal_review')
    state['quality'] = proposal
    state['removal_fraction'] = fraction
    # An accepted quality proposal completes the session (in 247 finished sessions no model revised after acceptance).
    return dict(
        accepted=True,
        evidence=state['evidence'],
        types=state['types'],
        quality=proposal,
        removal_fraction=fraction,
        content='Quality decisions accepted, everything not listed kept; the session is complete.'
        + (' Kept, labelled, by the code checks of removals (decisions 0017, 0025): ' + json.dumps(retained) if retained else ''),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action')
    parser.add_argument('args', nargs='+')
    args = parser.parse_args()
    dest = Path.cwd()
    if args.action == 'tool':
        tool(*args.args, dest)
        return
    packet = read(args.args[0])
    refs = packet['refs']
    spec = packet['spec']
    action = args.action
    if action == 'prepare':
        prepare(spec, dest)
    elif action == 'markers':
        markers(*refs, dest)
    elif action == 'subset':
        subset(*refs, packet['index'], dest)
    elif action == 'compute':
        compute(*refs, dest)
    elif action == 'deg-batch':
        deg_batch(refs[0], packet['indices'], dest)
    elif action == 'assemble':
        assemble(refs[0], refs[1:], dest)
    elif action == 'agent':
        save(dest / 'agent.json', agent_spec(spec, refs[0], packet['kind'], packet['request_id']))
    elif action == 'apply':
        apply_lineage(*refs, dest)
    elif action == 'merge':
        merge(refs[0], refs[1], refs[2:], dest, packet.get('skipped', ()))
    else:
        raise ValueError('Unknown zoom-in operation')


if __name__ == '__main__':
    main()
    from .common import leave
    leave()
