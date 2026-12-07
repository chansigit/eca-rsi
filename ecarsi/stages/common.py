"""What the stage programs share: sealed bundles and their artifacts, figures for the model, and the DEG
comparisons cross-sample and zoom-in both run. Stage programs import from here, never from each other, so a
change to one stage's file pins and invalidates only that stage's requests (and this file pins them all)."""
import base64
import io
import shutil
from pathlib import Path

from ..files import immutable, read, reference, references, verified, file_digest

BASE = 'msp_leiden_r2.0'  # the cross-sample annotation resolution


def sealed(directory, destination, **metadata):
    paths = [p for p in sorted(directory.rglob("*")) if p.is_file() and not p.name.startswith(".")]
    files = {str(p.relative_to(directory)): ref for p, ref in zip(paths, references(paths))}
    return immutable(destination, {**metadata, "files": files})


def check_bundle(ref):
    bundle = verified(ref)
    items = list(bundle["files"].values())
    if references([item["path"] for item in items]) != items:
        raise ValueError("Sample artifact changed")
    return bundle


MAX_IMAGE_PIXELS = 36_000_000  # Ark's limit per image, from its 400 "Image exceeds the maximum allowed total pixels" (#31)


def png_url(path):
    """A figure as a data URL for the model. A PNG above 512 KiB goes to a 256-colour palette at full size:
    the 418k-cell umap__ann_coarse.png fell from 1.66 MB to 533 KiB. Turns carrying the original timed out
    or failed to parse at the provider for 10 minutes at a time (scale test 2026-10-05). A figure above
    MAX_IMAGE_PIXELS is scaled down to fit: a 4237x9631 figure failed every attempt of an eye_male
    cross-sample session (batch 2, 2026-10-07)."""
    data = Path(path).read_bytes()
    pixels = _pixels(data)
    if len(data) > 512 * 1024 or pixels > MAX_IMAGE_PIXELS:
        from PIL import Image
        image = Image.open(io.BytesIO(data))
        if pixels > MAX_IMAGE_PIXELS:
            scale = (MAX_IMAGE_PIXELS / pixels) ** 0.5
            image = image.resize((int(image.width * scale), int(image.height * scale)), Image.LANCZOS)
        buffer = io.BytesIO()
        image.convert("RGB").quantize(256).save(buffer, "PNG", optimize=True)
        data = buffer.getvalue() if pixels > MAX_IMAGE_PIXELS else min(data, buffer.getvalue(), key=len)
    return "data:image/png;base64," + base64.b64encode(data).decode()


def _pixels(png):
    """Width x height from a PNG's IHDR, without decoding it."""
    return int.from_bytes(png[16:20], 'big') * int.from_bytes(png[20:24], 'big') if png[:8] == b'\x89PNG\r\n\x1a\n' else 0


def artifact(bundle, name):
    ref = bundle['files'][name]
    if reference(ref['path']) != ref:
        raise ValueError('Evidence artifact changed: ' + name)
    return Path(ref['path'])


GENE_SUMMARY = 'cluster_genes.npz'  # msp gene_summary of the integrated.h5ad beside it: what check_genes reads (#57)


def save_gene_summary(data, keys, destination):
    """Write check_genes' table for `data`, just written to destination/integrated.h5ad, naming that file."""
    import numpy as np
    from msp.api import gene_summary
    source = (Path(destination) / 'integrated.h5ad').resolve(strict=True)
    # the path, and since #65 the digest: a restored or moved evidence folder (a replay, #14) still matches by content
    summary = gene_summary(data, keys)  # first: the file is then old enough for sealed() to reuse its digest
    np.savez_compressed(Path(destination) / GENE_SUMMARY, source=np.asarray(str(source)),
                        source_sha256=np.asarray(file_digest(source)), **summary)


