"""Scientific fixture checks; these proposals are fixtures, not live acceptance."""
import json

import pytest

import anndata as an
import numpy as np
import pandas as pd
import scipy.sparse as sp

from ecarsi.agent.session import immutable, reference, verified
from ecarsi.stages.common import sealed
from ecarsi.stages.zoomin import prepare, markers, subset, compute, deg, assemble, apply_lineage, merge, tool
from ecarsi.files import save


def lineage(tmp_path):
    """One zoomed lineage (Epithelial) and one kept as is (Immune), assembled to lineage evidence; every
    type and quality decision keep."""
    rng = np.random.default_rng(12)
    n = 160
    counts=rng.poisson(1.,(n,60)).astype('float32')
    counts[:80, :15] += 6
    counts[80:, 15:30] += 6
    obs=pd.DataFrame({'msp_ann_coarse':['Epithelial']*80+['Immune']*80,
        'msp_ann_fine':['epithelial']*80+['immune']*80,'sample_id':['a','b']*80,
        'source_unit':['source']*n,'eca_source_cell_id':[f'original-{i}' for i in range(n)],
        'pct_counts_mt':[2.]*n,'n_genes_by_counts':(counts>0).sum(axis=1).astype(float),
        'total_counts':counts.sum(axis=1),'doublet_score':[.05]*n},index=[f'cell-{i}' for i in range(n)])
    data = an.AnnData(np.log1p(counts), obs=obs)
    data.layers['counts'] = counts.copy()
    data.obsp['connectivities']=sp.eye(n,format='csr')
    data.obsm['X_umap']=rng.normal(size=(n,2)).astype('float32')
    source = tmp_path / 'source'
    source.mkdir()
    data.write_h5ad(source / 'annotated.h5ad')
    publication=sealed(source,source/'final.json',state='complete',n_survived=n)
    cfg=dict(batch_col='sample_id',species='human',tissue='fixture',min_cells=20,
             max_refinements=2,compute_backend='cpu',n_top_genes=30,n_pcs=10,n_neighbors=10)
    def folder(name):
        p = tmp_path / name
        p.mkdir()
        return p

    prep = folder('prepare')
    prepare(dict(input=publication, config=cfg, run_id='test'), prep)
    prepared=reference(prep/'prepared.json')
    plan=immutable(tmp_path/'plan.json',dict(accepted=True,evidence=prepared,proposal={'lineages':[
        dict(name='Epithelial',coarse_labels=['Epithelial'],zoom=True,n_cells=80),
        dict(name='Immune',coarse_labels=['Immune'],zoom=False,n_cells=80)]}))
    shared = folder('markers')
    markers(prepared, plan, shared)
    part = folder('subset')
    subset(prepared, plan, 0, part)
    output = folder('compute')
    compute(reference(part / 'subset.json'), reference(shared / 'markers.json'), output)
    ref = reference(output / 'prepared.json')
    bundle = verified(ref)
    comparisons=[]
    for i in range(len(bundle['tasks'])):
        dest = folder('deg-' + str(i))
        deg(ref, i, dest)
        comparisons.append(reference(dest / 'result.json'))
    evidence_dir = folder('evidence')
    assemble(ref, comparisons, evidence_dir)
    evidence=reference(evidence_dir/'evidence.json')
    ad=an.read_h5ad(output/'integrated.h5ad')
    from zmip.scheduled import TYPE_KEY,QUALITY_KEY,partitions
    groups=sorted(ad.obs[TYPE_KEY].astype(str).unique())
    types=dict(cluster_key=TYPE_KEY,clusters=[dict(cluster_id=c,coarse_label='Epithelial',fine_label='type '+c,
        merge_target=None,action='keep',confidence='high',evidence={k:'fixture evidence' for k in ('distinctness','markers','foreign','merge')},
        rationale='fixture identity') for c in groups])
    quality=dict(cluster_key=QUALITY_KEY,clusters=[dict(cluster_id=str(q),decisions=[dict(type_clusters=list(row.index[row.gt(0)]),
        action='keep',confidence='high',evidence='fixture QC',rationale='fixture retention')]) for q,row in partitions(ad.obs).iterrows()])
    return dict(n=n,data=data,cfg=cfg,folder=folder,prepared=prepared,plan=plan,evidence=evidence,ad=ad,types=types,quality=quality)


