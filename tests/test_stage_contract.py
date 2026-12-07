"""Protocol v4 pieces shared by the stage programs; pure Python, no kernel needed."""

import json

import pytest
from jsonschema import Draft202012Validator

from ecarsi.stages import contract


def test_no_argument_tools_tolerate_a_habitual_offset():
    Draft202012Validator.check_schema(contract.NO_ARGUMENTS)
    validator = Draft202012Validator(contract.NO_ARGUMENTS)
    validator.validate({})
    validator.validate({'offset': 30})   # ignored, never a wasted turn
    assert not validator.is_valid({'path': 'x'})


def test_deg_lookup_asks_for_cluster_or_gene_with_optional_thresholds():
    lookup = Draft202012Validator(contract.deg_lookup_schema())
    assert lookup.is_valid({'cluster': '3'}) and lookup.is_valid({'gene': 'CD3D', 'min_logfc': 1, 'max_padj': None})
    assert not lookup.is_valid({}) and not lookup.is_valid({'top_n': 5}) and not lookup.is_valid({'cluster': '3', 'bogus': 1})
    assert contract.lookup_arguments({'gene': 'CD3D', 'max_padj': None}, 'msp_leiden_r1.0') == {'gene': 'CD3D', 'key': 'msp_leiden_r1.0', 'cluster': ''}


def test_a_proposal_with_a_trailing_quote_is_accepted():
    proposal = '{"clusters": [{"cluster_id": "0"}]}'
    assert contract.proposal({'proposal_json': proposal + '"'}) == {'clusters': [{'cluster_id': '0'}]}
    assert contract.proposal({'proposal_json': {'clusters': []}}) == {'clusters': []}
    with pytest.raises(ValueError):   # real trailing data still reaches the error path
        contract.proposal({'proposal_json': proposal + ', "more": 1}'})
    assert contract.json_hint('Extra data: line 1 column 9') == contract.JSON_NOTE and contract.json_hint('Cover each cluster') == ''
    broken = '{"clusters": [{"cluster_id": "0", "evidence": {"markers": "Cd3e"}, {"cluster_id": "1"}]}'  # evidence not closed
    with pytest.raises(ValueError) as error:
        contract.proposal({'proposal_json': broken})
    hint = contract.json_hint(str(error.value), broken)
    assert hint.startswith(contract.JSON_BREAK) and '"Cd3e\\"}, " <<HERE>> "{\\"cluster_id' in hint


def test_checklists_exist_for_every_stage_session():
    for name in ('crosssample-inclusion', 'crosssample-annotation', 'zoomin-plan', 'zoomin-annotation'):
        assert 'Required order' in contract.checklist(name)


