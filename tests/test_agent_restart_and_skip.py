"""A dead agent session restarts once as a fresh session; a second death skips the sample or lineage."""
import asyncio

import pytest
from temporalio import workflow
from temporalio.client import WorkflowFailureError

from ecarsi.agent.session import reference
from ecarsi.files import read, save
from tests.fake_agent import Agent
from tests.temporal_env import QUEUE, fakes, ready, temporal


def test_restart_names_a_fresh_session_and_records_the_superseded_one(tmp_path):
    from ecarsi.control.coordinator import agent_step
    spec = dict(session_id='osp-abc', output_root=str(tmp_path / 'agent-1'), prompt='p')
    fresh = agent_step('restart', [spec, 'turn-3: failed'])
    assert fresh['session_id'] == 'osp-abc-r2' and fresh['output_root'] == str(tmp_path / 'agent-1' / 'restart')
    assert read(tmp_path / 'agent-1' / 'restart.json')['superseded'] == 'osp-abc'
    assert agent_step('restart', [spec, 'turn-3: failed']) == fresh  # an activity retry lands on the same record
    # a resume names the death in other words (before 2026-10-05: 'Child Workflow execution failed')
    assert agent_step('restart', [spec, 'Child Workflow execution failed']) == fresh
    assert read(tmp_path / 'agent-1' / 'restart.json')['reason'] == 'turn-3: failed'


@workflow.defn
class RunsOneSession:
    """run_agent is a helper that runs inside a stage workflow; this one runs it alone."""
    @workflow.run
    async def run(self) -> str:
        from ecarsi.control.common import call
        from ecarsi.control.coordinator import run_agent
        return await run_agent(dict(session_id="s"), "wf/s", call)


def test_run_agent_tries_a_second_session_once():
    def scenario(failures):
        attempts, restarts = [], []
        async def agent_outcome(session, workflow_id):
            attempts.append((session["session_id"], workflow_id))
            return {"died": "session died"} if len(attempts) <= failures else {"result": "result"}
        async def agent_step(action, args):
            assert action == "restart"
            restarts.append(args[1])
            return dict(args[0], session_id=args[0]["session_id"] + "-r2")
        async def run():
            async with temporal([RunsOneSession, Agent], fakes(agent_outcome=agent_outcome, agent_step=agent_step)) as client:
                return await client.execute_workflow(RunsOneSession.run, id="runs-one-session", task_queue=QUEUE)
        return asyncio.run(run()), attempts, restarts
    result, attempts, restarts = scenario(1)
    assert result == "result" and attempts == [("s", "wf/s"), ("s-r2", "wf/s/restart")] and restarts == ["session died"]
    with pytest.raises(WorkflowFailureError) as failed:
        scenario(2)
    assert "session died" in str(failed.value.cause)


def test_sample_whose_sessions_died_is_finalized_unannotated():
    from ecarsi.control.persample import SampleWorkflow
    events = []
    async def sample_step(action, args):
        events.append(action)
        if action == "compute":
            return dict(id="compute", output="computed.json")
        if action == "read":
            return dict(empty=False)
        if action == "agent":
            return dict(session_id="osp-s")
        if action == "skipped":
            assert "osp-s-r2" in args[2]
            return "skipped.json"
        if action == "finalize":
            assert args[2] is None and args[3] == "compute"
            return dict(id="finalize", output="final.json")
        raise AssertionError(action)
    async def agent_step(action, args):
        events.append(action)
        assert action == "restart"
        return dict(args[0], session_id="osp-s-r2")
    async def agent_outcome(session, workflow_id):
        return {"died": "session died: " + session["session_id"]}
    async def run():
        activities = fakes(sample_step=sample_step, agent_step=agent_step, agent_outcome=agent_outcome, check_pool=ready)
        async with temporal([SampleWorkflow, Agent], activities) as client:
            return await client.execute_workflow(SampleWorkflow.run, args=[dict(pool_root="pool"), dict(sample_id="s"), "partition"],
                                                 id="persample/r/sample-0", task_queue=QUEUE)
    assert asyncio.run(run()) == "finalize"
    assert events == ["compute", "read", "agent", "restart", "skipped", "finalize"]