def test_zoom_handoffs_and_exact_global_conservation(tmp_path):
    from zmip.scheduled import TYPE_KEY,QUALITY_KEY
    built=lineage(tmp_path)
    n,data,cfg,folder,prepared,plan,evidence,ad,types,quality=(built[k] for k in
        ('n','data','cfg','folder','prepared','plan','evidence','ad','types','quality'))
    decision=immutable(tmp_path/'decision.json',dict(accepted=True,evidence=evidence,types=types,quality=quality))
    applied = folder('apply')
    apply_lineage(evidence, decision, applied)
    import h5py
    with h5py.File(applied / 'annotated.h5ad', 'r') as h:  # obs and UMAP only (2026-12-05); the merge reads obs
        assert 'X' not in h and not len(h['layers']) and list(h['obsm']) == ['X_umap']
    # 2026-12-05: the subset holds obs, var and X; compute gathers the counts from the cross-sample file and the
    # lineage's integrated.h5ad goes without them
    with h5py.File(tmp_path / 'subset' / 'subset.h5ad', 'r') as h:
        assert 'X' in h and not len(h['layers']) and not len(h['obsm']) and not len(h['obsp'])
    with h5py.File(tmp_path / 'compute' / 'integrated.h5ad', 'r') as h:
        assert 'counts' not in h['layers'] and 'X_umap' in h['obsm']
    merged = folder('merge')
    merge(prepared, plan, [reference(applied / 'final.json')], merged)
    final = verified(reference(merged / 'final.json'))
    kept = an.read_h5ad(merged / 'annotated_zmip.h5ad')
    ledger=pd.read_csv(merged/'cell_exclusions.csv.gz',dtype=str,keep_default_na=False)
    assert final['n_input']==n and len(kept)+len(ledger)==n
    assert set(kept.obs_names)|set(ledger.cell_uid)==set(data.obs_names)
    assert set(data.obs_names[80:])<=set(kept.obs_names)  # skipped lineage stays
    rows = data[kept.obs_names]  # the merge's matrices come from the cross-sample input, not the lineage files
    for a, b in ((kept.X, rows.X), (kept.layers['counts'], rows.layers['counts'])):
        assert np.array_equal(sp.csr_matrix(a).toarray(), sp.csr_matrix(b).toarray())
    # the lineage page is drawn and published where the round report links it (#26)
    assert (applied/'report.html').is_file() and (merged/'Epithelial'/'report.html').is_file()
    state=immutable(tmp_path/'state.json',dict(evidence=evidence,kind='lineage',read=[],lookups=[],qc=False,types=None,quality=None))
    args = tmp_path / 'args.json'
    save(args, {})
    status = folder('status')
    tool('annotation_status', state['path'], str(args), status)
    result = json.loads((status / 'result.json').read_text())
    assert not result.get('is_error')
    assert result['intersections']

    import copy
    removal=copy.deepcopy(quality)
    for group in removal['clusters']:
        for item in group['decisions']:
            item.update(action='remove', remove_reason='low-quality')
    review_state=immutable(tmp_path/'review-state.json',dict(evidence=evidence,kind='lineage',types=types,
        types_complete=True,quality=None,read=['figures/test.png'],lookups=[{'key':QUALITY_KEY}],qc=True))
    save(args,{'proposal_json':json.dumps(removal)})
    missing_qc=immutable(tmp_path/'missing-qc-state.json',{**verified(review_state),'qc':False})
    missing = folder('missing-qc')
    tool('submit_quality', missing_qc['path'], str(args), missing)
    rejected=json.loads((missing/'result.json').read_text())
    assert rejected['is_error'] and rejected['content'].startswith('Complete required checks: check_qc_scores\n')  # a hint follows
    assert verified(rejected['state'])['types_complete']
    first = folder('first-review')
    tool('submit_quality', review_state['path'], str(args), first)
    warning=json.loads((first/'result.json').read_text())
    assert warning['is_error'] and 'under the stress policy' in warning['content'] and '"amend": true' in warning['content']
    review='Fixture second review: the exact QC intersections have decisive dying-cell evidence.'
    save(args,{'proposal_json':json.dumps({'amend':True,'removal_review':review})})  # the rest of the rejected proposal stands
    second = folder('second-review')
    tool('submit_quality', warning['state']['path'], str(args), second)
    confirmed = json.loads((second / 'result.json').read_text())
    assert not confirmed.get('is_error')
    accepted=verified(confirmed['state'])['quality']
    assert accepted['removal_review']==review and len(accepted['clusters'])==len(removal['clusters'])

    # decision 0034: the agent lists only what it does not simply keep; the code keeps the rest, marked by_default
    from zmip.scheduled import partitions
    from ecarsi.stages.release import flag_items
    table={str(q):[str(t) for t in row.index[row.gt(0)]] for q,row in partitions(ad.obs).iterrows()}

    def submit_quality(name, proposal, at):
        save(args, {'proposal_json': json.dumps(proposal)})
        out = folder(name)
        tool('submit_quality', at, str(args), out)
        return json.loads((out / 'result.json').read_text())

    def low(types, **fields):
        return {**dict(type_clusters=types, action='keep', confidence='low', evidence='fixture QC', rationale='fixture doubt'), **fields}

    empty = submit_quality('quality-empty', {'cluster_key': QUALITY_KEY, 'clusters': []}, review_state['path'])
    assert not empty.get('is_error'), empty
    filled = verified(empty['state'])['quality']['clusters']
    assert {g['cluster_id']: g['decisions'][0]['type_clusters'] for g in filled} == table
    assert all(len(g['decisions']) == 1 and g['decisions'][0]['by_default'] for g in filled)
    mixed = next(q for q, types in table.items() if len(types) >= 2)
    other = next(q for q in table if q != mixed)
    # a rejected partial proposal; the amendment fixes it and lists a cluster the code would have kept
    bad = submit_quality('quality-bad', {'cluster_key': QUALITY_KEY, 'clusters': [dict(cluster_id=mixed, decisions=[
        low(table[mixed][:1]), low(table[mixed][1:2], action='reassign', reassign_to='Nowhere', fine_label='x')])]}, review_state['path'])
    assert bad['is_error'] and 'another planned lineage label' in bad['content']
    # an amended 2.0 cluster replaces all its decisions: leaving out the reassigned type cluster is rejected, an
    # explicit keep of it passes
    partial = submit_quality('quality-partial', {'amend': True, 'clusters': [dict(cluster_id=mixed, decisions=[low(table[mixed][:1])]),
                             dict(cluster_id=other, decisions=[low(table[other])])]}, bad['state']['path'])
    assert partial['is_error'] and f"leaves out type clusters {table[mixed][1:2]}" in partial['content'], partial
    keep = low(table[mixed][1:2], confidence='high', rationale='fixture keep')
    amended = submit_quality('quality-amended', {'amend': True, 'clusters': [dict(cluster_id=mixed, decisions=[low(table[mixed][:1]), keep]),
                             dict(cluster_id=other, decisions=[low(table[other])])]}, partial['state']['path'])
    assert not amended.get('is_error'), amended
    groups = {g['cluster_id']: g['decisions'] for g in verified(amended['state'])['quality']['clusters']}
    assert set(groups) == set(table) and groups[other] == [low(table[other])]
    assert groups[mixed][:2] == [low(table[mixed][:1]), keep] and all(d['by_default'] for d in groups[mixed][2:])
    assert sorted(t for d in groups[mixed] for t in d['type_clusters']) == sorted(table[mixed])
    assert all(d['by_default'] for q, decisions in groups.items() if q not in (mixed, other) for d in decisions)
    # needs_review: the two low-confidence keeps, no default keep (no intersection table here, so no size floor)
    items = flag_items(dict(round=1, stage='zoom-in', scope='Epithelial', source=dict(path=str(tmp_path / 'none' / 'annotation_proposal.json'))),
                       verified(amended['state'])['quality'])
    assert sorted(i.cluster for i in items) == sorted([mixed, other]) and {i.confidence for i in items} == {'low'}

    from ecarsi.stages.zoomin import refine_evidence
    from ecarsi.stages.contract import NO_ARGUMENTS
    refinement_state=dict(evidence=evidence,types=types,types_complete=True,quality=quality,read=[],lookups=[{'key':QUALITY_KEY}],qc=True)
    destination=folder('refinement')
    target=str(ad.obs[QUALITY_KEY].value_counts().idxmax())
    result=refine_evidence(refinement_state,dict(target='quality',cluster=target,resolution=5.,reason='fixture mixed QC'),destination)
    assert result['version']==1 and refinement_state['types_complete']
    assert refinement_state['type_scope']==[] and refinement_state['quality'] is None
    refined_bundle=verified(refinement_state['evidence'])
    refined=an.read_h5ad(refined_bundle['files']['integrated.h5ad']['path'])
    pd.testing.assert_series_equal(refined.obs[TYPE_KEY],ad.obs[TYPE_KEY])
    assert target not in set(refined.obs[QUALITY_KEY])
    from ecarsi.stages.zoomin import agent_spec
    from ecarsi.agent.session import validate_spec

    pool = tmp_path / 'pool'
    pool.mkdir(mode=0o700)
    save(pool / 'config.json', {})
    bridge = tmp_path / 'bridge'
    bridge.mkdir(mode=0o700)
    save(bridge / 'config.json', {})
    budget=dict(cpus=1,memory_mb=4096,timeout_seconds=600)
    spec=dict(run_id='zoom-schema',dataset_id='fixture',config=cfg,pool_root=str(pool),bridge_root=str(bridge),
              output_root=str(tmp_path/'agents'),tool_budget=budget,compute_budget=budget)
    for kind,ref in [('plan',prepared),('lineage',evidence)]:
        registered=validate_spec(agent_spec(spec,ref,kind,'parent'))
        assert registered['completion_tool']==('submit_plan' if kind=='plan' else 'submit_quality')
        names=[t['name'] for t in registered['tools']]
        assert 'finalize_annotation' not in names and 'Required order' in registered['prompt']
        assert all(t['parameters']==NO_ARGUMENTS for t in registered['tools'] if t['name']=='annotation_status')
        assert next(t['parameters'] for t in registered['tools'] if t['name']=='list_evidence')=={'type':'object',
            'properties':{'offset':{'type':'integer','minimum':0}},'required':['offset'],'additionalProperties':False}
        assert ('Pending type clusters' in registered['prompt'])==(kind=='lineage')
        assert ('Stress policy: remove' in registered['prompt'])==(kind=='lineage')
        reads={t['name'] for t in registered['tools'] if t.get('read_only')}
        assert {'read_evidence','list_evidence'}<=reads and ('annotation_status' in reads)==(kind=='lineage') and registered['completion_tool'] not in reads
        assert ('search_literature' in reads)==(kind=='lineage')  # lineage sessions search the literature, the plan does not



