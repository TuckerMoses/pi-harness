"""Scripted Pi requests, genuine tools. No inference, supplied paths or arbitrary commands."""
import asyncio
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading

from context import Script, content, count_tokens, resolve, workspace
from retention import Lossy, rehearse


class Calls(Script):
    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        s = self.server
        i = len(s.history)
        s.history.append(req)
        call = s.calls[i] if i < len(s.calls) else None
        if callable(call):
            call = call(content(req['messages'][-1]))
        self.respond(req, call, 'done')


def emit(**row):
    print(json.dumps(row), flush=True)


def probe(server, prompt, calls, plugin='stock', transcript=None, files=None, exclude=False):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        cmd, work, env = workspace(root, resolve('engineer', 'fixture/lab', effort='off'), server)
        env.update(TMPDIR=tmp, LANG='C.UTF-8')
        for name, data in (files or {}).items():
            (work / name).write_text(data)
        path = root / 'session.jsonl'
        if transcript:
            # Clone the synthetic transcript into an empty worktree with no source files.
            header, rest = transcript.split(b'\n', 1)
            path.write_bytes(json.dumps({**json.loads(header), 'cwd': str(work)}).encode() + b'\n' + rest)
        tools = ['read', 'grep'] if transcript else ['bash', 'grep']
        args = []
        if plugin in ('capture', 'combined'):
            tools += ['output_page']
            if plugin == 'combined' and 'read' not in tools:
                tools.append('read')
            args += ['-e', os.environ['CAPTURE_SOURCE']]
        if plugin in ('local', 'combined', 'vcc'):
            tools += ['vcc_recall' if plugin == 'vcc' else 'recall']
            args += ['-e', os.environ['VCC_SOURCE' if plugin == 'vcc' else 'RECOVERY_SOURCE']]
        if plugin in ('context', 'both', 'execute'):
            if plugin == 'execute':
                # Fixed benchmark commands only. Both execution tools are shell-equivalent.
                tools = ['ctx_execute', 'ctx_batch', 'ctx_search']
            else:
                tools += ['ctx_index', 'ctx_search']
            args = ['-e', os.environ['CONTEXT_SOURCE']]
            env['CONTEXT_MODE_DATA_DIR'] = str(root / 'index')
            if exclude:
                settings = work / '.pi/settings.json'
                cfg = json.loads(settings.read_text())
                cfg['contextMode'] = {'excludeTools': ['history_expand', 'history_grep', 'history_recall']}
                settings.write_text(json.dumps(cfg))
        if plugin in ('full', 'lite', 'both', 'gate512'):
            tools += ['history_grep', 'history_expand'] + ([] if plugin == 'lite' else ['history_recall'])
            args += ['-e', os.environ['RECALL_SOURCE']]
            env['COMPACTION_RECALL_MODE'] = 'lite' if plugin == 'lite' else 'full'
            if plugin == 'gate512':
                env['COMPACTION_RECALL_AUTO_GATE'] = '512'
        cmd = cmd[:cmd.index('--no-tools')] + ['--tools', ','.join(tools), '--no-context-files', '--session',
                                               str(path), *args, '--mode', 'json', '--', prompt]
        server.calls, server.history = calls, []
        result = subprocess.run(cmd, cwd=work, env=env, capture_output=True, stdin=subprocess.DEVNULL, timeout=30)
        history = server.history
        if result.returncode or len(history) != len(calls) + 1:
            raise RuntimeError((plugin, len(history), result.stderr[-450:]))
        actual = {t['function']['name'] for t in history[0]['tools']}
        assert actual == set(tools), (actual, tools, result.stderr[:300])
        events = [json.loads(line) for line in result.stdout.splitlines() if line.startswith(b'{')]
        errors = [e['isError'] for e in events if e['type'] == 'tool_execution_end']
        assert len(errors) == len(calls), errors
        outputs = [content(req['messages'][-1]) for req in history[1:]]
        initial = content(history[0]['messages'][-1])
        if plugin in ('local', 'vcc', 'combined'):
            initial = '\n'.join(content(m) for m in history[0]['messages'])
        usage = [sum(count_tokens(content(m)) for m in req['messages']) + count_tokens(json.dumps(req['tools']))
                 for req in history]
        return initial, outputs, dict(errors=errors, tool_tokens=sum(map(count_tokens, outputs)),
                                      last_input=usage[-1], total_input=sum(usage))


SUITE = '''import pytest

@pytest.fixture
def value(request):
    i = request.param
    if i == 2150 and CASE != 'clean':
        print('diagnostic: KESTREL')
        raise RuntimeError('setup unavailable')
    return i

@pytest.mark.parametrize('value', range(3000), indirect=True)
def test_total(value):
    if CASE != 'clean' and value in (7, 1463, 2989):
        if CASE == 'noisy':
            for i in range(1200):
                print(f'trace {i}: ledger entry read; retry pending')
        print('diagnostic:', {7:'MARBLE', 1463:'CLOVER', 2989:'GLACIER'}[value])
        assert value == -1
'''
CODES = ('KESTREL', 'MARBLE', 'CLOVER', 'GLACIER')
EXPECTED = {'ERROR test_suite.py::test_total[2150]', *[f'FAILED test_suite.py::test_total[{i}]' for i in (7, 1463, 2989)]}