def test_publication_lists_skipped_samples_and_fails_past_the_limit(tmp_path):
    from ecarsi.control.persample import sample_step
    save(tmp_path / 'input.json', {})

    def final(root, name, cells, annotated):
        path = root / (name + '.json')
        save(path, dict(sample=name, empty=False, annotation={'path': 'a'} if annotated else None,
                        validation=dict(n_input=cells, n_survived=cells, n_removed=0)))
        return str(path)

    def publish(root, sizes):
        root.mkdir()
        spec = dict(output_root=str(root), input_manifest=reference(tmp_path / 'input.json'))
        save(root / 'computed-b.json', dict(sample='b', validation=dict(n_survived=sizes['b'])))
        sample_step('skipped', [spec, str(root / 'computed-b.json'), 'session died twice'])
        totals = dict(total_samples=2, n_input=sum(sizes.values()), n_excluded=0, exclusions=reference(tmp_path / 'input.json'))
        return read(sample_step('publish', [spec, [final(root, 'a', sizes['a'], True), final(root, 'b', sizes['b'], False)], [], totals]))
    kept = publish(tmp_path / 'small', dict(a=95, b=5))
    assert kept['state'] == 'complete' and kept['failed_samples'] == []
    assert kept['skipped_samples'] == [dict(sample='b', n_cells=5, error='session died twice')]
    lost = publish(tmp_path / 'large', dict(a=80, b=20))
    assert lost['state'] == 'incomplete' and [f['sample'] for f in lost['failed_samples']] == ['b']
    assert '10%' in lost['failed_samples'][0]['error']


@pytest.mark.parametrize("cells,outcome", [(10, "merged"), (20, "failed")])
def test_lineage_whose_sessions_died_keeps_its_labels_within_the_limit(cells, outcome):
    from tests.test_zoomin_workflow import run_zoom, sessions, zoom_fakes
    requests, events = {}, []
    lines = [dict(name="A", zoom=True, n_cells=100 - cells), dict(name="B", zoom=True, n_cells=cells)]
    def answer(session, workflow_id):  # both sessions of lineage 1 die; lineage 0 is annotated
        if session["session_id"].startswith("agent-lineage-1-"):
            return {"died": "session died: " + session["session_id"]}
        return {"result": "lineage-decision"}
    async def agent_step(action, args):
        assert action == "restart"
        return dict(args[0], session_id=args[0]["session_id"] + "-r2")
    activities = zoom_fakes(lines, requests, events) + sessions(answer) + fakes(agent_step=agent_step)
    if outcome == "failed":
        with pytest.raises(WorkflowFailureError) as failed:
            run_zoom(activities)
        assert "over 10%" in str(failed.value.cause)
        return
    assert run_zoom(activities) == "publication" and [a for a, _ in events].count("apply") == 1
    action, payload = events[-1]
    assert action == "merge" and len(payload["paths"]) == 3
    assert [(s["index"], s["name"], s["n_cells"]) for s in payload["skipped"]] == [(1, "B", 10)]
    assert "session died: agent" in payload["skipped"][0]["error"] and payload["skipped"][0]["error"].endswith("-r2")


def test_plan_without_marks_skipped_lineages_as_not_zoomed():
    from ecarsi.stages.zoomin import plan_without
    plan = {'lineages': [dict(name='A', zoom=True), dict(name='B', zoom=True), dict(name='C', zoom=False, reason='small')]}
    out = plan_without(plan, [dict(name='B', error='died')])
    assert [line['zoom'] for line in out['lineages']] == [True, False, False]
    assert 'died' in out['lineages'][1]['reason'] and out['lineages'][2]['reason'] == 'small' and plan['lineages'][1]['zoom']
    with pytest.raises(ValueError, match='zoomed lineages'):
        plan_without(plan, [dict(name='C', error='x')])


