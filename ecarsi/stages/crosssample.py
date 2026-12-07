"""Versioned cross-sample worker operations; scientific kernels live in MSP."""

import argparse
import json
import os
from pathlib import Path
import shutil

from ..files import immutable, reference, references, verified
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
from .common import BASE, artifact, assemble, check_bundle, deg_batch, sealed
from .common import save_gene_summary
from . import tools
from .tools import LITERATURE_TOOL, literature_root
from .common import (
    CHECK_MIN_CELLS,
    KEPT_BY,
    LOW_QUALITY_TESTS,
    REMOVAL_CHECK_POLICY,
    STRESS_HOST_POLICY,
    cell_rule_evidence,
    clearly,
    comparison_cells,
    dying_evidence,
    fragment_reasons,
    fragment_table,
    guard_removal,
    guard_retained_drops,
    guard_small_type_removals,
    guard_stress,
    guard_unchecked_drops,
    removal_evidence,
    small_type_removals,
    mark_retained,
    soft_fragments,
    stress_flags,
    stress_policy,
    type_kept,
)
from ..files import digest, read, save
from ..sample_mapping import SAMPLE_KEY

INVENTORY_PAGE_BYTES = 64 * 1024  # sample_inventory pages by bytes, like evidence pages: a cohort of 62
# patients paged one full proposal per call filled the model's context
# by page 8 in every generation (2026-09-24, six 3CA datasets)


def inventory_entry(sample):
    """One sample's inventory line: its numbers and a screen of its annotation proposal. The per-cluster
    labels and doubts stay in <sample>/annotation_proposal.json for read_evidence: the summary screens,
    the full text decides."""
    from collections import Counter

    proposal = sample.get('annotation') or {}
    clusters = proposal.get('clusters') or []
    confidence = Counter(str(c.get('confidence', '')) for c in clusters)
    coarse = Counter(str(c.get('label_coarse', '')) for c in clusters)
    uncertain = sum(n for level, n in confidence.items() if level in {'low', 'medium'})
    return dict(
        sample=sample['sample'],
        n_cells=sample['n_cells'],
        qc=compact_qc(sample.get('qc')),
        n_clusters=len(clusters),
        confidence=dict(confidence),
        uncertain_fraction=round(uncertain / len(clusters), 2) if clusters else None,
        top_coarse=[f'{label} x{n}' for label, n in coarse.most_common(5)],
        verdict=str(proposal.get('overall') or '')[:240],
        proposal=sample['sample'] + '/annotation_proposal.json' if proposal else None,
    )


def compact_qc(qc):
    """The QC summary as short numbers: osp writes every value as a full-precision string (900 bytes a
    sample); three significant digits carry the same judgement in a quarter of the space."""
    out = {}
    for key, value in (qc or {}).items():
        try:
            number = float(value)
            out[key] = int(number) if number.is_integer() and abs(number) >= 100 else float(f'{number:.3g}')
        except (TypeError, ValueError):
            out[key] = value
    return out


def inventory_page(bundle, offset):
    """Inventory entries from `offset` that fit INVENTORY_PAGE_BYTES (at least one), and the offset of
    the next page or None; an offset past the last sample is an error, as before."""
    samples = bundle['samples']
    if not 0 <= offset < len(samples):
        raise ValueError('offset past the last sample')
    page, size = [], 0
    for sample in samples[offset:]:
        entry = inventory_entry(sample)
        # One figure path per entry: thirty paths a sample were most of a 4 KB entry (2026-09-25); the
        # rest are in list_evidence.
        entry['umap'] = next((n for n in bundle['files'] if n.startswith(sample['sample'] + '/figures/') and 'umap_clusters' in n and n.endswith('.png')), None)
        size += len(json.dumps(entry))
        if page and size > INVENTORY_PAGE_BYTES:
            break
        page.append(entry)
    more = offset + len(page)
    return page, more if more < len(samples) else None


def proposal_artifact(bundle, key):
    """<sample>/annotation_proposal.json of an evidence bundle prepared before proposals were listed in
    its files (2026-09-24): resolved through the sample's own per-sample bundle."""
    sample_name, _, name = key.rpartition('/')
    if name != 'annotation_proposal.json':
        return artifact(bundle, key)
    sample = next((s for s in bundle['samples'] if s['sample'] == sample_name), None)
    if sample is None:
        raise KeyError(key)
    return artifact(check_bundle(sample['bundle']), name)


def inspect_input(spec, destination):
    """Verify OSP publication and prepare bounded inclusion evidence, not matrices."""
    publication = verified(spec['input'])
    if 'previous_round' in spec:
        if publication.get('state') != 'complete' or 'annotated_zmip.h5ad' not in publication.get('files', {}):
            raise ValueError('Later rounds require completed Zoom-in survivors')
        immutable(
            destination / 'inspected.json', dict(previous_round=spec['previous_round'], input=spec['input'], n_input=publication['n_survived'], spec=spec)
        )
        return
    if publication['state'] != 'complete' or publication['failed_samples']:
        raise ValueError('Cross-sample requires a complete per-sample publication')
    samples, empty, files = [], [], {}
    for ref in publication['samples']:
        bundle = check_bundle(ref)
        if bundle['empty']:
            empty.append(ref)
            continue
        proposal = read(artifact(bundle, 'annotation_proposal.json')) if 'annotation_proposal.json' in bundle['files'] else None
        label = bundle['sample']
        samples.append(dict(sample=label, bundle=ref, n_cells=bundle['validation']['n_survived'], qc=bundle['validation']['qc_summary'], annotation=proposal))
        for name, item in bundle['files'].items():
            if name.endswith('.png') or name == 'annotation_proposal.json':
                files[label + '/' + name] = item
    if not samples:
        raise ValueError('No surviving samples to integrate')
    if len({s['sample'] for s in samples}) != len(samples):
        raise ValueError('Repeated sample in per-sample publication')
    if sum(s['n_cells'] for s in samples) != publication['n_survived']:
        raise ValueError('Per-sample publication cell total changed')
    # All later operations retain this accepted source chain instead of copying historical ledgers.
    from ..sample_mapping import CHUNK

    # Chunks of one sample are random slices: no inclusion agent judges them (decision 0016).
    # The key is written only when true, so an unchunked unit's record is the same as before.
    chunked = {'chunked': True} if any(CHUNK.search(s['sample']) for s in samples) else {}
    immutable(
        destination / 'inspected.json',
        dict(samples=samples, empty=empty, files=files, input=spec['input'], n_input=publication['n_survived'], spec=spec, **chunked),
    )