def gene_answer(bundle, genes, key, cluster_ids, load):
    """check_genes from the bundle's summary when the summary describes this bundle's integrated.h5ad, by digest or
    (a summary written before #65) by path; each evidence version writes its own. Otherwise, as before, from the
    whole matrix that `load(bundle)` reads."""
    import numpy as np
    from msp.api import gene_table, gene_table_summary
    if GENE_SUMMARY in bundle['files']:
        with np.load(artifact(bundle, GENE_SUMMARY)) as summary:
            matrix = bundle['files']['integrated.h5ad']
            described = (str(summary['source_sha256']) == matrix['sha256'] if 'source_sha256' in summary
                         else str(summary['source']) == matrix['path'])
            if described and key in [str(k) for k in summary['keys']]:
                return gene_table_summary(summary, genes, key, cluster_ids)
    return gene_table(load(bundle), genes, key, cluster_ids)


def qc_answer(bundle, key):
    """check_qc_scores from obs and uns alone: the per-cluster QC table needs no expression matrix (#57)."""
    from types import SimpleNamespace
    from msp.api import qc_table
    from .h5ad import read_obs, read_uns
    path = artifact(bundle, 'integrated.h5ad')
    return qc_table(SimpleNamespace(obs=read_obs(path)), key, read_uns(path, 'msp', 'batch_col'))


def leave():
    """End a stage program that finished without the interpreter's teardown, which unloads scanpy, anndata and
    pandas module by module: 0.3-0.9 s a process (docs/history/IMPORTS_20261206.md). Every output is closed by then
    (files.save, with-blocks); the atexit callbacks (logging, tempfile finalizers) still run and the standard streams
    are flushed. With another Python thread alive this returns, and the normal exit waits for it."""
    import atexit
    import os
    import sys
    import threading
    if threading.active_count() > 1:
        return
    atexit._run_exitfuncs()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0)

def publish_bundle(destination, name, parent=None, **metadata):
    files = {k:v for k,v in verified(parent)['files'].items() if not any(p.startswith('.') for p in Path(k).parts)} if parent else {}
    files.update({str(p.relative_to(destination)): reference(p) for p in sorted(destination.rglob('*'))
                  if p.is_file() and p.name != name and not any(part.startswith('.') for part in p.relative_to(destination).parts)})
    return immutable(destination / name, {**metadata, 'files': files})


def _deg_buffers(prepared_ref):
    """The verified bundle, its DEG plan and the mapped shared buffers: verified once per process
    (each process maps them without loading counts or graphs)."""
    from msp.api import load_deg_input
    bundle=verified(prepared_ref)
    for name in bundle['files']:
        if name.startswith('deg_input/'):
            artifact(bundle,name)
    directory=artifact(bundle,'deg_input/metadata.h5ad').parent
    return bundle,read(artifact(bundle,'deg_plan.json'))['plan'],load_deg_input(directory)


def _deg_frames(bundle,plan,loaded,indices):
    """The tables of every plan item (resolution) the comparisons `indices` belong to, all in one eca-deg call
    (decision 0031): eca-deg reads the matrix once for all of them."""
    from msp.api import compute_deg
    wanted=sorted({bundle['tasks'][i]['plan_index'] for i in indices})
    # Stress uses only top 10; annotation keeps the documented top 50 per view.
    return dict(zip(wanted,compute_deg(loaded,[plan[p] for p in wanted],top_n=50),strict=True))


def _deg_one(prepared_ref,bundle,index,destination,frames):
    """One comparison's result document, from _deg_frames' tables."""
    task=bundle['tasks'][index]
    frame=frames[task['plan_index']][task['cluster']]
    if frame is None:
        raise ValueError('A planned DEG comparison has no eligible reference')
    frame.to_csv(destination/'deg.csv',index=False)
    return immutable(destination/'result.json',dict(prepared=prepared_ref,index=index,task=task,table=reference(destination/'deg.csv')))


def deg(prepared_ref, index, destination):
    """One comparison in the calling process: zoom-in's refine_evidence tool, per comparison of its new evidence."""
    bundle,plan,loaded=_deg_buffers(prepared_ref)
    _deg_one(prepared_ref,bundle,index,destination,_deg_frames(bundle,plan,loaded,[index]))


