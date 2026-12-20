"""Offline Pi baseline: same inputs, each compactor's own retention and recall."""
import asyncio
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import re
import statistics
from tempfile import TemporaryDirectory
import threading
import time

from context import count_tokens
from general import cases, local, view
from retention import Lossy, rehearse
from retrieval import FACTS, code, emit, probe


READS = 140


def seed(engine):
    prompts = {2 + i * 18: old for i, (_, old, _, _) in enumerate(FACTS)}
    prompts.update({12 + i * 18: new for i, (_, _, new, _) in enumerate(FACTS)})
    prompts[0] = 'Read the shipment trace.'
    with TemporaryDirectory() as tmp, ThreadingHTTPServer(('127.0.0.1', 0), Lossy) as server:
        server.history, server.summaries, server.marker_seen = [], 0, False
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            data, cuts = asyncio.run(asyncio.wait_for(rehearse(Path(tmp), server, prompts, engine, READS), 180))
        finally:
            server.shutdown()
        entries = [json.loads(line) for line in data.splitlines()]
        summaries = [e for e in entries if e['type'] == 'compaction']
        assert all(bool(e.get('fromHook')) == (engine == 'vcc') for e in summaries)
        boundary = next(i for i, row in enumerate(entries) if row.get('id') == summaries[-1]['firstKeptEntryId'])
        retained = str(entries[boundary:entries.index(summaries[-1])]) + str(entries[entries.index(summaries[-1]) + 1:])
        assert all(code(text) not in retained for _, old, new, _ in FACTS for text in (old, new))
        emit(engine=engine, reads=READS, cuts=cuts, summary_requests=server.summaries,
             summary_tokens=[count_tokens(e['summary']) for e in summaries], cut_ms=server.cut_ms,
             median_ms=round(statistics.median(server.cut_ms), 2))
        return data


def history(server, engine):
    data = seed(engine)
    tool = 'vcc_recall' if engine == 'vcc' else 'recall'
    for term, old, new, prompt in FACTS + [('shipment', '', 'LARCH442', 'Locate the original trace record.')]:
        initial, [row], metrics = probe(server, prompt, [(tool, {'query': term})], engine, data)
        assert not any(metrics['errors'])
        emit(engine=engine, term=term, auto_old=code(old) in initial if old else None, auto_new=code(new) in initial,
             manual_old=code(old) in row if old else None, manual_new=code(new) in row,
             active_tokens=count_tokens(initial), **metrics)
        if engine == 'local':
            assert code(new) in row and (not old or code(old) in row and code(new) in initial)
    # Insert a sibling before the final branch entry; never point the active leaf at it.
    lines = data.splitlines()
    other = dict(type='message', id='bb721ece', parentId=json.loads(lines[-1])['parentId'],
                 timestamp=json.loads(lines[-1])['timestamp'],
                 message=dict(role='user', timestamp=1, content='Mariner note: SIBLING773.'))
    fork = b'\n'.join([*lines[:-1], json.dumps(other).encode(), lines[-1]]) + b'\n'
    first, [row], metrics = probe(server, 'Check the earlier note.', [(tool, {'query': 'mariner'})], engine, fork)
    assert 'SIBLING773' not in first and not any(metrics['errors'])
    emit(engine=engine, sibling_returned='SIBLING773' in row)
    if engine == 'local':
        assert 'SIBLING773' not in row
        target = next(json.loads(line)['id'] for line in lines if b'LARCH442' in line)
        edit = dict(type='context_edit', id='ee112233', parentId=json.loads(lines[-1])['id'], targetId=target,
                    timestamp=other['timestamp'], replacement=None)
        edited = data.rstrip() + b'\n' + json.dumps(edit).encode() + b'\n'
        first, [row], metrics = probe(server, 'Look for the trace.', [(tool, {'query': 'shipment'})], engine, edited)
        assert not any(metrics['errors']) and 'LARCH442' not in first + row
        emit(engine=engine, edited_returned=False)
        # Same four cuts, inflate a neutral folded turn beyond the all-user
        # replay budget. Stress the lexical fallback, not a new replication.
        long = data.replace(b'Read the shipment trace.', b'Unrelated context. ' * 400, 1)
        assert len(long) > len(data) + 6000
        for term, old, new, prompt in FACTS:
            first, [row], metrics = probe(server, prompt, [('recall', {'query': term})], engine, long)
            assert 'reminder budget' in first and code(new) in row and not any(metrics['errors'])
            emit(overflow=term, auto_old=code(old) in first, auto_new=code(new) in first)