def compute(inspected_ref, inclusion_ref, destination):
    import pandas as pd
    from msp.api import load_and_merge
    from .inclusion import validate_inclusion

    inspected, inclusion = verified(inspected_ref), verified(inclusion_ref)
    if inclusion.get('accepted') is not True or inclusion['evidence'] != inspected_ref:
        raise ValueError('Inclusion is not accepted for this input')
    decision = inclusion['proposal']
    validate_inclusion(decision, [s['sample'] for s in inspected['samples']])
    selected = {s['sample'] for s in decision['samples'] if s['include']}
    if not selected:
        raise ValueError('Inclusion rejected all samples; no integration is authorized')
    from msp.api import DOUBLET_THRESHOLD, library_threshold
    from osp.api import SCRUBLET_MIN_SIM_ABOVE

    inputs, sources, exclusions, osp_reasons, thresholds = [], [], [], {}, {}
    reasons = {s['sample']: s['reason'] for s in decision['samples']}
    bundles = [verified(sample['bundle']) for sample in inspected['samples']]
    # Warm-up, result unused: hash every artifact the loop below reads side by side, so that each artifact()
    # check there finds its digest in file_digest's cache instead of hashing one file after another. The cache
    # keeps only files older than 3 s; these were written by the per-sample tasks long before.
    references([b['files'][n]['path'] for b in bundles for n in ('clustered.h5ad', 'annotation_proposal.json', 'input_cells.csv.gz')
                if n in b['files']])
    for sample, bundle in zip(inspected['samples'], bundles):
        import h5py
        from anndata.io import read_elem

        clustered = artifact(bundle, 'clustered.h5ad')
        with h5py.File(clustered, 'r') as stream:  # obs and two uns entries, not the matrices a backed read loads
            obs = read_elem(stream['obs'])
            doublets, scrublet = ({} if f'uns/{k}' not in stream else read_elem(stream[f'uns/{k}']) for k in ('doublets', 'scrublet'))
        ids = obs.index.copy()
        # the library's doublet threshold for MSP's doublet checks (#70): OSP outputs made with cxds (0.4.23-0.4.29,
        # removed in decision 0036) record their own;
        # Scrublet's, also in OSP outputs from before 0.4.23, is judged by library_threshold
        thresholds.update(dict.fromkeys(ids, float(doublets['threshold']) if doublets.get('method') == 'cxds' else
                                        library_threshold(scrublet.get('threshold'), scrublet.get('doublet_scores_sim'), SCRUBLET_MIN_SIM_ABOVE)))
        from osp.api import ANNOTATION_OPS

        proposal = read(artifact(bundle, 'annotation_proposal.json')) if 'annotation_proposal.json' in bundle['files'] else {}
        for action in proposal.get('qc_actions', []):
            if action['action'] != 'drop':
                continue
            affected = obs[proposal['cluster_key']].astype(str).eq(str(action['cluster']))
            if action['scope'] == 'cells':
                affected &= ANNOTATION_OPS[action['op']](obs[action['metric']], float(action['value']))
            for cid in obs.index[affected]:
                osp_reasons.setdefault(cid, []).append({'action': action, 'evidence': bundle['files']['annotation_proposal.json']})
        table = (
            pd.read_csv(artifact(bundle, 'input_cells.csv.gz'), dtype=str, keep_default_na=False)
            .set_index('cell_id')
            .loc[ids]
            .rename_axis('cell_id')
            .reset_index()
        )
        table['sample_id'] = sample['sample']
        sources.append(table)
        if sample['sample'] in selected:
            inputs.append(str(clustered))
        else:
            table = table.copy()
            table['reason'] = reasons[sample['sample']]
            table['reason_code'] = 'sample_excluded'
            exclusions.append(table)
    origin = pd.concat(sources, ignore_index=True)
    if origin.cell_id.duplicated().any() or len(origin) != inspected['n_input']:
        raise ValueError('Cross-sample source cells must be unique and conserved')
    origin.to_csv(destination / 'input_cells.csv.gz', index=False)
    pd.DataFrame([{'cell': c, 'reasons': json.dumps(r)} for c, r in osp_reasons.items()], columns=['cell', 'reasons']).to_csv(
        destination / 'osp_removal_proposals.csv.gz', index=False
    )
    excluded = pd.concat(exclusions, ignore_index=True) if exclusions else pd.DataFrame(columns=[*origin.columns, 'reason', 'reason_code'])
    excluded.to_csv(destination / 'sample_exclusions.csv.gz', index=False)
    pd.DataFrame(decision['samples']).to_csv(destination / 'sample_decisions.csv', index=False)
    data = load_and_merge(inputs, inspected['spec']['config']['batch_col'])
    data.obs[DOUBLET_THRESHOLD] = data.obs_names.map(thresholds).astype(float)
    if len(data) + len(excluded) != len(origin):
        raise ValueError('Sample selection lost cells')
    if '_qc_action' in data.obs:
        # OSP removes cells only by its QC rules (decision 0026): its agent's drop advice, in outputs from before
        # 0.4.21, is a flag here, and cross-sample's own checks judge those cells like any other
        action = data.obs['_qc_action'].astype(str).replace('drop', 'flag')
        data.obs['_qc_action'] = pd.Categorical(action, categories=['keep', 'flag', 'drop'])
    integrate(data, inspected_ref, inclusion_ref, destination, inputs)


def compute_round(inspected_ref, destination):
    """Reintegrate only accepted survivors; sample inclusion was decided in round one."""
    import anndata as an
    import pandas as pd
    from ..round_policy import PREV_COLS
    from ..sample_mapping import SAMPLE_KEY

    inspected = verified(inspected_ref)
    previous = verified(inspected['input'])
    path = artifact(previous, 'annotated_zmip.h5ad')
    data = an.read_h5ad(path)
    if len(data) != inspected['n_input'] or not data.obs_names.is_unique:
        raise ValueError('Previous round survivor identity changed')
    batch = inspected['spec']['config']['batch_col']
    required = {'source_unit', 'eca_source_cell_id', batch}
    if not required <= set(data.obs) or data.obs[list(required)].isna().any().any():
        raise ValueError('Survivors lost their original source or sample identities')
    if '_qc_action' in data.obs and data.obs['_qc_action'].astype(str).eq('drop').any():
        raise ValueError('A prior OSP exclusion reappeared among accepted survivors')
    prefix = f"r{inspected['previous_round']:02d}_"
    rename = {c: prefix + c.lstrip('_') for c in PREV_COLS if c in data.obs}
    if set(rename.values()) & set(data.obs):
        raise ValueError('Previous round labels were already archived')
    data.obs = data.obs.rename(columns=rename)
    origin = pd.DataFrame(
        dict(
            cell_id=data.obs_names.astype(str),
            source_id=data.obs.source_unit.astype(str).to_numpy(),
            source_cell_id=data.obs.eca_source_cell_id.astype(str).to_numpy(),
            # the experiment, not the batch: they differ once a sample map names a batch_key (or false)
            sample_id=data.obs[SAMPLE_KEY if SAMPLE_KEY in data.obs else batch].astype(str).to_numpy(),
        )
    )
    origin.to_csv(destination / 'input_cells.csv.gz', index=False)
    pd.DataFrame(columns=[*origin.columns, 'reason', 'reason_code']).to_csv(destination / 'sample_exclusions.csv.gz', index=False)
    pd.DataFrame(columns=['cell', 'reasons']).to_csv(destination / 'osp_removal_proposals.csv.gz', index=False)
    integrate(data, inspected_ref, None, destination, [str(path)])