def deg_batch(prepared_ref, indices, destination):
    """Several comparisons in one pool request (since decision 0031 all of a stage's: control.common.deg_batches):
    the buffers are verified and mapped once, each comparison writes its deg-<i>/result.json (the document deg
    writes), and results.json lists them so assemble takes the batch in place of its members."""
    indices=[int(i) for i in indices]
    if len(set(indices)) != len(indices):
        raise ValueError('A DEG batch lists each comparison once')
    from concurrent.futures import ThreadPoolExecutor
    bundle, plan, loaded = _deg_buffers(prepared_ref)
    frames = _deg_frames(bundle, plan, loaded, indices)
    def one(index):
        folder = destination / ('deg-' + str(index))
        folder.mkdir()
        return _deg_one(prepared_ref,bundle,index,folder,frames)
    # Side by side: each document waits on its fsyncs, not on the CPU; one by one, 30 of them took 17-57 s on
    # Lustre (2026-12-06), eca-deg itself 0.2-0.5 s.
    with ThreadPoolExecutor(min(16, len(indices) or 1)) as pool:
        results = list(pool.map(one, indices))
    immutable(destination/'results.json',dict(prepared=prepared_ref,indices=indices,results=results))


def deg_results(prepared_ref,results):
    """The per-comparison result documents behind `results`: deg's result.json refs (zoom-in's refine_evidence)
    or deg_batch results.json manifests, in any mix."""
    rows=[]
    for r in results:
        doc=verified(r)
        if 'indices' in doc:
            if doc['prepared'] != prepared_ref:
                raise ValueError('DEG batch belongs to different evidence')
            rows.extend(verified(x) for x in doc['results'])
        else:
            rows.append(doc)
    return rows


def assemble(prepared_ref, results, destination, stress=True):
    """stress=False at cross-sample (#68): stress is judged within a lineage, at zoom-in."""
    import pandas as pd
    from msp.api import write_deg_results
    from msp.api import DegTables

    bundle = verified(prepared_ref)
    plan = read(artifact(bundle, 'deg_plan.json'))
    out = {**plan, 'results': []}
    rows=deg_results(prepared_ref,results)
    if sorted(r['index'] for r in rows)!=list(range(len(bundle['tasks']))):
        raise ValueError('Missing or duplicate DEG results')
    by_index={r['index']:r for r in rows}
    for i,task in enumerate(bundle['tasks']):
        r=by_index[i]
        if r['prepared']!=prepared_ref or r['task']!=task or reference(r['table']['path'])!=r['table']:
            raise ValueError('DEG result belongs to different evidence')
        item=plan['plan'][task['plan_index']]
        out['results'].append((item['key'],'global' if task['cluster'] is None else 'local',task['cluster'],pd.read_csv(r['table']['path'],dtype={'group':str},keep_default_na=False)))
    for name in bundle['files']:
        if '/' not in name and name.endswith('.csv') and not name.startswith(('deg_','stress_clusters')):
            shutil.copyfile(artifact(bundle,name),destination/name)
    write_deg_results(out,plan['keys'],str(destination),top_n_de=50,stress=stress)
    with DegTables(destination,BASE) as tables:
        tables.write_database(destination/'deg.sqlite',provenance={'prepared':prepared_ref,'mask':bundle['files']['preannotation_removal.csv'],'coverage':'top 50 per cluster and view'})
    publish_bundle(destination,'evidence.json',prepared_ref,**{k:v for k,v in bundle.items() if k!='files'},prepared=prepared_ref,comparisons=results)


# Stress, dissociation and dying cells (decision 0017). Under the default policy "remove" a removal of at
# least CHECK_MIN_CELLS cells stands only on evidence the code checks; otherwise, and always under "keep",
# its cells stay with their identity labels and obs['retained_state'] names the state.
STRESS_STATES = ('stress', 'dissociation', 'dying')
STRESS_POLICIES = ('remove', 'keep')
CHECK_MIN_CELLS = 10  # below this an agent's removal stands on its reason (owner, 2026-10-05); msp has no DEG there
DYING_AUC, DYING_P = 0.7, 0.05
FRAGMENT_DROP_PCT = 50.0  # msp DROP_PCT_THRESH: a fragment more than half dropped upstream is not a state
STRESS_HOST_POLICY = 'stress_policy_v1'
RETAINED = 'retained_state'


def stress_policy(spec):
    return spec.get('config', {}).get('stress_policy', 'remove')


