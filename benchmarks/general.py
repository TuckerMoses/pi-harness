"""Compare output reduction, not parsers. Extensions run only with the synthetic provider."""
import argparse
from contextlib import contextmanager
from dataclasses import dataclass
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import threading
import time

from context import count_tokens
from profiles import RUNTIME
from retrieval import Calls, CODES, EXPECTED, emit, probe, suite


@dataclass
class Case:
    name: str
    log: str
    rc: int
    terms: list[str]
    facts: list[str]


def recorded(tool, args, files, status):
    with TemporaryDirectory() as tmp:
        for name, data in files.items():
            (Path(tmp) / name).write_text(data)
        run = subprocess.run([os.environ[tool], *args], stdin=subprocess.DEVNULL, cwd=tmp, timeout=40,
                             env=dict(HOME=tmp, PATH=RUNTIME['tools'], TMPDIR=tmp, LC_ALL='C', GIT_CONFIG_NOSYSTEM='1'),
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        assert run.returncode == status, run.stdout[-340:]
        return run.stdout


def cases():
    log, rc, _ = suite('noisy', '-vv')
    yield Case('pytest', log, rc, ['FAILED', 'ERROR', 'diagnostic'], sorted(EXPECTED) + list(CODES))
    tests = '''const test = require('node:test');
const bad = {13:'bluejay',782:'pinecone',1390:'clamshell'};
for (let i=0;i<1400;i++) test(`invoice ${i}`,()=>{ if (bad[i]) throw Error(`mismatch: ${bad[i]}`) });'''
    log = recorded('TEST_NODE', ['--test', '--test-reporter=tap', 'spec.cjs'], {'spec.cjs': tests}, 1)
    yield Case('node', log, 1, ['not ok', 'error:', 'fail '], ['invoice 13\n', 'invoice 782\n', 'invoice 1390\n',
                                                           'bluejay', 'pinecone', 'clamshell'])
    faults = {40: 'MISSING_INVOICE', 850: 'MISSING_DISCOUNT', 1450: 'MISSING_REFUND'}
    lines = [f'#error {faults[i]}' if i in faults else f'#warning obsolete field {i}' for i in range(1500)]
    log = recorded('TEST_CC', ['-fsyntax-only', '-fdiagnostics-color=never', 'check.c'], {'check.c': '\n'.join(lines)}, 1)
    yield Case('gcc', log, 1, ['error:', 'fatal'], list(faults.values()))
    # Simulated installation trace only: no dependency resolution, downloads or scripts.
    failed = {161: 'timeout cedar@3', 1482: 'unavailable maple@9', 2997: 'conflict alder@4'}
    log = ''.join(f'error {failed[i]}\n' if i in failed else f'resolved component-{i}@2.0.1 (cached)\n' for i in range(3100))
    yield Case('install', log, 2, ['error', 'failed'], list(failed.values()))
    route = {55: 'quartz', 1717: 'osprey', 3292: 'linen'}
    files = {f'part{i}.txt': ''.join('process ' + (f'legacy_queue {route[j]}' if j in route else f'queue {j}') + '\n'
                                     for j in range(i * 340, (i + 1) * 340)) for i in range(10)}
    log = recorded('TEST_GIT', ['grep', '--no-index', '-n', 'process', '--', *files], files, 0)
    yield Case('tree', log, 0, ['legacy_queue'], [f'part{i//340}.txt:{i%340+1}:process legacy_queue {v}' for i, v in route.items()])
    def version(suffix):
        return ''.join(f'{i} route={route.get(i, "default")}_{suffix}\n' for i in range(3400))
    log = recorded('TEST_GIT', ['diff', '--no-index', '--no-color', 'old', 'new'],
                   {'old': version('a'), 'new': version('b')}, 1)
    yield Case('diff', log, 1, list(route.values()), [f'{v}_{s}' for v in route.values() for s in ('a', 'b')])
    for kind in ('ndjson', 'csv'):
        values = {9: 1271, 744: 9038, 1529: 4063, 2299: 7821}
        rows = [(i, 'willow' if i in values else 'ginkgo', values.get(i, i % 91)) for i in range(2300)]
        log = ''.join((json.dumps(dict(zip(('id', 'client', 'total'), row))) if kind == 'ndjson'
                       else ','.join(map(str, row))) + '\n' for row in rows)
        yield Case(kind, log, 0, ['willow'], [('"total": ' if kind == 'ndjson' else ',') + str(v) for v in values.values()])
    log, rc, _ = suite('clean', '-vv')
    yield Case('clean', log, rc, ['FAILED', 'ERROR', 'passed in'], ['3000 passed'])
    # Deliberate counterexample to a head-only filter: a frequent term with
    # the relevant line in the middle. No second, easier keyword supplied.
    log = ''.join(f'worker {i} retry ' + ('stopped: HAZEL98' if i == 1478 else 'scheduled') + '\n' for i in range(3000))
    yield Case('dense', log, 0, ['retry'], ['HAZEL98'])


@contextmanager
def local():
    with ThreadingHTTPServer(('127.0.0.1', 0), Calls) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            yield server
        finally:
            server.shutdown()


# Same fixed capture and literal filter for every source. Bound lines and bytes,
# not just the initial response. No user or model code interpolated here.
def reduction():
    return ("bash job >saved.log 2>&1; rc=$?; "
            "grep -iF -f keywords saved.log >matches; "
            "printf 'exit %s; %s matches; preview up to 40 lines, 240 columns, 4096 bytes\\n' \"$rc\" \"$(wc -l <matches)\"; "
            'cut -c1-240 matches | head -40 | head -c 4096; exit "$rc"')


def view(server, case, arm, follow=True):
    job = 'bash job 2>&1'
    terms = case.terms
    program = reduction()
    if arm == 'shell':
        call = ('bash', {'command': program})
    elif arm == 'batch':
        call = ('ctx_batch', {'commands': [job], 'queries': terms})
    elif arm == 'intent':
        call = ('ctx_execute', {'language': 'shell', 'code': job, 'intent': ' '.join(terms)})
    elif arm == 'reduce':
        call = ('ctx_execute', {'language': 'shell', 'code': program})
    else:
        raise ValueError(arm)
    started = time.monotonic()
    calls = [call]
    if follow and arm in ('batch', 'intent'):
        calls.append(('ctx_search', {'queries': terms, 'scope': 'session'}))
    _, outputs, metrics = probe(server, 'Find the relevant evidence: ' + ', '.join(terms), calls,
                                'stock' if arm == 'shell' else 'execute',
                                files={'stream': case.log, 'keywords': '\n'.join(terms) + '\n',
                                       'job': f'cat stream\nexit {case.rc}\n'})
    metrics['ms'] = round((time.monotonic() - started) * 1000)
    metrics.update(first_hits=sum(f in outputs[0] for f in case.facts), first_tokens=count_tokens(outputs[0]))
    return '\n'.join(outputs), metrics


def controls(server):
    # A real successful stderr warning, shell exit 1 with stdout only, and
    # an earlier failed command followed by success in the same batch.
    files = {'warn': 'echo WALNUT >&2\n', 'fail': 'echo APRICOT\nexit 1\n', 'ok': 'echo PEACH\n'}
    for command in ['bash warn', 'bash fail', 'bash fail; bash ok']:
        for arm in ('intent', 'batch'):
            call = (('ctx_execute', dict(language='shell', code=command)) if arm == 'intent' else
                    ('ctx_batch', dict(commands=command.split('; '), queries=['outcome'])))
            _, outputs, metrics = probe(server, 'Report status.', [call], 'execute', files=files)
            text = outputs[0]
            emit(control=command, arm=arm, exit_one='exit 1' in text, error=metrics['errors'][0],
                 warning='WALNUT' in text, ran_first='APRICOT' in text, ran_last='PEACH' in text)


def screen():
    with local() as server:
        for i, case in enumerate(cases()):
            assert case.facts and all(f in case.log for f in case.facts), case.name
            arms = ['shell', 'intent', 'batch', 'reduce']
            for arm in arms[i % 4:] + arms[:i % 4]:
                text, metrics = view(server, case, arm)
                hit = sum(f in text for f in case.facts)
                emit(case=case.name, arm=arm, raw=count_tokens(case.log), hits=hit, needed=len(case.facts),
                     status=case.rc, exit_visible=f'exit {case.rc}' in text, **metrics)
        controls(server)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--check', action='store_true')
    mode.add_argument('--execute', type=int, choices=[6], help='Six bounded Sol sessions, at most 18 subscription requests')
    args = parser.parse_args()
    if args.check or args.execute:
        from interpretation import compare
        compare(bool(args.execute))
    else:
        screen()