def integrate(data, inspected_ref, inclusion_ref, destination, inputs):
    from msp.api import integrate_adata

    inspected = verified(inspected_ref)
    spec = inspected['spec']
    cfg = spec['config']
    backend = os.environ.get('RSI_COMPUTE_BACKEND', 'cpu')
    if cfg['compute_backend'] not in {'auto', backend}:
        raise ValueError('Backend does not match the Pool grant')
    os.environ['MSP_COMPUTE_ENDPOINT'] = 'local'
    os.environ['MSP_COMPUTE_GPU'] = '1' if backend == 'rapids' else '0'
    integrate_adata(
        data,
        cfg['batch_col'],
        str(destination),
        species=cfg['species'],
        resolutions=(0.3, 1.0, 2.0),
        n_top_genes=cfg['n_top_genes'],
        n_pcs=cfg['n_pcs'],
        n_neighbors=cfg['n_neighbors'],
        defer_deg=True,
        library_col=SAMPLE_KEY,  # the doublet checks compare RNA within a cluster and OSP library (#70)
        inputs=inputs,
        meta_extra={'compute_backend': backend, 'workflow': 'cross-sample-v2'},
    )
    save_gene_summary(data, [BASE], destination)
    plan = read(destination / 'deg_plan.json')
    tasks = []
    for index, item in enumerate(plan['plan']):
        tasks.append({'plan_index': index, 'cluster': None})
        tasks.extend({'plan_index': index, 'cluster': c} for c in item['valid'] if item['top3'].get(c))
    sealed(
        destination,
        destination / 'prepared.json',
        inspected=inspected_ref,
        inclusion=inclusion_ref,
        version=0,
        tasks=tasks,
        n_input=inspected['n_input'],
        n_selected=len(data),
        backend=backend,
        type_scope=sorted(data.obs[BASE].astype(str).unique()),
    )


def _data(bundle):
    import anndata as an

    return an.read_h5ad(artifact(bundle, 'integrated.h5ad'))


def _proposal_schema(phase):
    if phase == 'inclusion':
        from .inclusion import INCLUSION_SCHEMA

        return json.dumps(INCLUSION_SCHEMA)
    if phase == 'type':
        from msp.api import CLUSTER_SCHEMA_DOC

        return (
            'Return {"clusters": [entries], "boundary_reviews": [{"coarse_labels": ["A","B"], "evidence": "...", "uncertain": false}]}. Each cluster entry: '
            + CLUSTER_SCHEMA_DOC
        )
    from msp.api import INSPECTION_SCHEMA_DOC

    return INSPECTION_SCHEMA_DOC


def inline_context(bundle):
    """What list_evidence answers at turn 0 (52 paths), so the first turn reads evidence."""
    paths = evidence_paths(bundle)
    return 'Evidence files (read_evidence paths): ' + json.dumps(paths) + '\nFigures: ' + json.dumps([p for p in paths if p.endswith('.png')])


def agent_spec(spec, evidence_ref, phase, parent, types_ref=None):
    from msp.api import DEG_TOOL_DOC, DEG_SQL_DOC

    bundle = verified(evidence_ref)
    props = {
        'read_evidence': (
            schema({'path': {'type': 'string'}, 'offset': {'type': 'integer', 'minimum': 0}}),
            'Read an assigned figure or up to 16000 characters of a table; use only listed paths.',
            True,
        ),
        'submit_decision': (schema({'proposal_json': {'type': 'string'}}), 'Submit a validated ' + phase + ' decision. ' + _proposal_schema(phase), False),
    }
    if phase == 'inclusion':
        prompt = PROMPTS.joinpath('sample_inclusion.md').read_text()
        prompt += '\nRead every sample inventory and cluster UMAP before deciding. Sample count: ' + str(len(bundle['samples']))
        props['sample_inventory'] = (
            schema({'offset': {'type': 'integer', 'minimum': 0}}),
            'Read the next page of sample inventories (cells, QC, cluster count, confidence counts, top coarse labels, verdict) with each sample\'s figure and proposal paths. Follow next_offset until null. The full proposal with per-cluster doubts is read_evidence on <sample>/annotation_proposal.json.',
            False,
        )
    else:
        prompt = (PROMPTS / 'crosssample-deg.md').read_text()
        prompt += '\n' + (PROMPTS / ('crosssample-' + phase + '.md')).read_text()
        props.update(
            {
                'deg_lookup': (deg_lookup_schema(), DEG_TOOL_DOC + LOOKUP_NOTE % 'the base key', False),
                'deg_sql': (schema({'query': {'type': 'string'}}), DEG_SQL_DOC, False),
                'check_genes': (
                    schema({'genes': {'type': 'array', 'items': {'type': 'string'}, 'minItems': 1, 'maxItems': 80}, 'cluster': {'type': 'string'}}),
                    'Expression evidence on the assigned clustering; does not run DEG.',
                    False,
                ),
                'check_deg': (
                    schema({'cluster': {'type': 'string'}, 'reference': {'type': 'string'}, 'reason': {'type': 'string'}}),
                    'Request uncovered comparison only. Explain what the immutable database lacks. Results are saved on the worker.',
                    False,
                ),
                'check_qc_scores': (schema({}), 'Per-cluster QC, composition and accepted type labels.', False),
                'type_context': (NO_ARGUMENTS, 'Every accepted or preserved type entry in one call.', False),
            }
        )
        props['search_literature'] = LITERATURE_TOOL
        prompt += '\nContext: ' + json.dumps(spec['config']) + '\nEvidence version: ' + evidence_ref['sha256']
        prompt += '\nStress policy: ' + stress_policy(spec)
        prompt += '\nAssigned type clusters: ' + json.dumps(bundle['type_scope']) + '\nBase key: ' + BASE
        if types_ref:
            prompt += '\nRead the accepted type labels with type_context before assessing quality.'
        prompt += '\n\n' + inline_context(bundle)
    props['list_evidence'] = (
        schema({'offset': {'type': 'integer', 'minimum': 0}}),
        'List evidence paths (the prompt already lists the first ones). Follow next_offset until null.',
        False,
    )
    prompt += '\nUse worker tools for all evidence. Read figures and use the database before submission. Finish by calling submit_decision; no local execution is available.'
    prompt += '\n\n' + checklist('crosssample-inclusion' if phase == 'inclusion' else 'crosssample-annotation')
    state = immutable(
        Path(spec['output_root']) / f'{phase}-{evidence_ref["sha256"][:12]}-state.json',
        dict(evidence=evidence_ref, phase=phase, types=types_ref, read=[], lookups=[], qc=False,
             literature=literature_root(spec) if 'search_literature' in props else None),
    )
    tools = []
    for name, (parameters, description, multimodal) in props.items():
        tools.append(
            dict(
                name=name,
                description=description,
                read_only=name
                in {'read_evidence', 'list_evidence', 'sample_inventory', 'deg_lookup', 'deg_sql', 'check_genes', 'check_qc_scores', 'type_context',
                    'search_literature'},
                parameters=parameters,
                args=['-m', 'ecarsi.stages.crosssample', 'tool', name, '{state}', '{arguments}'],
                **spec['tool_budget'],
                inputs=[reference(Path(__file__).with_name(n)) for n in ('crosssample.py', 'common.py', 'contract.py')],
                outputs=['result.json'],
                result_file='result.json',
                multimodal=multimodal,
            )
        )
    return dict(
        session_id='cross-' + digest([spec['run_id'], phase, evidence_ref, types_ref])[:24],
        dataset_id=spec['dataset_id'],
        prompt=prompt,
        tools=tools,
        max_turns=80,
        pool_root=spec['pool_root'],
        bridge_root=spec['bridge_root'],
        output_root=str(Path(spec['output_root']) / (phase + '-' + evidence_ref['sha256'][:12])),
        completion_tool='submit_decision',
        tool_state=state,
        planner='ecarsi.stages.evidence',
        trace=dict(workflow_id='cross-sample/' + spec['run_id'], dataset_id=spec['dataset_id'], unit_id='cross-sample.' + phase, depends_on=[parent]),
    )