def stress_flags(bundle, column='stress'):
    """(key, cluster) pairs msp marks in stress_clusters.csv. 'stress': more than 3 of the cluster's top 10 DEG
    genes are heat-shock or immediate-early genes, in its global or its local view. 'mito': a small cluster (under a
    quarter of its local siblings' cells) has more than 3 mitochondrial genes among its top 10 against them (owner,
    2026-10-06); a table from before has no such column."""
    import pandas as pd
    if 'stress_clusters.csv' not in bundle['files']:
        return set()
    table = pd.read_csv(artifact(bundle, 'stress_clusters.csv'), dtype=str, keep_default_na=False)
    if column not in table:
        return set()
    hit = table[table[column].str.lower().eq('true')]
    return set(zip(hit.key, hit.cluster))


def clearly(obs, target, comparison, column, sign=1):
    """(True, note) when the target cells are clearly above the comparison cells on an obs column (sign -1:
    clearly below): one-sided Mann-Whitney with AUC >= 0.7 and p < 0.05, the standard of every code check of an
    agent's removal; False also with fewer than CHECK_MIN_CELLS measured cells on either side."""
    from scipy.stats import mannwhitneyu
    if column not in obs:
        return False, column + ' missing'
    a = sign * obs.loc[target, column].astype(float).dropna().to_numpy()
    b = sign * obs.loc[comparison, column].astype(float).dropna().to_numpy()
    if min(len(a), len(b)) < CHECK_MIN_CELLS:
        return False, column + ': too few measured cells'
    u, p = mannwhitneyu(a, b, alternative='greater')
    auc = u / (len(a) * len(b))
    return bool(auc >= DYING_AUC and p < DYING_P), f'{column} AUC {auc:.2f} p {p:.2g}'


def dying_evidence(obs, target, comparison):
    """(supported, note): the target cells have a clearly higher mitochondrial fraction or clearly fewer
    genes than the comparison cells."""
    notes = []
    for column, sign in (('pct_counts_mt', 1), ('n_genes_by_counts', -1)):
        supported, note = clearly(obs, target, comparison, column, sign)
        notes.append(note)
        if supported:
            return True, '; '.join(notes)
    return False, '; '.join(notes)


def comparison_cells(obs, same_identity, removing):
    """Cells of the same identity that no decision removes; all cells no decision removes when fewer than 10."""
    near = same_identity & ~removing
    return near if near.sum() >= CHECK_MIN_CELLS else ~removing


def guard_stress(entry, policy, n_cells, flagged, dying_check, mito=False, rule=None):
    """Apply the stress policy to one removal in place; True when it became a keep. `flagged`: the stress-gene
    rule marks the target's cluster; `mito`: the mitochondrial rule does, which supports a dying removal as
    `dying_check()` -> (supported, note) does. `rule`: a host rule decides stress and dissociation itself (zoom-in,
    #68), so no agent removal of those stands; the text says why. The tool reply and needs_review read
    host_adjustment; requested_* keep what the agent asked for."""
    state = entry.get('remove_reason')
    if entry.get('action') != 'remove' or state not in STRESS_STATES:
        return False
    if policy == 'remove' and n_cells < CHECK_MIN_CELLS:
        return False
    if policy == 'keep':
        supported, note = False, 'stress policy keep'
    elif state == 'dying':
        supported, note = ((True, 'stress_clusters.csv marks the cluster mito (more than 3 of its top 10 genes against '
                            'its local siblings are mitochondrial genes)') if mito else dying_check())
    elif rule:
        supported, note = False, rule
    else:
        supported, note = flagged, ('stress_clusters.csv marks the cluster' if flagged else
                                    'stress_clusters.csv does not mark the cluster (more than 3 of its top 10 DEG genes are stress genes)')
    if supported:
        entry['host_evidence'] = note
        return False
    entry.update(requested_action='remove', requested_remove_reason=state, action='keep', remove_reason=None,
                 review_required=True, host_adjustment=dict(policy=STRESS_HOST_POLICY, stress_policy=policy, state=state,
                 n_cells=int(n_cells), evidence=note, reason=(f'Stress policy keep: {state} cells stay, labelled.' if policy == 'keep'
                 else f'The {state} removal is not supported by the code check; its cells stay, labelled.')))
    return True