def test_resume_treats_requests_of_superseded_sessions_as_settled(tmp_path):
    from ecarsi.control.dataset import request_session, request_states, superseded_sessions
    from ecarsi.warm_pool.state import submit
    root = tmp_path / 'dataset'
    agent = root / 'units/u/01-per-sample/agent-1'
    for folder in (agent / 'restart', root / 'units/u/rounds/round01/03-zoom-in/zoom-1'):
        folder.mkdir(parents=True)
    save(agent / 'restart.json', dict(superseded='osp-a', spec={}))
    save(agent / 'restart/context-reset-2.json', dict(spec=dict(session_id='osp-a-r2-g2')))
    save(root / 'units/u/rounds/round01/03-zoom-in/zoom-1/context-reset-3.json', dict(spec=dict(session_id='zoom-z-g3')))
    assert superseded_sessions(root) == {'osp-a', 'osp-a-r2', 'zoom-z-g2'}
    cross = root / 'units/u/rounds/round01/02-cross-sample/cross-1'
    (cross / 'generation-2').mkdir(parents=True)
    save(cross / 'restart.json', dict(superseded='cross-c', spec={}))
    save(cross / 'context-reset-2.json', dict(spec=dict(session_id='cross-c-g2')))
    save(cross / 'generation-2/context-reset-3.json', dict(spec=dict(session_id='cross-c-g3')))
    # a restart supersedes every generation of the session that died, the one live at the restart included
    assert superseded_sessions(root) == {'osp-a', 'osp-a-r2', 'zoom-z-g2', 'cross-c', 'cross-c-g2', 'cross-c-g3'}
    assert request_session(dict(request_id='osp-a.turn-3')) == 'osp-a'
    assert request_session(dict(request_id='osp-a-r2.tool-ff')) == 'osp-a-r2'
    assert request_session(dict(request_id='agent-ff', operation_id='agent.call',
                                args=['-m', 'ecarsi.agent.dispatch', 'execute', '/b/requests/osp-a.turn-3/dispatch-1.json'])) == 'osp-a'
    assert request_session(dict(request_id='r.compute-1', operation_id='osp.compute')) is None
    for name in ('pool', 'bridge'):
        service = tmp_path / name
        service.mkdir(mode=0o700)
        (service / 'requests').mkdir()
        save(service / 'config.json', {'runtime': {}})
    trace = dict(workflow_id='persample/r', dataset_id='D', unit_id='osp.tool')
    task = submit(str(tmp_path / 'pool'), dict(request_id='osp-a.tool-1', operation_id='osp.tool', trace=trace,
                                             args=['-c', 'pass'], cpus=1, memory_mb=64, timeout_seconds=10, outputs=['x']))
    save(tmp_path / 'pool/requests/osp-a.tool-1' / task['attempt_id'] / 'receipt.json', {'outputs': [], 'state': 'failed'})
    with pytest.raises(ValueError, match='Reconcile osp-a.tool-1'):
        request_states(str(tmp_path / 'pool'), str(tmp_path / 'bridge'), {'persample/r'}, set(), {'osp-a'})
    states = request_states(str(tmp_path / 'pool'), str(tmp_path / 'bridge'), {'persample/r'}, {'osp-a'}, {'osp-a'})
    assert states == [dict(service='pool_root', request_id='osp-a.tool-1', state='superseded_session')]
    # a tool call that failed for good is a consumed result, not unfinished work
    save(tmp_path / 'pool/requests/osp-a.tool-1' / task['attempt_id'] / 'receipt.json', {'outputs': [], 'state': 'failed', 'retryable': False})
    states = request_states(str(tmp_path / 'pool'), str(tmp_path / 'bridge'), {'persample/r'}, set(), {'osp-a'})
    assert states == [dict(service='pool_root', request_id='osp-a.tool-1', state='settled_tool_failure')]


def test_release_lists_skipped_samples_for_review(tmp_path):
    import pandas as pd
    from ecarsi.stages.release import review_items
    save(tmp_path / 'per-sample.json', dict(skipped_samples=[dict(sample='b', n_cells=5, error='session died twice')]))
    unit = dict(per_sample=reference(tmp_path / 'per-sample.json'), rounds=[], forced_release=False)
    exclusions = pd.DataFrame(columns=['round', 'release_stage', 'reason', 'cell_uid'])
    items = review_items(unit, exclusions, [])
    assert [(i.kind, i.scope, i.n_cells) for i in items] == [('agent_skipped', 'b', 5)]
    assert 'session died twice' in items[0].note
    assert items[0].link == '01-per-sample/b/report.html'  # unit-relative: the page prefixes the unit (#26)