def boundary_hint(bundle, proposal):
    """The adjacent coarse-label pairs the type proposal must review, as check_coarse_boundaries derives them."""
    from msp.api import load_paga_neighbors

    entries = {str(e.get('cluster_id')): e for e in proposal.get('clusters', []) if isinstance(e, dict)}
    paga = load_paga_neighbors(artifact(bundle, 'deg.sqlite').parent, BASE)
    pairs = set()
    for cluster, neighbours in paga.items():
        entry = entries.get(str(cluster))
        if not entry or entry.get('action') != 'keep':
            continue
        for other in neighbours:
            neighbour = entries.get(str(other))
            if neighbour and neighbour.get('action') == 'keep':
                labels = tuple(sorted({str(entry.get('coarse_label', '')).strip(), str(neighbour.get('coarse_label', '')).strip()}))
                if len(labels) == 2:
                    pairs.add(labels)
    return 'boundary_reviews must contain exactly one review for each of these adjacent coarse-label pairs of your kept clusters, and no others: ' + json.dumps(
        sorted(pairs)
    )


def error_hint(name, content, state, args, bundle):
    """What a rejected submission was missing, so the next turn can be the corrected one."""
    if name != 'submit_decision':
        return ''
    if json_hint(content):
        return json_hint(content, args.get('proposal_json'))
    if state['phase'] == 'inclusion':
        return 'Samples to cover exactly once: ' + json.dumps([s['sample'] for s in bundle['samples']]) + '.'
    if content.startswith(('Query DEG', 'Read a figure')):
        return ''  # already names the missing call
    if content.startswith('Read accepted type context'):
        clusters = sorted(_data(bundle).obs[BASE].astype(str).unique())
        unread = sorted(set(clusters) - set(state.get('type_read', [])))
        return (
            'type_context has not been read for clusters '
            + json.dumps(unread)
            + '; call type_context once (it takes no arguments and returns every cluster), then resubmit.'
        )
    if 'coarse boundary' in content:
        try:
            return boundary_hint(bundle, state.get('drafts', {}).get(name) or parse_proposal(args))
        except ValueError:
            return ''
    if state['phase'] == 'type':
        return 'Assigned type clusters to cover exactly once: ' + json.dumps(bundle.get('type_scope', [])) + '.'
    clusters = sorted(_data(bundle).obs[BASE].astype(str).unique())
    return ('Clusters of ' + BASE + ': ' + json.dumps(clusters) + '. List only the clusters you flag or drop, those you '
            'judge other than real even when you keep them, those a cell rule drops cells from, and keeps of low '
            'confidence you want reviewed; every cluster you leave out is kept. A cluster of fewer than 10 cells that '
            'the type phase removes stays, flagged, unless you list it as drop.')


def tool(name, state_path, args_path, destination):
    # Kernel names are imported in the branch that uses them: a file lookup pays no scanpy import (~6 s)
    state = read(state_path)
    args = read(args_path)
    bundle = verified(state['evidence'])
    if name == 'deg_lookup':
        args = lookup_arguments(args)
    tools.run(
        name,
        state,
        destination,
        lambda: answer(name, state, args, bundle, destination),
        {'submit_decision'},
        lambda content: error_hint(name, content, state, args, bundle),
    )


