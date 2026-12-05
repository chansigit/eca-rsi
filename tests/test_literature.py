"""search_literature (owner 2026-12-05): LitSense sentences per question, a shared cache, request starts spaced across
workers by one file lock, a runaway guard per session, and an answer instead of an error when the service fails."""
import time

import pytest

from ecarsi.stages import tools

HIT = dict(pmid=1, pmcid='PMC1', section='RESULTS', score=0.7123, text='MS4A1 marks B cells. ' * 30, annotations=[])


def test_answers_cache_and_pace(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(tools, '_fetch', lambda q: calls.append((q, time.time())) or [HIT] * 9)
    monkeypatch.setattr(tools, 'LITERATURE_GAP', 0.2)
    state = dict(literature=str(tmp_path / 'literature'))
    content = tools.search_literature(state, dict(questions=['MS4A1 B cell', 'CD3E T cell', ' MS4A1 B cell ']))['content']
    assert list(content) == ['MS4A1 B cell', 'CD3E T cell'] and state['searches'] == 2
    found = content['MS4A1 B cell']
    assert len(found) == tools.SENTENCES and found[0] == dict(pmid=1, section='RESULTS', score=0.712, text=HIT['text'][:tools.SENTENCE_CHARS])
    starts = sorted(t for _, t in calls)
    assert len(calls) == 2 and starts[1] - starts[0] >= 0.19  # one request start per gap, across threads too
    assert tools.search_literature(state, dict(questions=['ms4a1 b cell']))['content']['ms4a1 b cell'] == found
    assert len(calls) == 2  # cached, case-insensitive


def test_a_failing_service_answers_and_is_not_cached(tmp_path, monkeypatch):
    def down(question):
        raise OSError('HTTP Error 429')
    monkeypatch.setattr(tools, '_fetch', down)
    monkeypatch.setattr(tools.time, 'sleep', lambda s: None)
    state = dict(literature=str(tmp_path / 'literature'))
    assert tools.search_literature(state, dict(questions=['CD3E T cell']))['content'] == {'CD3E T cell': tools.LITERATURE_UNAVAILABLE}
    assert not (tmp_path / 'literature' / 'cache').exists()


def test_runaway_guard_and_switch(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match='not available'):
        tools.search_literature(dict(literature=None), dict(questions=['CD3E']))
    root = tools.literature_root(dict(bridge_root=str(tmp_path)))
    with pytest.raises(ValueError, match='limit is 100'):
        tools.search_literature(dict(literature=root, searches=99), dict(questions=['CD3E', 'CD4']))
    monkeypatch.setattr(tools, '_fetch', lambda q: pytest.fail('the switch is off'))
    (tmp_path / 'config.json').write_text('{"literature": false}')  # the bridge's switch, read at each call
    state = dict(literature=root)
    assert tools.search_literature(state, dict(questions=['CD3E']))['content'] == tools.LITERATURE_UNAVAILABLE