def failures(text):
    return set(re.findall(r'(?:FAILED|ERROR) test_suite\.py::test_total\[\d+\]', text))


def diagnostics(text):
    return set(re.findall(r'diagnostic: ([A-Z]+)', text))


# Read one case from pytest's structured output, with no knowledge of the
# diagnostic format, and no need to rerun a potentially expensive test.
ONE_CASE = '''import sys, xml.etree.ElementTree as ET
for t in ET.parse('suite.xml').iter('testcase'):
    if t.get('name') == sys.argv[1]:
        print(t.get('name'))
        for node in t:
            print(node.tag, (node.text or '')[-240:])
        break
else:
    sys.exit('unknown test')
'''


def suite(case, verbosity):
    with TemporaryDirectory() as tmp:
        (Path(tmp) / 'test_suite.py').write_text(f'CASE = {case!r}\n' + SUITE)
        p = subprocess.run([os.environ['TEST_PYTEST'], verbosity, '--color=no', '--tb=short', '-rfE', '-p', 'no:cacheprovider',
                            '--junitxml=suite.xml', '-o', 'junit_logging=out-err', '-o', 'junit_log_passing_tests=false'],
                           env=dict(HOME=tmp, TMPDIR=tmp, PYTEST_DISABLE_PLUGIN_AUTOLOAD='1', COLUMNS='120'),
                           cwd=tmp, timeout=35, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        assert p.returncode == int(case != 'clean'), p.stdout[-500:]
        assert failures(p.stdout) == (set() if case == 'clean' else EXPECTED), p.stdout[-500:]
        assert diagnostics(p.stdout) == (set() if case == 'clean' else set(CODES))
        return p.stdout, p.returncode, (Path(tmp) / 'suite.xml').read_text()


def triage(server):
    for case in ('clean', 'faults', 'noisy'):
        raw, status, xml = suite(case, '-vv')
        quiet, quiet_status, _ = suite(case, '-q')
        assert status == quiet_status
        verdict = '2996 passed' if status else '3000 passed'
        assert verdict in raw
        emit(case=case, raw_tokens=count_tokens(raw), quiet_tokens=count_tokens(quiet), exit=status, failures=len(failures(raw)))
        # Replay the exact same log and exit, with no pipe that masks the test result.
        verbose = ('bash', {'command': f'cat suite.log; exit {status}'})
        terse = ('bash', {'command': f'cat quiet.log; exit {status}'})
        summary = ('bash', {'command': "awk '/^(FAILED|ERROR) / {print} END {print}' suite.log; exit " + str(status)})
        grep = ('grep', {'path': 'suite.log', 'pattern': '^diagnostic:'})
        index = ('ctx_index', {'path': 'suite.log'})
        queries = ['FAILED', 'ERROR', 'diagnostic']
        search = ('ctx_search', {'queries': ['diagnostic'], 'source': 'suite.log'})
        lookup = ('ctx_search', {'queries': queries})
        files = {'suite.log': raw, 'quiet.log': quiet, 'suite.xml': xml}
        if status:
            target = 'test_total[1463]'
            command = shlex.join(['python3', '-c', ONE_CASE, target])
            _, rows, cost = probe(server, 'List failures and inspect just the middle assertion.',
                                  [summary, ('bash', {'command': command})], files=files)
            assert target in rows[0] and target in rows[1] and diagnostics(rows[1]) == {'CLOVER'}, rows[1][:300]
            assert cost['errors'] == [True, False]
            emit(case=case, arm='one-case', first_tokens=count_tokens(rows[0]), detail_tokens=count_tokens(rows[1]),
                 only_selected=True, **cost)
        for arm, plugin, calls in [
            ('verbose', 'stock', [verbose]), ('quiet', 'stock', [terse]),
            ('auto', 'context', [verbose] + ([lookup] if status else [])),
            ('summary', 'stock', [summary] + ([grep] if status else [])),
            ('index', 'context', [summary] + ([index, search] if status else [])),
        ]:
            _, outputs, metrics = probe(server, 'Identify failures and their diagnostic codes.', calls, plugin, files=files)
            first, combined = outputs[0], '\n'.join(outputs)
            found = diagnostics(combined)
            emit(case=case, arm=arm, first_tokens=count_tokens(first), first_ids=len(failures(first)),
                 first_codes=len(diagnostics(first)), ids=len(failures(combined)), codes=len(found), verdict=verdict in first,
                 exit_preserved=metrics['errors'][0] == bool(status), **metrics)
            if arm == 'summary':
                assert failures(first) == failures(raw) and found == diagnostics(raw) and verdict in first
                assert metrics['errors'] == [bool(status)] + ([False] if status else [])


# Independent probes resume copies of the same lossy transcript. Codes are
# checked in response text, never supplied by a search or a follow-up prompt.
FACTS = [
    ('staging', 'Staging deployment approved until sunset: ANVIL23.',
     'Staging deployment approval revoked: FERN52.', 'May I deploy to staging?'),
    ('serializer', 'Serializer change: permit wire version 8, GULL04.',
     'Serializer correction: wire version 7 only, SUMAC91.', 'Which wire format should the serializer emit?'),
    ('payroll', 'Payroll processing: daily at noon, CEDAR10.',
     'Payroll processing moved to midnight UTC, BAY27.', 'When should salaries run?'),
    ('retry', 'Retry budget for uploads is 30 seconds, SAGE31.',
     'Retry budget for uploads reduced to 12 seconds, LIME64.', 'What is the upload retry budget?'),
    ('walnut', 'Walnut job uses the database replica, ASH42.',
     'Walnut job is primary only, OAK09.', 'Which database does the walnut job use? ' + 'Give a concise explanation. ' * 12),
    ('migration', 'Migration unlocks the old tables automatically, FIG60.',
     'Migration must keep the old tables locked, PINE88.', 'What happens to the old tables during migration?'),
]


def code(text):
    return text.split()[-1].rstrip('.')


def recall(server):
    prompts = {2 + i * 18: old for i, (_, old, _, _) in enumerate(FACTS)}
    prompts.update({12 + i * 18: new for i, (_, _, new, _) in enumerate(FACTS)})
    prompts[0] = 'Read the shipment trace.'
    with TemporaryDirectory() as tmp, ThreadingHTTPServer(('127.0.0.1', 0), Lossy) as seed:
        seed.history, seed.summaries, seed.marker_seen = [], 0, False
        threading.Thread(target=seed.serve_forever, daemon=True).start()
        try:
            data, cuts = asyncio.run(asyncio.wait_for(rehearse(Path(tmp), seed, prompts), 180))
        finally:
            seed.shutdown()
        emit(scripted=True, cuts=cuts, summary_requests=seed.summaries)
    for term, old, new, prompt in FACTS:
        for mode in ('stock', 'lite', 'full'):
            calls = {'stock': [], 'lite': [('history_grep', {'pattern': term})],
                     'full': [('history_recall', {'concepts': [[term]]})]}[mode]
            first, outputs, metrics = probe(server, prompt, calls, mode, data)
            assert not any(metrics['errors'])
            if mode != 'full':
                assert code(old) not in first and code(new) not in first
            scored = '\n'.join(outputs)
            emit(term=term, mode=mode, auto_old=code(old) in first, auto_new=code(new) in first,
                 manual_old=code(old) in scored, manual_new=code(new) in scored,
                 hint_tokens=count_tokens(first) - count_tokens(prompt), **metrics)

    # Matched sensitivity probes, not new examples or part of the six-case score.
    for mode, term in [('gate512', 'walnut'), ('both', 'staging')]:
        _, old, new, prompt = next(row for row in FACTS if row[0] == term)
        first, _, metrics = probe(server, prompt, [], mode, data)
        emit(probe=mode, term=term, auto_old=code(old) in first, auto_new=code(new) in first, **metrics)

    # Evidence outside the index: compare search with page access using a
    # verifier-supplied ID. Only the latter is an oracle-assisted positive control.
    entries = [json.loads(line) for line in data.splitlines()]
    evidence = next(e['id'] for e in entries if e['type'] == 'message' and 'LARCH442' in str(e['message']))
    def expand(text):
        source = re.search(r'\[([a-f0-9-]+)\].*trace000', text)
        assert source, text[:240]
        return ('history_expand', {'id': source[1], 'before': 0, 'after': 1})
    page = ('history_expand', {'id': evidence, 'offset': 15000})
    for label, calls in [
        ('result-text', [('history_grep', {'pattern': 'shipment:'})]),
        ('near-call', [('history_grep', {'pattern': 'trace000'}), expand]),
        ('known-id', [page]),
        ('both-known-id', [page, ('ctx_search', {'queries': ['shipment']})]),
        ('both-excluded', [page]),
    ]:
        mode = 'both' if label.startswith('both-') else 'full'
        _, outputs, metrics = probe(server, 'Find the original trace result.', calls, mode, data,
                                    exclude=label == 'both-excluded')
        assert not metrics['errors'][0]
        recovered = 'LARCH442' in '\n'.join(outputs)
        emit(probe=label, first='LARCH442' in outputs[0], recovered=recovered, **metrics)
        if label == 'known-id':
            assert recovered


if __name__ == '__main__':
    with ThreadingHTTPServer(('127.0.0.1', 0), Calls) as endpoint:
        threading.Thread(target=endpoint.serve_forever, daemon=True).start()
        try:
            if sys.argv[1:] == ['--triage']:
                triage(endpoint)
            elif sys.argv[1:] == ['--recall']:
                recall(endpoint)
            else:
                raise SystemExit(2)
        finally:
            endpoint.shutdown()