def answer(name, state, args, bundle, destination):
    """The response of one cross-sample tool call, or the ValueError that rejects it."""
    if name == 'read_evidence':
        path = artifact(bundle, args['path']) if args['path'] in bundle['files'] else proposal_artifact(bundle, args['path'])
        return tools.read_evidence(state, args, path)
    if name == 'list_evidence':
        return tools.list_evidence(bundle, args)
    if name == 'sample_inventory':
        page, nxt = inventory_page(bundle, args['offset'])
        state['inventories'] = sorted(set(state.get('inventories', [])) | {e['sample'] for e in page})
        return dict(content=page, next_offset=nxt)
    if name == 'type_context':
        entries = verified(state['types'])['proposal']['clusters'] if state['types'] else []
        state['type_read'] = sorted(set(state.get('type_read', [])) | {str(e['cluster_id']) for e in entries})
        return dict(content=entries, next_offset=None)
    if name in {'deg_lookup', 'deg_sql'}:
        return tools.deg_query(bundle, name, args, state, BASE)
    if name == 'check_genes':
        return tools.check_genes(bundle, args, BASE, _data)
    if name == 'check_qc_scores':
        return tools.check_qc_scores(bundle, state, BASE)
    if name == 'search_literature':
        return tools.search_literature(state, args)
    if name == 'check_deg':
        if not state['lookups'] or not args['reason'].strip():
            raise ValueError('Query existing evidence and explain the gap first')
        key = digest([args['cluster'], args['reference']])
        cached = state.setdefault('additional_deg', {}).get(key)
        if cached:
            return dict(verified(cached))
        from msp.api import DegCache, load_removal_mask

        data = _data(bundle)
        folder = artifact(bundle, 'deg.sqlite').parent
        cache = DegCache(data, folder, load_removal_mask(folder, data))
        response = dict(content=cache.table(BASE, args['cluster'], args['reference'], 30), source='computed' if cache.n_computed else 'precomputed')
        state['additional_deg'][key] = immutable(destination / 'additional_deg.json', response)
        return response
    if name == 'submit_decision':
        return submit(state, args, bundle)
    raise ValueError('Unknown worker tool')


def submit(state, args, bundle):
    """Validate a submit_decision proposal for the session's phase; returns the accepted response."""
    phase = state['phase']
    proposal = amended(args, state, 'submit_decision')
    response = {}
    converted = []
    held, unchecked = {}, {}
    if phase == 'inclusion':
        from .inclusion import validate_inclusion

        validate_inclusion(proposal, [s['sample'] for s in bundle['samples']])
        if set(state.get('inventories', [])) != {s['sample'] for s in bundle['samples']}:
            raise ValueError('Read every sample inventory before inclusion')
        # #33: the UMAPs of the samples it excludes; every inventory, but not 196 figures, fits one session
        missing = [
            s['sample']
            for s in proposal['samples']
            if not s['include'] and not any(p.startswith(s['sample'] + '/figures/') and 'umap_clusters' in p for p in state['read'])
        ]
        if missing:
            raise ValueError('Read the cluster UMAP of each sample you exclude before inclusion: ' + str(missing))
        proposals = {s['sample'] for s in bundle['samples'] if s.get('annotation')}
        unread = [
            s['sample']
            for s in proposal['samples']
            if not s['include'] and s['sample'] in proposals and s['sample'] + '/annotation_proposal.json' not in state['read']
        ]
        if unread:
            raise ValueError(
                'Read the full annotation proposal (read_evidence on <sample>/annotation_proposal.json) of each sample you exclude before inclusion: '
                + str(unread)
            )
        unchecked = _exclusion_check(proposal, bundle)
    else:
        data = _data(bundle)
        clusters = sorted(data.obs[BASE].astype(str).unique())
        if not state['lookups']:
            raise ValueError('Query DEG with deg_lookup or deg_sql before submission')
        if not any(p.endswith('.png') for p in state['read']):
            figures = [n for n in bundle['files'] if n.endswith('.png')]
            raise ValueError(
                'Read a figure with read_evidence before submission; none of your '
                + str(len(state['read']))
                + ' reads was a .png. Figures: '
                + ', '.join(figures[:4])
            )
        if phase == 'type':
            from msp.api import validate_cluster, validate_annotation, guard_batch_annotation, check_coarse_boundaries
            from msp.api import load_paga_neighbors

            if not isinstance(proposal.get('clusters'), list):
                raise ValueError('clusters must be a list')
            problems = [p for e in proposal['clusters'] for p in validate_cluster(e, clusters)]
            if problems:
                raise ValueError('; '.join(problems))
            proposed = {str(e['cluster_id']): guard_batch_annotation(e) for e in proposal['clusters']}
            if set(proposed) != set(bundle['type_scope']) or len(proposed) != len(proposal['clusters']):
                raise ValueError('Cover each assigned type cluster exactly once')
            entries = proposed
            problems = validate_annotation(entries, clusters)
            problems += check_coarse_boundaries(entries, load_paga_neighbors(artifact(bundle, 'deg.sqlite').parent, BASE), proposal.get('boundary_reviews', []))
            if not problems:
                # After the boundary check: boundary reviews judge what the agent submitted.
                converted = _stress_guard(bundle, data, entries, proposed)
                relabel = validate_annotation(entries, clusters) if converted else []
                if relabel:
                    raise ValueError(
                        'Clusters ' + ', '.join(converted) + ' stay under the stress policy (decision 0017; see their host_adjustment) '
                        'and, kept, their labels conflict: ' + '; '.join(relabel) + '. Give each its identity labels: a fine label of '
                        'its own, or merge_target to the population it belongs to; then resubmit.'
                    )
            proposal['clusters'] = [entries[c] for c in sorted(entries)]
        else:
            from msp.api import validate_inspection, guard_batch_actions, fill_inspection_defaults

            if not state['qc']:
                raise ValueError('Read QC evidence before quality submission')
            accepted = verified(state['types'])
            if accepted['evidence'] != state['evidence'] or accepted.get('accepted') is not True:
                raise ValueError('Type evidence is incompatible')
            if set(state.get('type_read', [])) != set(clusters):
                raise ValueError('Read accepted type context for every cluster before assessing quality')
            problems = validate_inspection(proposal, clusters, data.obs)
            if not problems:
                # decision 0034: the clusters the agent did not list are kept, filled in before every guard below
                fill_inspection_defaults(proposal, clusters)
                typed = accepted['proposal']['clusters']
                sizes = data.obs[BASE].astype(str).value_counts().to_dict()
                guard_batch_actions(proposal)
                held = guard_retained_drops(proposal, type_kept(typed), sizes)
                unchecked = guard_small_type_removals(proposal, typed, sizes)
                check, cell_check = _drop_check(bundle, data, proposal, typed)
                unchecked.update({c: a for c, a in guard_unchecked_drops(proposal, check, cell_check).items() if c not in unchecked})
        if problems:
            raise ValueError('; '.join(problems))
    response.update(accepted=True, proposal=proposal, evidence=state['evidence'], types=state['types'])
    if converted:
        response['host_adjustments'] = [{'cluster': c, **proposed[c]['host_adjustment']} for c in converted]
    if phase == 'inclusion' and unchecked:
        response['host_adjustments'] = [{'sample': c, 'include': True, **adjustment} for c, adjustment in unchecked.items()]
    elif held or unchecked:
        response['host_adjustments'] = [
            {'cluster': c, 'action': 'flag', 'policy': policy, 'reason': KEPT_BY[policy] + ': dropped cells are flagged'}
            for c, policy in held.items()
        ] + [{'cluster': c, 'action': 'flag', **adjustment} for c, adjustment in unchecked.items()]
    return response