def test_compact_tables_keeps_markers_graph_and_unknown_blocks():
    from ecarsi.stages.execution import compact_tables
    de = "group,names,scores,logfoldchanges,pvals,pvals_adj,pct1,pct2\n" + "\n".join(
        f"{g},G{g}_{i},{30-i},{2.5+i/100:.7f},1e-9,1e-8,0.91234,0.12345" for g in ("0", "1") for i in range(20)) + "\n"
    paga = "leiden_r1.0,0,1,2\n0,0.0,0.9316574,0.01\n1,0.9316574,0.0,0.0\n2,0.01,0.0,0.0\n"
    qc = "metric,value\nmedian_doublet_score,0.0453\n"
    text = "\n\n".join(("de_top_genes_leiden_r1.0.csv\n" + de, "paga_connectivities_leiden_r1.0.csv\n" + paga, "qc_summary.csv\n" + qc))
    out = compact_tables(text)
    assert out.count("G0_") == 15 and "G0_14 2.64 0.91/0.12" in out and "G0_19" not in out
    assert "0: 1 0.93" in out and "\n2: none" in out and "qc_summary.csv\nmetric,value" in out
    assert len(out) < len(text) / 2
    assert compact_tables(text[: len(text) // 3]).startswith("de_top_genes_leiden_r1.0.csv")  # a page cut mid-row


def test_copy_light_replaces_a_same_size_stale_copy(tmp_path):
    from ecarsi.files import file_digest

    source, folder = tmp_path / "pool" / "report.md", tmp_path / "round"
    source.parent.mkdir()
    folder.mkdir()
    (folder / "report.md").write_text("old session")
    source.write_text("new session")  # same length as the stale copy
    contract.copy_light({"report.md": {"path": str(source), "sha256": file_digest(source)},
                         "x.h5ad": {"path": str(source), "sha256": "-"}}, folder)
    assert (folder / "report.md").read_text() == "new session"
    assert not (folder / "x.h5ad").exists()


def test_an_amendment_replaces_entries_by_id_and_keeps_the_rest_of_the_last_submission():
    from ecarsi.stages import contract
    state = {}
    first = {'clusters': [{'cluster_id': '0', 'label': 'A'}, {'cluster_id': '1', 'label': 'B'}],
             'boundary_reviews': [{'coarse_labels': ['A', 'B'], 'evidence': 'old'}], 'removal_review': 'r1'}
    with pytest.raises(ValueError, match='Nothing to amend'):
        contract.amended({'proposal_json': {'amend': True}}, {}, 'submit_quality')
    assert contract.amended({'proposal_json': json.dumps(first)}, state, 'submit_quality') == first
    change = {'amend': True, 'clusters': [{'cluster_id': '1', 'label': 'C'}, {'cluster_id': '2', 'label': 'D'}],
              'boundary_reviews': [{'coarse_labels': ['B', 'A'], 'evidence': 'new'}], 'removal_review': 'r2'}
    merged = contract.amended({'proposal_json': json.dumps(change)}, state, 'submit_quality')
    assert merged == {'clusters': [{'cluster_id': '0', 'label': 'A'}, {'cluster_id': '1', 'label': 'C'}, {'cluster_id': '2', 'label': 'D'}],
                      'boundary_reviews': [{'coarse_labels': ['B', 'A'], 'evidence': 'new'}], 'removal_review': 'r2'}
    merged['clusters'].clear()  # the caller's validation may change what it gets; the draft does not move
    again = contract.amended({'proposal_json': {'amend': True, 'clusters': [{'cluster': 'x'}]}}, state, 'submit_quality')
    assert [e.get('cluster_id', e.get('cluster')) for e in again['clusters']] == ['0', '1', '2', 'x']


def test_an_amendment_replaces_every_entry_of_its_cluster():
    """A whole proposal rejected for a duplicated cluster: amending that cluster once leaves one entry, in its place."""
    from ecarsi.stages import contract
    state = {}
    twice = {'clusters': [{'cluster_id': '0', 'label': 'A'}, {'cluster_id': '1', 'label': 'B'}, {'cluster_id': '0', 'label': 'A2'}]}
    contract.amended({'proposal_json': json.dumps(twice)}, state, 'submit_quality')
    fixed = contract.amended({'proposal_json': {'amend': True, 'clusters': [{'cluster_id': '0', 'label': 'A3'}]}}, state, 'submit_quality')
    assert fixed['clusters'] == [{'cluster_id': '0', 'label': 'A3'}, {'cluster_id': '1', 'label': 'B'}]


def test_an_empty_list_in_an_amendment_amends_no_entry():
    """Decision 0034: "clusters": [] beside removal_review (archived sessions, 20 times) must not drop the draft's
    removals; an empty list would now keep every cluster. A whole resubmission with [] still keeps all."""
    from ecarsi.stages import contract
    state = {}
    first = {'clusters': [{'cluster_id': '0', 'action': 'remove'}], 'removal_review': ''}
    contract.amended({'proposal_json': json.dumps(first)}, state, 'submit_quality')
    merged = contract.amended({'proposal_json': {'amend': True, 'clusters': [], 'removal_review': 'why'}}, state, 'submit_quality')
    assert merged == {'clusters': [{'cluster_id': '0', 'action': 'remove'}], 'removal_review': 'why'}
    assert contract.amended({'proposal_json': {'clusters': []}}, state, 'submit_quality') == {'clusters': []}


def test_a_zoomin_amendment_may_not_drop_a_clusters_other_removals():
    """An amended 2.0 cluster replaces all its decisions (decision 0034): leaving out a type cluster the last
    submission removed, reassigned or kept with low confidence is rejected; an explicit keep of it passes."""
    from ecarsi.stages.zoomin import amendment_losses
    draft = {'clusters': [{'cluster_id': '10', 'decisions': [
        {'type_clusters': ['4', '5'], 'action': 'remove', 'confidence': 'medium'},
        {'type_clusters': ['7'], 'action': 'reassign', 'confidence': 'high'},
        {'type_clusters': ['8'], 'action': 'keep', 'confidence': 'high'}]},
        {'cluster_id': '12', 'decisions': [{'type_clusters': ['1'], 'action': 'keep', 'confidence': 'low'}]}]}
    partial = {'amend': True, 'clusters': [{'cluster_id': '10', 'decisions': [
        {'type_clusters': ['7'], 'action': 'remove', 'confidence': 'high'}]}]}
    lost = amendment_losses({'proposal_json': json.dumps(partial)}, draft)
    assert len(lost) == 1 and "['4', '5']" in lost[0] and '10' in lost[0]
    whole = {'amend': True, 'clusters': [{'cluster_id': '10', 'decisions': [
        {'type_clusters': ['7'], 'action': 'remove', 'confidence': 'high'},
        {'type_clusters': ['4', '5'], 'action': 'keep', 'confidence': 'high'}]}]}
    assert amendment_losses({'proposal_json': json.dumps(whole)}, draft) == []  # type 8 was a plain keep
    low = {'amend': True, 'clusters': [{'cluster_id': '12', 'decisions': []}]}
    assert amendment_losses({'proposal_json': json.dumps(low)}, draft)
    assert amendment_losses({'proposal_json': json.dumps({'clusters': []})}, draft) == []  # not an amendment
    assert amendment_losses({'proposal_json': json.dumps(partial)}, None) == []


def test_leave_runs_the_exit_callbacks_and_waits_for_a_live_thread(tmp_path):
    import os
    import subprocess
    import sys
    mark = tmp_path / 'atexit'
    script = ("import atexit, sys, threading, time\n"
              "from ecarsi.stages.common import leave\n"
              f"atexit.register(lambda: open({str(mark)!r}, 'a').write('x'))\n"
              "if sys.argv[1] == 'thread':\n"
              "    threading.Thread(target=time.sleep, args=(0.2,)).start()\n"
              "leave()\n"
              "sys.exit(3)\n")
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(sys.path))
    alone = subprocess.run([sys.executable, '-c', script, 'alone'], env=env, capture_output=True, text=True)
    assert alone.returncode == 0, alone.stderr          # left at once, exit 0
    assert mark.read_text() == 'x'                      # the callbacks ran, once
    busy = subprocess.run([sys.executable, '-c', script, 'thread'], env=env, capture_output=True, text=True)
    assert busy.returncode == 3, busy.stderr            # a live thread: leave returned, the normal exit followed
    assert mark.read_text() == 'xx'