@pytest.mark.parametrize('reason', ['stress', 'other'])
def test_an_unsupported_removal_stays_labelled_through_merge(tmp_path, monkeypatch, reason):
    """Decisions 0017 and 0025: a stress removal of at least 10 cells whose cluster the stress-gene rule does not
    mark (the fixture has no stress genes), or one as other, which no check can support, stays; its cells carry
    retained_state into annotated_zmip.h5ad, and the tool reply says so. A smaller one stands on the agent's
    reason. The fixture's clusters hold at most 8 cells, so the floor is 5 here."""
    import copy
    import ecarsi.stages.common as common
    monkeypatch.setattr(common,'CHECK_MIN_CELLS',5)
    from zmip.scheduled import QUALITY_KEY,TYPE_KEY,partitions

    built = lineage(tmp_path)
    folder, evidence, ad, types = built['folder'], built['evidence'], built['ad'], built['types']
    table = partitions(ad.obs)
    sizes = table.stack()
    sizes = sizes[sizes.gt(0)].sort_values()
    big,small=sizes.index[-1],sizes.index[0]
    assert sizes.iloc[-1]>=5 and sizes.iloc[0]<5
    quality=copy.deepcopy(built['quality'])
    for group in quality['clusters']:
        row = table.loc[group['cluster_id']]
        present = list(row.index[row.gt(0)])
        group['decisions']=[dict(type_clusters=[t],action='remove' if (group['cluster_id'],t) in (big,small) else 'keep',
            **({'remove_reason':reason} if (group['cluster_id'],t) in (big,small) else {}),
            confidence='high',evidence='fixture',rationale='fixture') for t in present]
    state=immutable(tmp_path/'stress-state.json',dict(evidence=evidence,kind='lineage',types=types,types_complete=True,
        quality=None,read=['figures/test.png'],lookups=[{'key':QUALITY_KEY}],qc=True))
    args = tmp_path / 'stress-args.json'
    save(args, {'proposal_json': json.dumps(quality)})
    out = folder('stress-review')
    tool('submit_quality', state['path'], str(args), out)
    reply = json.loads((out / 'result.json').read_text())
    assert not reply.get('is_error'), reply
    assert 'Kept, labelled, by the code checks' in reply['content']
    accepted=verified(reply['state'])['quality']
    decided={(g['cluster_id'],e['type_clusters'][0]):e for g in accepted['clusters'] for e in g['decisions']}
    assert decided[big]['action']=='keep' and decided[big]['host_adjustment']['state']==reason
    assert decided[small]['action']=='remove'
    decision=immutable(tmp_path/'stress-decision.json',dict(accepted=True,evidence=evidence,types=types,quality=accepted))
    applied = folder('stress-apply')
    apply_lineage(evidence, decision, applied)
    target=set(ad.obs_names[ad.obs[QUALITY_KEY].astype(str).eq(big[0])&ad.obs[TYPE_KEY].astype(str).eq(big[1])])
    retained=pd.read_csv(applied/'annotation_retained.csv',dtype=str)
    assert set(retained.cell)<=target and set(retained.state)=={reason} and len(retained)
    merged = folder('stress-merge')
    merge(built['prepared'], built['plan'], [reference(applied / 'final.json')], merged)
    kept=an.read_h5ad(merged/'annotated_zmip.h5ad',backed='r')
    states=kept.obs['retained_state'].astype(str)
    assert set(states[states.ne('')].index)==set(retained.cell)
    kept.file.close()