def _detection(path):
    """{gene: share of a sample's cells in which it is detected}, from its counts."""
    import numpy as np
    import pandas as pd
    from .h5ad import open_counts

    sample = open_counts(path)
    try:
        hit = sample.rows(np.arange(sample.n_obs)) > 0
        return pd.Series(np.asarray(hit.sum(axis=0)).ravel() / sample.n_obs, index=sample.var_names)
    finally:
        sample.file.close()


def _exclusion_check(proposal, bundle):
    """Decision 0025 on the inclusion agent's sample exclusions (owner, 2026-11-06), in place. An exclusion as
    low-quality of CHECK_MIN_CELLS cells or more stands only when the sample's cells have clearly fewer genes or
    counts, or a clearly higher mitochondrial fraction, than the cells of the samples it includes (`clearly`), and
    the sample has no gene of its own against them (detected in OWN_GENE_IN of its cells and at most OWN_GENE_OUT
    of every included sample's); otherwise the sample is included and needs_review lists it (removal_retained).
    An exclusion as not of this dataset stands: no code can check it. Returns {sample: host_adjustment}."""
    import numpy as np
    import pandas as pd
    from msp.api import OWN_GENE_IN, OWN_GENE_OUT
    from .h5ad import read_obs

    sizes = {s['sample']: s['n_cells'] for s in bundle['samples']}
    asked = [s for s in proposal['samples'] if not s['include'] and s['exclude_reason'] == 'low-quality' and sizes[s['sample']] >= CHECK_MIN_CELLS]
    if not asked:
        return {}
    peers = [s['sample'] for s in proposal['samples'] if s['include']]
    paths = {s['sample']: artifact(check_bundle(s['bundle']), 'clustered.h5ad') for s in bundle['samples']}
    columns = [column for column, _ in LOW_QUALITY_TESTS]

    def qc(name):
        obs = read_obs(paths[name])
        return obs[[c for c in columns if c in obs]]

    peer_obs = pd.concat([qc(n) for n in peers]) if peers else pd.DataFrame(columns=columns)
    detected, adjusted = {}, {}
    for entry in asked:
        name = entry['sample']
        mine = qc(name)
        obs = pd.concat([mine, peer_obs])
        target = np.arange(len(obs)) < len(mine)
        hits = [clearly(obs, target, ~target, column, sign) for column, sign in LOW_QUALITY_TESTS]
        notes, supported = [note for _, note in hits], any(ok for ok, _ in hits)
        if supported:
            others = [n for n in peers if sizes[n] >= CHECK_MIN_CELLS]
            for n in [name, *others]:
                if n not in detected:
                    detected[n] = _detection(paths[n])
            frac = pd.concat([detected[n].rename(n) for n in [name, *others]], axis=1).fillna(0.0)
            outside = frac[others].max(axis=1) if others else 0.0
            n_own = int(((frac[name] >= OWN_GENE_IN) & (outside <= OWN_GENE_OUT)).sum())
            notes.append(f'{n_own} genes of its own')
            supported = n_own == 0
        note = '; '.join(notes) + ' against the included samples'
        if supported:
            entry['host_evidence'] = note
            continue
        entry.update(requested_include=False, include=True, review_required=True, host_adjustment=dict(
            policy=REMOVAL_CHECK_POLICY, state='low-quality', n_cells=int(sizes[name]), evidence=note,
            reason='The low-quality exclusion is not supported by the code check; the sample is included.'))
        adjusted[name] = entry['host_adjustment']
    return adjusted


def _drop_check(bundle, data, proposal, typed):
    """(check(cluster, reason), cell_check(rule)) for guard_unchecked_drops (decision 0025): a dropped cluster's
    cells, the rule list P's included, against the cells nothing removes (P, the type phase, this proposal's
    drops); its own genes against the other clusters. A cell rule: cell_rule_evidence over its whole cluster."""
    from msp.api import load_removal_mask

    base = data.obs[BASE].astype(str)
    pre = load_removal_mask(artifact(bundle, 'preannotation_removal.csv').parent, data)
    gone = base.isin([str(e['cluster_id']) for e in typed if e['action'] == 'remove'] + [str(e['cluster']) for e in proposal['clusters'] if e['action'] == 'drop'])
    rest = ~pre & ~gone.to_numpy()
    counts = data.layers['counts'] if 'counts' in data.layers else data.X

    def check(cluster, reason):
        target = base.eq(cluster).to_numpy()
        return (int(target.sum()), *removal_evidence(reason, data.obs, target, rest, counts, base))

    return check, lambda rule: cell_rule_evidence(rule, data.obs, base.eq(str(rule['cluster'])).to_numpy(), counts)


def _stress_guard(bundle, data, entries, proposed):
    """Decisions 0017 and 0025 on the type removals of this submission, in place; the clusters that stay. The dying
    check compares a cluster with the clusters of its coarse label that no entry removes; any other removal's
    check compares the whole cluster, the rule list P's cells included, with the cells nothing removes."""
    from msp.api import load_removal_mask

    policy = stress_policy(verified(bundle['inspected'])['spec'])
    flags, mito = stress_flags(bundle), stress_flags(bundle, 'mito')
    base = data.obs[BASE].astype(str)
    removing = base.isin([c for c, e in entries.items() if e['action'] == 'remove']).to_numpy()
    pre = load_removal_mask(artifact(bundle, 'preannotation_removal.csv').parent, data)
    counts = data.layers['counts'] if 'counts' in data.layers else data.X
    converted = []
    for cid, e in proposed.items():
        target = (base == cid).to_numpy()
        same = base.isin([c for c, x in entries.items() if x['coarse_label'].strip() == e['coarse_label'].strip()]).to_numpy()
        if guard_stress(
            e,
            policy,
            int(target.sum()),
            (BASE, cid) in flags,
            lambda: dying_evidence(data.obs, target, comparison_cells(data.obs, same, removing)),
            (BASE, cid) in mito,
        ) or guard_removal(
            e, int(target.sum()), lambda: removal_evidence(e['remove_reason'], data.obs, target, ~removing & ~pre, counts, base)
        ):
            converted.append(cid)
    for cid in converted:  # a kept cluster cannot merge into a removed one
        e = entries[cid]
        if e['merge_target'] is not None and entries[str(e['merge_target'])]['action'] == 'remove':
            e['requested_merge_target'] = e['merge_target']
            e['merge_target'] = None
    return converted