def test_release_lists_rejected_sources_and_policy_exclusions_for_review(tmp_path):
    import pandas as pd
    from ecarsi import layout as L
    from ecarsi.run_state import write_json
    from ecarsi.stages.release import review_items
    organized = tmp_path / '00-organize'
    write_json(L.organize_manifest(organized), {'source_inventory': [
        {'name': 'good', 'state': 'accepted'}, {'name': 'bad', 'state': 'rejected'}],
        'profiles': [{'name': 'good', 'eca_pp_decision': {'warning': 'ECA-PP batch: Harmony did not converge'}}]})
    save(tmp_path / 'per-sample.json', {})
    unit = dict(unit={'path': str(organized / 'units' / 'u')}, per_sample=reference(tmp_path / 'per-sample.json'),
                rounds=[], forced_release=False)
    exclusions = pd.DataFrame({'round': [0, 0, 0], 'release_stage': ['per-sample'] * 3, 'cell_uid': ['a', 'b', 'c'],
                               'reason': ['upstream_qc_blank', 'upstream_qc_blank', 'low_counts'],
                               'operation': ['persample.partition', 'persample.partition', 'osp.compute']})
    items = review_items(unit, exclusions, [])
    assert [(i.kind, i.scope, i.n_cells) for i in items] == [
        ('upstream_review', 'bad', None), ('upstream_review', 'good', None), ('policy_excluded', 'upstream_qc_blank', 2)]
    assert 'did not converge' in items[1].note and items[2].link == 'release/cell_exclusions.csv.gz'


def test_a_restart_pins_the_program_files_as_they_are_now(tmp_path):
    from ecarsi.control.coordinator import agent_step
    from ecarsi.files import reference
    program = tmp_path / 'zoomin.py'
    program.write_text('old')
    evidence = tmp_path / 'evidence.json'
    evidence.write_text('{}')
    spec = dict(session_id='zoom-abc', output_root=str(tmp_path / 'agent-2'),
                tools=[dict(name='submit_quality', inputs=[reference(program), reference(evidence), 'not-a-reference'])])
    program.write_text('new')   # a deployment changed the stage file under the dead session
    fresh = agent_step('restart', [spec, 'tool: input identity mismatch'])
    assert fresh['tools'][0]['inputs'][0] == reference(program) and fresh['tools'][0]['inputs'][0]['sha256'] != spec['tools'][0]['inputs'][0]['sha256']
    assert fresh['tools'][0]['inputs'][1] == reference(evidence) and fresh['tools'][0]['inputs'][2] == 'not-a-reference'
    assert spec['tools'][0]['inputs'][0]['sha256'] != fresh['tools'][0]['inputs'][0]['sha256'] and 'tools' in spec  # the original spec is untouched


def test_release_lists_a_sample_exclusion_the_code_check_turned_down(tmp_path):
    """#73: the inclusion record of round one's cross-sample names the samples included against the agent's
    low-quality exclusion; needs_review lists them as removal_retained."""
    import pandas as pd
    from ecarsi.stages.release import review_items
    save(tmp_path / 'per-sample.json', {})
    save(tmp_path / 'decision.json', dict(accepted=True, proposal=dict(notes='', samples=[
        dict(sample='a', include=True, reason='fine'),
        dict(sample='b', include=True, requested_include=False, exclude_reason='low-quality', reason='shattered', host_adjustment=dict(
            policy='removal_check_v1', state='low-quality', n_cells=812, evidence='n_genes_by_counts AUC 0.55 p 0.2'))])))
    unit = dict(per_sample=reference(tmp_path / 'per-sample.json'), rounds=[], forced_release=False)
    exclusions = pd.DataFrame(columns=['round', 'release_stage', 'reason', 'cell_uid'])
    source = reference(tmp_path / 'decision.json')
    items = review_items(unit, exclusions, [dict(round=1, stage='cross-sample', scope='', source=source, value=read(tmp_path / 'decision.json'))])
    assert [(i.kind, i.scope, i.n_cells, i.action) for i in items] == [('removal_retained', 'b', 812, 'include')]
    assert 'AUC 0.55' in items[0].note