def test_the_host_removes_the_rules_stress_cells_unless_the_agent_keeps_them(tmp_path, monkeypatch):
    """#68 (owner's option B): the zoom-in stress rule picks the cells; they go at apply with code stress, unless
    the agent keeps their 2.0 cluster with keep_stress and evidence, and then they stay labelled. keep_stress on
    a cluster without stress cells is refused. The fixture has no panel genes, so the rule is stubbed."""
    import zmip.stress
    from zmip.scheduled import QUALITY_KEY

    picked = {}

    def rule(ad, eligible=None):
        q = ad.obs[QUALITY_KEY].astype(str)
        target = q.value_counts().index[0]
        hit = q.eq(target).to_numpy()
        cells = pd.DataFrame({'stress_overcluster': '0', 'stress_score': np.where(hit, 2.0, 0.1), 'stress_candidate': hit, 'stress': hit},
                             index=ad.obs_names)
        cells.attrs.update(threshold=1.0, resolution=1.0)
        clusters = pd.DataFrame([dict(overcluster='0', n_cells=int(hit.sum()), n_panel_genes=4, panel_genes='FOS:2.00|JUN:2.00|EGR1:2.00|IER2:2.00',
                                      candidate=True, n_stress=int(hit.sum()))])
        picked.update(cluster=target, cells=set(ad.obs_names[hit]))
        return cells, clusters

    monkeypatch.setattr(zmip.stress, 'stress_cells', rule)
    built = lineage(tmp_path)
    folder, evidence, types, quality = built['folder'], built['evidence'], built['types'], built['quality']
    other = next(g['cluster_id'] for g in quality['clusters'] if g['cluster_id'] != picked['cluster'])

    def submit(name, proposal):
        state = immutable(tmp_path / f'{name}-state.json', dict(evidence=evidence, kind='lineage', types=types, types_complete=True,
                          quality=None, read=['figures/test.png'], lookups=[{'key': QUALITY_KEY}], qc=True))
        args = tmp_path / f'{name}-args.json'
        save(args, {'proposal_json': json.dumps(proposal)})
        out = folder(name)
        tool('submit_quality', state['path'], str(args), out)
        return json.loads((out / 'result.json').read_text())

    def apply(name, accepted):
        decision = immutable(tmp_path / f'{name}-decision.json', dict(accepted=True, evidence=evidence, types=types, quality=accepted))
        out = folder(name + '-apply')
        apply_lineage(evidence, decision, out)
        return pd.read_csv(out / 'annotation_removed.csv'), pd.read_csv(out / 'annotation_retained.csv', dtype=str)

    refused = submit('refused', {**quality, 'keep_stress': [{'cluster_id': other, 'evidence': 'activated cells'}]})
    assert refused.get('is_error') and 'has no stress cells' in json.dumps(refused)

    removed, retained = apply('rule', verified(submit('rule', quality)['state'])['quality'])
    assert set(removed.cell) == picked['cells'] and removed.reasons.str.contains('"code": "stress"').all() and retained.empty

    keep = {**quality, 'keep_stress': [{'cluster_id': picked['cluster'], 'evidence': 'FOS/JUN are this subtype\'s own activation program'}]}
    removed, retained = apply('kept', verified(submit('kept', keep)['state'])['quality'])
    assert removed.empty and set(retained.cell) == picked['cells'] and set(retained.state) == {'stress'}