TYPE_KEPT_POLICY = 'type_kept_v1'
KEPT_BY = {STRESS_HOST_POLICY: 'The type phase kept this cluster under the stress policy (decision 0017)',
           TYPE_KEPT_POLICY: 'The type phase kept this cluster'}


def type_kept(type_clusters):
    """{cluster: policy} of the clusters an accepted type proposal keeps: under the stress policy when the host
    turned the agent's removal into a keep (#30), else by the agent's own keep (#71)."""
    return {str(e['cluster_id']): STRESS_HOST_POLICY if e.get('host_adjustment', {}).get('policy') == STRESS_HOST_POLICY
            else TYPE_KEPT_POLICY for e in type_clusters if e['action'] != 'remove'}


def guard_retained_drops(proposal, kept, sizes):
    """Cross-sample inspect may not drop a cluster the type phase kept under the stress policy (#30), nor one of
    fewer than CHECK_MIN_CELLS cells the type phase kept (#71: a removal that small, which no check judges, stands
    only when both phases ask for it): the drop becomes a flag, which needs_review lists. A larger cluster the type
    phase kept goes when the check of the quality verdict supports the drop (guard_unchecked_drops). Cells a cell
    rule drops inside a cluster kept under the stress policy are flagged too. `kept` is type_kept(), `sizes` the
    whole clusters' cells. In place, like msp's batch guard; {cluster: policy} adjusted."""
    adjusted = {}
    for entry, scope in [*((e, 'cluster') for e in proposal['clusters']), *((e, 'cells') for e in proposal.get('cell_actions', []))]:
        policy = kept.get(str(entry['cluster']))
        if policy == TYPE_KEPT_POLICY and (scope == 'cells' or sizes.get(str(entry['cluster']), 0) >= CHECK_MIN_CELLS):
            continue
        if policy and entry.get('action') == 'drop':
            entry.update(requested_action='drop', action='flag', review_required=True, host_adjustment=dict(
                policy=policy, reason=KEPT_BY[policy] + '; quality flags it for review instead of dropping it.'))
            adjusted[str(entry['cluster'])] = policy
    return dict(sorted(adjusted.items()))


def small_type_removals(type_clusters, quality_clusters, sizes):
    """The clusters of fewer than CHECK_MIN_CELLS cells the type phase removes and the quality phase does not drop:
    no check judges a removal that small, so it stands only when both phases ask for it (owner, 2026-11-06)."""
    drops = {str(e['cluster']) for e in quality_clusters if e.get('action') == 'drop'}
    return sorted(str(e['cluster_id']) for e in type_clusters if e['action'] == 'remove'
                  and sizes.get(str(e['cluster_id']), 0) < CHECK_MIN_CELLS and str(e['cluster_id']) not in drops)


def guard_small_type_removals(proposal, type_clusters, sizes):
    """In place on a quality proposal: each cluster of small_type_removals() becomes a flag whose host_adjustment
    records the type phase's removal; finalize keeps its cells, labelled with that reason (retained_state), and
    needs_review lists them (removal_retained). Returns {cluster: host_adjustment}."""
    removals = {str(e['cluster_id']): e for e in type_clusters}
    small = set(small_type_removals(type_clusters, proposal['clusters'], sizes))
    adjusted = {}
    for entry in proposal['clusters']:
        cluster = str(entry['cluster'])
        if cluster in small:
            n = int(sizes.get(cluster, 0))
            entry.update(requested_action=entry['action'], action='flag', review_required=True, host_adjustment=dict(
                policy=REMOVAL_CHECK_POLICY, state=removals[cluster]['remove_reason'], n_cells=n,
                evidence=f'the type phase removes these {n} cells, fewer than the {CHECK_MIN_CELLS} a check needs, and quality does not drop them',
                reason='A removal of fewer than 10 cells stands only when both phases ask for it; its cells stay, labelled.'))
            if entry.get('by_default'):  # not listed by the agent (decision 0034): its needs_review flag says why
                entry['rationale'] = entry['host_adjustment']['evidence']
            adjusted[cluster] = entry['host_adjustment']
    return adjusted


