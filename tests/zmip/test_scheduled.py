import copy

import pandas as pd
import pytest

from zmip.scheduled import KEPT_BY_DEFAULT, TYPE_KEY, QUALITY_KEY, apply_decisions, validate_quality


def test_nonnested_quality_intersections_preserve_types_and_reassignments():
    obs = pd.DataFrame({TYPE_KEY: ['0', '1', '0', '1'], QUALITY_KEY: ['a', 'a', 'b', 'b']},
                       index=['001', 'NA', '003', '004'])
    types = {'cluster_key': TYPE_KEY, 'clusters': [dict(cluster_id=c, coarse_label='Epithelial',
        fine_label='Fine '+c, merge_target=None, action='keep', confidence='high',
        evidence={k:'observed evidence' for k in ('distinctness','markers','foreign','merge')},
        rationale='observed identity') for c in ('0','1')]}
    def decision(ids, action='keep', **extra):
        return dict(type_clusters=ids, action=action, confidence='high',
                    evidence='specific marker and QC evidence', rationale='observed evidence', **extra)
    quality = {'cluster_key': QUALITY_KEY, 'clusters': [
        dict(cluster_id='a', decisions=[decision(['0'], 'remove', remove_reason='dying'),decision(['1'])]),
        dict(cluster_id='b', decisions=[decision(['0']),decision(['1'], 'reassign', reassign_to='Immune',fine_label='T cell')])]}
    original = obs.copy(deep=True)
    out, rm, ra, _ = apply_decisions(obs,types,quality,['Epithelial'],['Immune'],'Epithelial')
    pd.testing.assert_frame_equal(obs,original)
    assert list(rm.cell)==['001'] and list(ra.cell)==['004']
    assert out.loc['NA','msp_ann_fine']=='Fine 1' and out.loc['003','msp_ann_fine']=='Fine 0'
    assert out.loc['004','msp_ann_coarse']=='Immune'
    # the prompt's default (owner 2026-12-05): one keep naming all the type clusters of a 2.0 cluster; each cell keeps its type
    whole = copy.deepcopy(quality)
    whole['clusters'][0]['decisions'] = [decision(['0', '1'])]
    out, rm, _, _ = apply_decisions(obs,types,whole,['Epithelial'],['Immune'],'Epithelial')
    assert rm.empty and out.loc['001','msp_ann_fine']=='Fine 0' and out.loc['NA','msp_ann_fine']=='Fine 1'
    bad = copy.deepcopy(quality)
    bad['clusters'][0]['decisions'].append(decision(['0']))
    with pytest.raises(ValueError, match='disjoint'):
        validate_quality(bad, obs, ['Immune'])
    bad = copy.deepcopy(quality)
    bad['cluster_key'] = TYPE_KEY
    with pytest.raises(ValueError, match='2.0'):
        validate_quality(bad, obs, ['Immune'])
    quality['clusters'][0]['decisions'][0]['remove_reason']='batch'
    _,rm,_,normalized=apply_decisions(obs,types,quality,['Epithelial'],['Immune'],'Epithelial')
    assert rm.empty and normalized[0]['decisions'][0]['review_required']