def _contamination(data, typed_entries, outliers, removed, destination):
    """The decontX contamination check (#70, msp contamination_check), after the type agent: its coarse labels
    name each cluster's lineage. Candidates are the decontX candidates nothing else removes, judged within their
    r1.0 cluster against the cells nothing removes. (table or None, removal mask); the table is written to
    contamination_check.csv, the evidence of every removal it makes. A candidate it does not remove stays."""
    import numpy as np
    import pandas as pd
    from msp.api import contamination_check

    none = np.zeros(data.n_obs, dtype=bool)
    if 'decontX_candidate' not in outliers or 'msp_leiden_r1.0' not in data.obs:
        return None, none
    base = data.obs[BASE].astype(str)
    type_removed = base.isin([c for c, e in typed_entries.items() if e['action'] == 'remove']).to_numpy()
    left = ~(np.asarray(removed) | type_removed)
    flagged = outliers['decontX_candidate'].astype(str).str.lower().eq('true')
    candidate = data.obs_names.isin(flagged.index[flagged]) & left
    lineage = base.map({c: e['coarse_label'].strip() for c, e in typed_entries.items()}).astype(str).to_numpy()
    table = contamination_check(data, candidate, 'msp_leiden_r1.0', lineage, left=left)
    table.to_csv(destination / 'contamination_check.csv')
    hit = table.index[table['contamination'].astype(bool)] if len(table) else pd.Index([])
    return table, data.obs_names.isin(hit)


def _keep_small_removals(typed, quality, sizes):
    """The accepted type record with each removal of small_type_removals() kept: the quality phase did not drop it,
    and its submission carries the host_adjustment that labels the cells (guard_small_type_removals). A kept
    cluster cannot merge into a removed one."""
    import copy

    small = small_type_removals(typed['proposal']['clusters'], quality['clusters'], sizes)
    if not small:
        return typed
    typed = copy.deepcopy(typed)
    entries = {str(e['cluster_id']): e for e in typed['proposal']['clusters']}
    adjustments = {str(e['cluster']): e.get('host_adjustment') for e in quality['clusters']}
    for cid in small:
        e = entries[cid]
        e.update(requested_action='remove', requested_remove_reason=e['remove_reason'], action='keep', remove_reason=None,
                 review_required=True, host_adjustment=adjustments[cid])
    for cid in small:
        e = entries[cid]
        if e['merge_target'] is not None and entries[str(e['merge_target'])]['action'] == 'remove':
            e['requested_merge_target'], e['merge_target'] = e['merge_target'], None
    return typed