# Every other removal an agent asks for (decision 0025): one of at least CHECK_MIN_CELLS cells stands only when
# the code check of its reason supports it; otherwise its cells stay with their identity labels, obs
# retained_state names the reason and needs_review lists them (removal_retained). Stress, dissociation and dying
# have their checks above; batch is msp's batch guard; ambient (decontX's contamination check, decision 0023)
# and other name nothing a check could support.
REMOVAL_CHECK_POLICY = 'removal_check_v1'
LOW_QUALITY_TESTS = (('n_genes_by_counts', -1), ('total_counts', -1), ('pct_counts_mt', 1))
DOUBLET_SHARE = 0.5  # msp's doublet cluster: half of its cells above their library's doublet threshold
OWN_MARKER_SHARE = 0.5  # a doublet keeps half of its lineage's own-marker positivity (zoom-in's reassign rule)
VERDICT_REASONS = {'artifact-doublet': 'doublet', 'artifact-lowquality': 'low-quality', 'artifact-ambient': 'ambient'}
# A cell rule drops only on these QC metrics, on the bad side (+1: above the line, -1: below it), and only beyond the
# outliers of its cluster: OUTLIER_MADS times the cluster's MAD from its median, on the log1p scale for genes and
# counts (owner, 2026-11-06). OUTLIER_MADS is osp's nmads and mt_nmads.
CELL_RULE_SIDES = {'pct_counts_mt': 1, 'n_genes_by_counts': -1, 'total_counts': -1, 'log1p_n_genes_by_counts': -1,
                   'log1p_total_counts': -1}
OUTLIER_MADS = 5
_TARGET = '__removal__'


def own_genes(counts, labels, target):
    """Genes detected in at least 30 % of the target cells and at most 5 % of every other group of `labels`
    (msp own_gene_counts): a cell type has some; a defect, or a doublet of two known types, has none."""
    import numpy as np
    from msp.api import own_gene_counts
    groups = np.where(np.asarray(target, dtype=bool), _TARGET, np.asarray(labels).astype(str))
    # ponytail: binarises the whole matrix per removal; per-group detection counts once if a stage gets slow
    return own_gene_counts(counts, groups, [_TARGET], min_cells=CHECK_MIN_CELLS).get(_TARGET, 0)


def removal_evidence(reason, obs, target, rest, counts, labels, foreign=None):
    """(supported, note) for an agent's removal of the target cells for `reason`, against `rest`, the cells
    nothing removes; the target's own genes are counted against the groups of `labels` (own_genes). foreign
    (zoom-in only): (the lineage's foreign-score columns, the target's own-marker positivity, the lineage's).
    low-quality: clearly fewer genes or counts, or a clearly higher mitochondrial fraction, and no gene of its own.
    doublet: half or more of the cells above their library's doublet threshold and no gene of its own (msp's
    doublet cluster); or, in a lineage, another lineage's markers clearly higher while the cells keep half of
    the lineage's own-marker positivity (the doublet of zoom-in's reassign rule). Anything else: unsupported."""
    from msp.api import doublet_above
    if reason not in ('low-quality', 'doublet'):
        return False, f'no code check can support a removal as {reason}'
    n_own = own_genes(counts, labels, target)
    own = f'{n_own} genes of its own'
    if reason == 'low-quality':
        hits = [clearly(obs, target, rest, column, sign) for column, sign in LOW_QUALITY_TESTS]
        return any(ok for ok, _ in hits) and n_own == 0, '; '.join([note for _, note in hits] + [own])
    share = float(doublet_above(obs.loc[target]).mean())
    notes = [f'{share:.0%} above their library doublet threshold', own]
    if share >= DOUBLET_SHARE and n_own == 0:
        return True, '; '.join(notes)
    if foreign:
        columns, mine, lineage = foreign
        hits = [note for ok, note in (clearly(obs, target, rest, column) for column in columns) if ok]
        keeps = mine is not None and bool(lineage) and mine >= OWN_MARKER_SHARE * lineage
        share_of = 'unknown' if mine is None or not lineage else f'{mine / lineage:.0%}'
        notes += [', '.join(hits) if hits else 'no other lineage clearly higher', f"{share_of} of the lineage's own-marker positivity"]
        if hits and keeps:
            return True, '; '.join(notes)
    return False, '; '.join(notes)