def receipt(text):
    match = re.search('output_page id=([0-9a-f]{16})', text)
    assert match, text[:200]
    return match[1]


def capture(server):
    for i, case in enumerate(cases()):
        for arm in (['stock', 'shell', 'capture'] if i % 2 else ['capture', 'shell', 'stock']):
            if arm == 'shell':
                text, metrics = view(server, case, arm)
            else:
                started = time.monotonic()
                calls = [('bash', {'command': 'bash job'})]
                if arm == 'capture':
                    calls.append(lambda text: ('output_page', {'id': receipt(text), 'terms': case.terms}))
                _, rows, metrics = probe(server, 'Find the relevant evidence: ' + ', '.join(case.terms), calls, arm,
                                         files={'stream': case.log, 'job': f'cat stream\nexit {case.rc}\n'})
                assert metrics['errors'][0] == bool(case.rc)
                if arm == 'capture':
                    assert not metrics['errors'][1] and f'exit {case.rc};' in rows[0]
                metrics.update(ms=round((time.monotonic() - started) * 1000), first_tokens=count_tokens(rows[0]),
                               first_hits=sum(f in rows[0] for f in case.facts))
                text = '\n'.join(rows)
            emit(case=case.name, arm=arm, raw=count_tokens(case.log), hits=sum(f in text for f in case.facts),
                 needed=len(case.facts), **metrics)
    # Combined: unabridged stderr well past the structured result cap, and dense pagination.
    log = 'retry pending\n' * 90000 + 'retry UNIQUE_MIDDLE\n' + 'retry pending\n' * 90000
    ids = []

    def dense(text):
        ids.append(receipt(text))
        return ('output_page', dict(id=ids[0], terms=['retry']))

    def more(text):
        assert '180001 matches' in text
        return ('output_page', dict(id=ids[0], terms=['retry'], offset=int(re.search('next offset=(\\d+)', text)[1])))

    calls = [('bash', {'command': 'cat evidence >&2; exit 7'}), dense, more,
             lambda _: ('output_page', dict(id=ids[0], terms=['unique_middle'])),
             ('bash', {'command': 'echo tiny >&2'}), ('bash', {'command': 'exit 2'})]
    _, rows, metrics = probe(server, 'Inspect diagnostics.', calls, 'combined', files={'evidence': log})
    assert metrics['errors'] == [True, False, False, False, False, True]
    assert 'exit 7;' in rows[0] and 'UNIQUE_MIDDLE' not in ''.join(rows[:3])
    assert rows[1] != rows[2] and 'UNIQUE_MIDDLE' in rows[3] and rows[4].strip() == 'tiny'
    assert 'exited with code 2' in rows[5] and max(map(len, rows)) < 4096
    emit(combined=True, stderr_bytes=len(log), middle=True, paged=True, **metrics)
    # Inspection results have no shell spill. Store the returned text in Pi
    # details and verify that an intentionally bounded read still passes through.
    sample = 'ordinary line\n' * 800 + 'MID[179]\n' + 'ordinary line\n' * 800
    calls = [('read', {'path': 'sample'}),
             lambda text: ('output_page', dict(id=receipt(text), terms=['mid[179]'])),
             ('read', {'path': 'sample', 'limit': 1601})]
    _, rows, metrics = probe(server, 'Inspect sample.', calls, 'combined', files={'sample': sample})
    assert not any(metrics['errors']) and 'MID[179]' not in rows[0] and all('MID[179]' in row for row in rows[1:])
    emit(combined=True, inspection=True, explicit_range=True)


if __name__ == '__main__':
    with local() as server:
        capture(server)
        for mode in ('vcc', 'local'):
            history(server, mode)