def test_what_the_agent_does_not_list_is_kept_by_default():
    """Decision 0034: the agent lists only removals, reassignments and keeps it wants reviewed. The code keeps every
    2.0 cluster it leaves out and every type intersection a listed cluster does not name, at high confidence, marked
    by_default; listed intersections must still be disjoint and present."""
    obs = pd.DataFrame({TYPE_KEY: ['0', '1', '0', '1', '2'], QUALITY_KEY: ['a', 'a', 'b', 'b', 'b']},
                       index=['c0', 'c1', 'c2', 'c3', 'c4'])
    types = {'cluster_key': TYPE_KEY, 'clusters': [dict(cluster_id=c, coarse_label='Epithelial', fine_label='Fine ' + c,
        merge_target=None, action='keep', confidence='high', rationale='observed identity',
        evidence={k: 'observed evidence' for k in ('distinctness', 'markers', 'foreign', 'merge')}) for c in ('0', '1', '2')]}

    def default(ids):
        return dict(type_clusters=ids, action='keep', confidence='high', evidence=KEPT_BY_DEFAULT, rationale=KEPT_BY_DEFAULT,
                    by_default=True)

    empty = {'cluster_key': QUALITY_KEY, 'clusters': []}
    assert validate_quality(empty, obs, ['Immune']) == [dict(cluster_id='a', decisions=[default(['0', '1'])]),
                                                        dict(cluster_id='b', decisions=[default(['0', '1', '2'])])]
    out, rm, ra, _ = apply_decisions(obs, types, empty, ['Epithelial'], ['Immune'], 'Epithelial')
    assert rm.empty and ra.empty and out.msp_ann_fine.tolist() == ['Fine 0', 'Fine 1', 'Fine 0', 'Fine 1', 'Fine 2']
    # b listed with part of its types: the rest of b, and all of a, are kept
    low = dict(type_clusters=['2'], action='keep', confidence='low', evidence='few genes', rationale='unsure')
    move = dict(type_clusters=['1'], action='reassign', reassign_to='Immune', fine_label='T cell', confidence='high',
                evidence='CD3E, no keratins', rationale='misplaced T cells')
    partial = {'cluster_key': QUALITY_KEY, 'clusters': [dict(cluster_id='b', decisions=[low, move])]}
    filled = validate_quality(partial, obs, ['Immune'])
    assert filled == [dict(cluster_id='a', decisions=[default(['0', '1'])]), dict(cluster_id='b', decisions=[low, move, default(['0'])])]
    assert validate_quality({**partial, 'clusters': filled}, obs, ['Immune']) == filled  # a filled proposal validates to itself
    out, rm, ra, _ = apply_decisions(obs, types, partial, ['Epithelial'], ['Immune'], 'Epithelial')
    assert rm.empty and list(ra.cell) == ['c3'] and out.loc['c1', 'msp_ann_coarse'] == 'Epithelial'
    for decisions, match in (([low, dict(low, type_clusters=['2'])], 'disjoint'), ([dict(low, type_clusters=['5'])], 'present')):
        with pytest.raises(ValueError, match=match):
            validate_quality({'cluster_key': QUALITY_KEY, 'clusters': [dict(cluster_id='b', decisions=decisions)]}, obs, ['Immune'])


def test_lineage_compute_persists_two_fresh_partitions_and_deferred_deg(tmp_path):
    import json
    import anndata as an
    import numpy as np
    from zmip.scheduled import compute_lineage
    rng=np.random.default_rng(7)
    counts=rng.poisson(1.,(150,60)).astype('float32')
    for group in range(3):
        counts[group * 50 : (group + 1) * 50, group * 10 : (group + 1) * 10] += 8
    obs=pd.DataFrame({'sample_id':['a','b']*75,'pct_counts_mt':[2.]*150,
        'n_genes_by_counts':(counts>0).sum(axis=1).astype(float),'total_counts':counts.sum(axis=1),
        'doublet_score':[.05]*150,'msp_ann_coarse_prev':['Epithelial']*150,
        TYPE_KEY:['inherited']*150,QUALITY_KEY:['inherited']*150},index=[f'c{i}' for i in range(150)])
    data = an.AnnData(counts, obs=obs)
    data.layers['counts'] = counts.copy()
    compute_lineage(data,'Epithelial',['Epithelial'],{},tmp_path,batch_col='sample_id',species='human',
                    n_top_genes=30,n_pcs=10,n_neighbors=10)
    saved=an.read_h5ad(tmp_path/'integrated.h5ad')
    assert saved.obs_names.equals(obs.index)
    assert 'counts' not in saved.layers and 'counts' in data.layers  # the file goes without them (2026-12-05)
    assert all('inherited' not in set(saved.obs[k]) for k in (TYPE_KEY,QUALITY_KEY))
    plan=json.loads((tmp_path/'deg_plan.json').read_text())
    assert set(plan['keys'])=={TYPE_KEY,QUALITY_KEY} and plan['plan']
    assert (tmp_path/'deg_input/metadata.h5ad').exists()
    assert pd.read_csv(tmp_path/'type_quality_intersections.csv',index_col=0).to_numpy().sum()==150