def guard_removal(entry, n_cells, check):
    """Decision 0025 on one removal, in place, after guard_stress; True when it became a keep. check() ->
    (supported, note) runs for a removal of at least CHECK_MIN_CELLS cells whose reason has no check of its own."""
    reason = entry.get('remove_reason')
    if entry.get('action') != 'remove' or reason in STRESS_STATES or n_cells < CHECK_MIN_CELLS:
        return False
    supported, note = check()
    if supported:
        entry['host_evidence'] = note
        return False
    entry.update(requested_action='remove', requested_remove_reason=reason, action='keep', remove_reason=None,
                 review_required=True, host_adjustment=dict(policy=REMOVAL_CHECK_POLICY, state=reason, n_cells=int(n_cells),
                 evidence=note, reason=f'The {reason} removal is not supported by the code check; its cells stay, labelled.'))
    return True


def guard_unchecked_drops(proposal, check, cell_check):
    """Decision 0025 on cross-sample inspect, after guard_retained_drops, in place. A whole-cluster drop stands
    only when the check of its verdict's reason supports it (VERDICT_REASONS; ambiguous and real name none),
    else it becomes a flag; so does a cell rule's drop that cell_check does not support (cell_rule_evidence).
    check(cluster, reason) and cell_check(rule) -> (n_cells, supported, note). Returns the adjusted entries'
    {cluster: host_adjustment}."""
    adjusted = {}
    for entry in proposal['clusters']:
        if entry.get('action') != 'drop':
            continue
        reason = VERDICT_REASONS.get(entry.get('verdict'), entry.get('verdict'))
        n_cells, supported, note = check(str(entry['cluster']), reason)
        if n_cells < CHECK_MIN_CELLS:
            continue
        if supported:
            entry['host_evidence'] = note
            continue
        entry.update(requested_action='drop', action='flag', review_required=True, host_adjustment=dict(
            policy=REMOVAL_CHECK_POLICY, state=reason, n_cells=int(n_cells), evidence=note,
            reason=f'The {reason} drop is not supported by the code check; its cells stay, flagged for review.'))
        adjusted[str(entry['cluster'])] = entry['host_adjustment']
    for entry in proposal.get('cell_actions', []):
        if entry.get('action') != 'drop':
            continue
        n_cells, supported, note = cell_check(entry)
        if supported:
            entry['host_evidence'] = note
            continue
        entry.update(requested_action='drop', action='flag', review_required=True, host_adjustment=dict(
            policy=REMOVAL_CHECK_POLICY, state=entry.get('reason', 'other'), n_cells=int(n_cells), evidence=note,
            reason='The cell rule is not supported by the code check; its cells stay, flagged for review.'))
        adjusted.setdefault(str(entry['cluster']), entry['host_adjustment'])
    return dict(sorted(adjusted.items()))


