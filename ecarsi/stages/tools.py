"""The agent tools the cross-sample and zoom-in stages share (#59), and the tail of every tool call.

A stage's tool() reads its state and arguments, then calls run() with a function that answers its own tools
and falls back on the functions here; run() turns a rejected call into {is_error, content + hint}, adds
AMEND_NOTE when the rejected tool was a submission with a draft, and writes state.json and result.json.
Per-sample keeps its own tools: its evidence is a live clustered.h5ad read by OSP, and its results carry
text/error, not content/is_error."""
import time
from pathlib import Path

from ..files import digest, immutable, read, save
from .common import artifact, gene_answer, png_url, qc_answer
from .contract import AMEND_NOTE, evidence_page, evidence_paths

TEXT = ('.csv', '.json', '.md', '.txt')
TEXT_PAGE = 16000  # characters per read_evidence page
IMAGE_BUDGET = 8 * 2**20  # bytes per figure
ERROR_CHARS, RESULT_CHARS = 8000, 16000


def read_evidence(state, args, path):
    """One figure, or one page of a text artifact at args['offset']; records the read in state['read']."""
    if path.suffix == '.png':
        if path.stat().st_size > IMAGE_BUDGET:
            raise ValueError('Figure exceeds the image budget')
        response = dict(content=args['path'], images=[png_url(path)])
    elif path.suffix in TEXT:
        with path.open() as stream:
            stream.seek(args['offset'])
            text = stream.read(TEXT_PAGE)
            offset = stream.tell()
            response = dict(content=text, next_offset=offset if stream.read(1) else None)
    else:
        raise ValueError('Use registered matrix/database tools for this artifact')
    state['read'] = sorted(set(state['read']) | {args['path']})
    return response


def list_evidence(bundle, args):
    page, nxt = evidence_page(evidence_paths(bundle), args.get('offset') or 0)
    return dict(content=page, next_offset=nxt)


def deg_query(bundle, name, args, state, key):
    """deg_lookup or deg_sql on the bundle's deg.sqlite; records the query in state['lookups']."""
    from msp.api import DegTables
    with DegTables(database=artifact(bundle, 'deg.sqlite'), base_key=key) as tables:
        content = tables.lookup(**args) if name == 'deg_lookup' else tables.sql(**args)
    state['lookups'].append(args)
    return dict(content=content)


def check_genes(bundle, args, key, load):
    return dict(content=gene_answer(bundle, args['genes'], key, [args['cluster']] if args['cluster'] else None, load))


def check_qc_scores(bundle, state, key):
    state['qc'] = True
    return dict(content=qc_answer(bundle, key))


# Literature (owner 2026-12-05): sentences from PubMed and PMC by NCBI LitSense 2.0, for the cross-sample type and
# quality sessions and the zoom-in lineage sessions. Every worker paces its requests through one file lock in the
# bridge root (LitSense asks for at most one request a second) and answers repeated questions from a shared cache.
LITERATURE_URL = 'https://www.ncbi.nlm.nih.gov/research/litsense2-api/api/sentences/'
LITERATURE_GAP = 1.0  # seconds between the starts of two requests, across all workers
LITERATURE_SESSION_LIMIT = 100  # questions per session: a runaway guard, not a budget
SENTENCES, SENTENCE_CHARS = 5, 300  # per question
LITERATURE_UNAVAILABLE = 'Literature search is unavailable right now; decide from the data.'
LITERATURE_TOOL = (
    {'type': 'object', 'additionalProperties': False, 'required': ['questions'], 'properties': {'questions': {
        'type': 'array', 'minItems': 1, 'maxItems': 8, 'items': {'type': 'string', 'minLength': 3, 'maxLength': 200}}}},
    'Search sentences of PubMed and PMC articles (NCBI LitSense) for up to 8 short questions about genes and cell '
    'types, e.g. "MS4A1 CD79A B cell marker" or "Sox17 arterial endothelial cells". Returns the 5 best-matching '
    'sentences per question with their PMIDs. Use it where a marker, a rare cell type or a state is uncertain to you, '
    'and cite the PMIDs in your evidence. Ask about biology only: no dataset, sample or cluster names.',
    False,
)


def literature_root(spec):
    """Where search_literature keeps its lock and cache. A session's tool state names it; the switch is read at each
    call, so turning it off never changes a session's records."""
    return str(Path(spec['bridge_root']) / 'literature')


def search_literature(state, args):
    if not state.get('literature'):
        raise ValueError('Literature search is not available in this session')
    if (read(Path(state['literature']).parent / 'config.json') or {}).get('literature') is False:  # the bridge's switch
        return dict(content=LITERATURE_UNAVAILABLE)
    questions = list(dict.fromkeys(q.strip() for q in args['questions'] if q.strip()))
    asked = state.get('searches', 0)
    if asked + len(questions) > LITERATURE_SESSION_LIMIT:
        raise ValueError(f'This session has asked {asked} literature questions, the limit is {LITERATURE_SESSION_LIMIT}; '
                         'decide from the data')
    state['searches'] = asked + len(questions)
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(len(questions)) as pool:  # the lock spaces their requests; the waits overlap
        return dict(content=dict(zip(questions, pool.map(lambda q: _sentences(Path(state['literature']), q), questions))))


def _sentences(root, question):
    cached = root / 'cache' / (key := digest(question.lower()))[:2] / (key + '.json')
    if (found := read(cached)) is not None:
        return found
    for attempt in range(3):
        _pace(root)
        try:
            found = [dict(pmid=s['pmid'], section=s.get('section'), score=round(float(s['score']), 3),
                          text=s['text'][:SENTENCE_CHARS]) for s in _fetch(question)[:SENTENCES]]
            break
        except Exception:  # noqa: BLE001 - rate limit, timeout or outage: the agent decides from the data
            time.sleep(2 * (attempt + 1))
    else:
        return LITERATURE_UNAVAILABLE
    cached.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    save(cached, found)
    return found


def _fetch(question):
    import json
    import urllib.parse
    import urllib.request
    url = LITERATURE_URL + '?' + urllib.parse.urlencode(dict(query=question, rerank='true'))
    with urllib.request.urlopen(url, timeout=60) as response:
        return json.load(response)


def _pace(root):
    """Wait until LITERATURE_GAP after the last request start of any worker (a file flock holds across nodes on
    Lustre), then record this one's."""
    import fcntl
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with open(root / 'pace', 'a+') as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        stream.seek(0)
        last = float(stream.read() or 0)
        time.sleep(max(0.0, last + LITERATURE_GAP - time.time()))
        stream.seek(0)
        stream.truncate()
        stream.write(repr(time.time()))


def run(name, state, destination, answer, submits, hint):
    """Write the result of one tool call: answer() -> response, or the rejection with hint(content) and, for a
    submission that has a draft, AMEND_NOTE; then state.json and result.json in destination."""
    try:
        response = answer()
    except (ValueError, KeyError, TypeError, IndexError) as exc:
        content = str(exc)[:ERROR_CHARS]
        try:
            text = hint(content)
        except Exception:  # noqa: BLE001 - a hint must never turn a correctable error into a crash
            text = ''
        if name in submits and name in state.get('drafts', {}):
            text = (text + '\n' + AMEND_NOTE).strip()
        response = {'is_error': True, 'content': (content + '\n' + text)[:RESULT_CHARS] if text else content}
    response['state'] = immutable(destination / 'state.json', state)
    save(destination / 'result.json', response)