def finalize(evidence_ref, types_ref, quality_ref, destination):
    import pandas as pd
    from msp.api import apply_annotation, plot_annotated, validate_annotation
    from msp.api import apply_inspection, validate_inspection
    from msp.api import load_removal_mask
    from msp.api import generate_report

    bundle = verified(evidence_ref)
    typed = verified(types_ref)
    quality = verified(quality_ref)
    if any(r.get('accepted') is not True or r['evidence'] != evidence_ref for r in (typed, quality)) or quality['types'] != types_ref:
        raise ValueError('Decisions do not refer to this accepted evidence')
    data = _data(bundle)
    clusters = sorted(data.obs[BASE].astype(str).unique())
    problems = validate_annotation({str(e['cluster_id']): e for e in typed['proposal']['clusters']}, clusters)
    problems += validate_inspection(quality['proposal'], clusters, data.obs)
    if problems:
        raise ValueError('; '.join(problems))
    typed = _keep_small_removals(typed, quality['proposal'], data.obs[BASE].astype(str).value_counts().to_dict())
    apply_inspection(data, BASE, quality['proposal'])
    pre = load_removal_mask(artifact(bundle, 'preannotation_removal.csv').parent, data)
    # Preserve distinct numerical and inherited sources instead of a generic "filtered" reason.
    fragments = fragment_table(bundle)
    bad_frag = set(fragments.loc[fragments.recommend_removal.astype(str).str.lower().eq('true'), 'subcluster']) if 'recommend_removal' in fragments else set()
    frag_tests = fragment_reasons(fragments)
    outliers = (
        pd.read_csv(artifact(bundle, 'cell_outliers.csv'), dtype={'cell': str}, keep_default_na=False).set_index('cell')
        if 'cell_outliers.csv' in bundle['files']
        else pd.DataFrame()
    )
    retained = {}
    if stress_policy(verified(bundle['inspected'])['spec']) == 'keep':
        # Fragments removed only by their dissociation or mitochondrial test stay, labelled (decision 0017).
        soft = soft_fragments(fragments)
        bad_frag -= set(soft)
        product = data.obs['standissect_product'].astype(str) if 'standissect_product' in data.obs else pd.Series('', index=data.obs_names)
        flagged = outliers.index[outliers.recommend_removal.astype(str).str.lower().eq('true')] if 'recommend_removal' in outliers else []
        stay = (product.isin(list(soft)) & ~data.obs_names.isin(flagged)).to_numpy()
        pre = pre & ~stay
        retained.update(product[stay].map(soft).to_dict())
    inspect_drop = data.obs['_msp_action'].astype(str).eq('drop').to_numpy()
    typed_entries = {str(e['cluster_id']): e for e in typed['proposal']['clusters']}
    contamination, contaminated = _contamination(data, typed_entries, outliers, pre | inspect_drop, destination)
    archive = apply_annotation(data, typed['proposal'], pre | inspect_drop | contaminated,
                               {'preannotation': pre, 'inspect_drop': inspect_drop, 'contamination': contaminated})
    origin = pd.read_csv(artifact(bundle, 'input_cells.csv.gz'), dtype=str, keep_default_na=False).set_index('cell_id')
    reasons = {c: [] for c in archive.cell}
    quality_entries = {str(e['cluster']): e for e in quality['proposal']['clusters']}
    for cid, e in typed_entries.items():
        if e.get('host_adjustment', {}).get('policy') in (STRESS_HOST_POLICY, REMOVAL_CHECK_POLICY):
            retained.update({c: e['host_adjustment']['state'] for c in data.obs_names[data.obs[BASE].astype(str).eq(cid)]})
    from msp.api import INSPECTION_OPS

    for e in [*quality['proposal']['clusters'], *quality['proposal'].get('cell_actions', [])]:  # drops decision 0025 flagged
        if e.get('host_adjustment', {}).get('policy') == REMOVAL_CHECK_POLICY:
            hit = data.obs[BASE].astype(str).eq(str(e['cluster'])).to_numpy()
            if 'metric' in e:
                hit &= INSPECTION_OPS[e['op']](data.obs[e['metric']].to_numpy(dtype=float), float(e['value']))
            retained.update({c: e['host_adjustment']['state'] for c in data.obs_names[hit] if c not in retained})
    for cid in reasons:
        row = data.obs.loc[cid]
        group = str(row[BASE])
        r = reasons[cid]
        if str(row.get('standissect_product')) in bad_frag:
            r.append(
                {'code': 'fragment_qc', 'detail': frag_tests.get(str(row.get('standissect_product')), {}), 'evidence': bundle['files']['minor_sibling_qc.csv']}
            )
        if cid in outliers.index and str(outliers.loc[cid].get('recommend_removal')).lower() == 'true':
            r.append({'code': 'cell_outlier', 'detail': outliers.loc[cid].astype(str).to_dict(), 'evidence': bundle['files']['cell_outliers.csv']})
        if contamination is not None and cid in contamination.index and contamination.at[cid, 'contamination']:
            r.append({'code': 'contamination', 'detail': contamination.loc[cid].astype(str).to_dict(),
                      'evidence': reference(destination / 'contamination_check.csv')})
        if str(row['_msp_action']) == 'drop':
            from msp.api import INSPECTION_OPS

            matching = [
                a
                for a in quality['proposal'].get('cell_actions', [])
                if str(a['cluster']) == group and a['action'] == 'drop' and INSPECTION_OPS[a['op']](row[a['metric']], float(a['value']))
            ]
            r.append({'code': 'quality_decision', 'detail': quality_entries[group], 'cell_actions': matching, 'evidence': quality_ref})
        if typed_entries[group]['action'] == 'remove':
            r.append(
                {
                    'code': typed_entries[group]['remove_reason'],
                    'detail': typed_entries[group]['rationale'],
                    'confidence': typed_entries[group]['confidence'],
                    'evidence': types_ref,
                }
            )
        if not r:
            raise ValueError('An excluded cell has no reason: ' + cid)
    excluded = pd.read_csv(artifact(bundle, 'sample_exclusions.csv.gz'), dtype=str, keep_default_na=False)
    for row in excluded.to_dict('records'):
        reasons[row['cell_id']] = [{'code': 'sample_excluded', 'detail': row['reason'], 'evidence': bundle['inclusion']}]
    kept = data[data.obs.msp_ann_action.astype(str).eq('keep')].copy()
    mark_retained(kept.obs, retained)
    if set(kept.obs_names) & set(reasons) or set(kept.obs_names) | set(reasons) != set(origin.index):
        raise ValueError('Cross-sample cell conservation failed')
    ledger = origin.loc[list(reasons)].reset_index().rename(columns={'cell_id': 'cell_uid'})
    ledger['reason'] = ledger.cell_uid.map(lambda c: json.dumps(reasons[c], ensure_ascii=False))
    ledger['stage'] = 'cross-sample'
    ledger['operation'] = 'cross-sample.finalize'
    ledger['input_version'] = evidence_ref['sha256']
    ledger['run_id'] = verified(bundle['inspected'])['spec']['run_id']
    ledger.to_csv(destination / 'cell_exclusions.csv.gz', index=False)
    for name in bundle['files']:
        if name.endswith(('.csv', '.png')) and name != 'cell_exclusions.csv.gz':
            path = destination / name
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(artifact(bundle, name), path)
    save(destination / 'annotation_proposal.json', typed['proposal'])
    save(destination / 'inspection_proposal.json', {**quality['proposal'], 'cluster_key': BASE})
    archive.to_csv(destination / 'annotation_removed.csv', index=False)
    plot_annotated(data, kept, str(destination / 'figures'))
    kept.write_h5ad(destination / 'annotated.h5ad')
    generate_report(str(destination))
    # Verify serialized identities too, before a completion bundle is emitted.
    import anndata as an

    check = an.read_h5ad(destination / 'annotated.h5ad', backed='r')
    try:
        stored = pd.read_csv(destination / 'cell_exclusions.csv.gz', dtype=str, keep_default_na=False)
        if (
            not check.obs_names.equals(kept.obs_names)
            or stored.cell_uid.duplicated().any()
            or set(check.obs_names) & set(stored.cell_uid)
            or set(check.obs_names) | set(stored.cell_uid) != set(origin.index)
            or stored.reason.eq('').any()
        ):
            raise ValueError('Serialized cross-sample output/ledger conservation failed')
    finally:
        check.file.close()
    sealed(
        destination,
        destination / 'final.json',
        state='complete',
        input=verified(bundle['inspected'])['input'],
        evidence=evidence_ref,
        types=types_ref,
        quality=quality_ref,
        n_input=len(origin),
        n_survived=kept.n_obs,
        n_removed=len(ledger),
    )


def main():
    import logging

    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(name)s %(levelname)s %(message)s')
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('operation')
    p.add_argument('args', nargs='+')
    a = p.parse_args()
    dest = Path.cwd()
    ref = lambda n: reference(a.args[n])
    if a.operation == 'inspect':
        inspect_input(read(a.args[0]), dest)
    elif a.operation == 'agent':
        spec, evidence, phase, parent, types = read(a.args[0])
        immutable(dest / 'agent.json', agent_spec(spec, evidence, phase, parent, types))
    elif a.operation == 'include-single':
        bundle = verified(ref(0))
        if len(bundle['samples']) != 1 and not bundle.get('chunked'):
            raise ValueError('Automatic inclusion requires exactly one sample or chunked samples')
        from .inclusion import CHUNKED_NOTE, SINGLE_SAMPLE_NOTE

        note = CHUNKED_NOTE if bundle.get('chunked') else SINGLE_SAMPLE_NOTE
        immutable(
            dest / 'decision.json',
            dict(
                accepted=True,
                evidence=ref(0),
                proposal={'samples': [dict(sample=s['sample'], include=True, reason=note) for s in bundle['samples']], 'notes': note},
            ),
        )
    elif a.operation == 'compute':
        compute(ref(0), ref(1), dest)
    elif a.operation == 'compute-round':
        compute_round(ref(0), dest)
    elif a.operation == 'deg-batch':
        deg_batch(ref(0), a.args[1].split(','), dest)
    elif a.operation == 'assemble':
        assemble(ref(0), read(a.args[1]), dest, stress=False)
    elif a.operation == 'tool':
        tool(a.args[0], Path(a.args[1]), Path(a.args[2]), dest)
    elif a.operation == 'finalize':
        finalize(ref(0), ref(1), ref(2), dest)
    else:
        raise ValueError('Unknown cross-sample operation')


if __name__ == '__main__':
    main()
    from .common import leave
    leave()