def cell_rule_evidence(rule, obs, cluster, counts):
    """(n_cells, supported, note) for a cell rule's drop over the cells of `cluster` (a mask): it stands only for
    low quality, on a metric of CELL_RULE_SIDES cut on its bad side, with the line beyond the cluster's median by
    OUTLIER_MADS MADs (log1p scale for genes and counts; a cluster whose MAD is 0 has no outliers to cut), and,
    over CHECK_MIN_CELLS cells or more, no gene of the cut cells' own against the rest of the cluster. The median
    and MAD are the whole cluster's, cells on the rule list P included, and not per sample (owner, 2026-11-06)."""
    import numpy as np
    from msp.api import INSPECTION_OPS
    metric, side, value = rule['metric'], CELL_RULE_SIDES.get(rule['metric']), float(rule['value'])
    x = obs[metric].to_numpy(dtype=float) if metric in obs else np.full(len(obs), np.nan)
    with np.errstate(invalid='ignore'):
        hit = np.asarray(cluster, dtype=bool) & INSPECTION_OPS[rule['op']](x, value)  # as msp applies it: NaN never matches
    n_cells = int(hit.sum())
    if rule.get('reason') != 'low-quality' or side is None:
        return n_cells, False, ('a cell rule drops only for low quality, on ' + ', '.join(CELL_RULE_SIDES)
                                + f'; this one is {rule.get("reason")} on {metric}')
    if (side > 0) != (rule['op'] in ('>', '>=')):
        return n_cells, False, f'{metric} is cut only on its {"high" if side > 0 else "low"} side'
    log = side < 0 and not metric.startswith('log1p_')
    values = x[np.asarray(cluster, dtype=bool)]
    values = values[np.isfinite(values)]
    if log:
        values, value = np.log1p(values), float(np.log1p(value))
    median = float(np.median(values)) if len(values) else float('nan')
    mad = float(np.median(np.abs(values - median))) if len(values) else 0.0
    bound = median + side * OUTLIER_MADS * mad
    scale = 'log1p ' if log else ''
    note = (f'{n_cells} cells; {scale}{metric} line {value:.3g}, cluster median {median:.3g}, MAD {mad:.3g}, '
            f'outliers {"above" if side > 0 else "below"} {bound:.3g}')
    if not mad > 0 or side * (value - bound) < 0:
        return n_cells, False, note + ': the line cuts into the body of the cluster'
    if n_cells < CHECK_MIN_CELLS:
        return n_cells, True, note
    inside = np.flatnonzero(np.asarray(cluster, dtype=bool))
    n_own = own_genes(counts[inside], np.full(len(inside), 'rest'), hit[inside])
    return n_cells, n_own == 0, note + f'; {n_own} genes of their own against the rest of the cluster'


FRAGMENT_TESTS = ('decontX', 'dissociation', 'doublet', 'mt')  # msp minor-sibling QC, columns <test>_significant; since #70 msp
# writes only doublet and mt, the other two are read from tables written before


def fragment_reasons(table):
    """{fragment: {'tests': [...]}} for msp's removed minor-sibling fragments: the tests that hit, and 'dropped
    upstream' when more than half its cells were (#27: needs_review lists fragment removals by test)."""
    out = {}
    for row in table.to_dict('records'):
        if str(row.get('recommend_removal', '')).lower() != 'true':
            continue
        tests = [t for t in FRAGMENT_TESTS if str(row.get(t + '_significant', '')).lower() == 'true']
        dropped = str(row.get('pct_drop_upstream', '')).strip()
        if dropped and dropped != 'nan' and float(dropped) > FRAGMENT_DROP_PCT:
            tests.append('dropped upstream')
        out[str(row['subcluster'])] = dict(tests=tests)
    return out


def soft_fragments(table):
    """{fragment: state} of msp minor-sibling fragments removed only by their mitochondrial test: no doublet hit
    and not more than half dropped upstream. Kept under the policy keep, labelled dying. (A table from before
    #70 may still mark dissociation: such a fragment is kept as dissociation.)"""
    def hit(row, name):
        return str(row.get(name + '_significant', '')).lower() == 'true'
    soft = {}
    for row in table.to_dict('records'):
        if str(row.get('recommend_removal', '')).lower() != 'true' or hit(row, 'decontX') or hit(row, 'doublet'):
            continue
        dropped = str(row.get('pct_drop_upstream', '')).strip()
        if dropped and dropped != 'nan' and float(dropped) > FRAGMENT_DROP_PCT:
            continue
        if hit(row, 'dissociation') or hit(row, 'mt'):
            soft[str(row['subcluster'])] = 'dissociation' if hit(row, 'dissociation') else 'dying'
    return soft


def fragment_table(bundle):
    import pandas as pd
    try:
        return pd.read_csv(artifact(bundle, 'minor_sibling_qc.csv'), dtype=str, keep_default_na=False)
    except pd.errors.EmptyDataError:  # msp writes a bare newline when no minor sibling fragment exists
        return pd.DataFrame(columns=['subcluster', 'recommend_removal'])


def mark_retained(obs, cells):
    """obs['retained_state'] from {cell: state}; a cell keeps the state it was first retained for."""
    import pandas as pd
    current = obs[RETAINED].astype(object).fillna('').astype(str) if RETAINED in obs else pd.Series('', index=obs.index)
    new = pd.Series(cells, dtype=object).reindex(obs.index).fillna('')
    obs[RETAINED] = pd.Categorical(current.where(current != '', new))
