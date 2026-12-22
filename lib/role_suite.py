"""Frozen, tool-free role screen. Only the models' answers and timings are stochastic."""
from contextlib import closing, redirect_stdout
import hashlib
import io
import json
import os
from tempfile import NamedTemporaryFile, TemporaryDirectory

import access
import bench
import native
from profiles import RUNTIME, resolve, subscription
import task


CASES = ('trace-files', 'trace-no-path', 'review-boundary', 'review-clean', 'schedule-dependencies',
         'contract-selection', task.DEFAULT, task.CHANGELOG, task.TESTER,
         '24366-manager-0', '24393-manager-0', '42939-manager-0')


def fingerprint(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def plan(db, snapshot, again):
    specs = []
    for name in CASES:
        role = task.role(name)
        profile = dict(resolve(role, **snapshot['roles'][role]), tools=[], children=[])
        _, spec = next(bench.plan([profile], 1, name))
        specs.append(spec)
    suite = fingerprint(['role-screen-v1', snapshot['roles'], specs])
    previous = [json.loads(raw) for raw, in db.execute('SELECT spec FROM trials')]
    repeat = max((s['repetition'] for s in previous if s.get('suite') == suite), default=0)

    def rows(number):
        for spec in specs:
            item = dict(spec, suite=suite, repetition=number)
            key = bench.trial_key(item)
            saved = db.execute('SELECT status,metrics FROM trials WHERE id=?', (key,)).fetchone()
            status, metrics = saved or ('queued', None)
            yield key, item, status, json.loads(metrics or '{}')

    attempts = list(rows(repeat))
    if again:
        if any(status not in ('pass', 'fail', 'reviewed') for _, _, status, _ in attempts):
            raise ValueError('finish or review the current screen before starting another')
        attempts = list(rows(repeat + 1))
    return attempts


def describe(snapshot, attempts):
    specs = [spec for _, spec, _, _ in attempts]
    roles = snapshot['roles']
    covered = {spec['profile']['role'] for spec in specs}
    states = [status for _, _, status, _ in attempts]
    pending = states.count('queued')
    lines = [f'Role benchmark #{specs[0]["repetition"] + 1}: {pending} new requests maximum, '
             f'{states.count("pass")} passed, {states.count("fail")} failed, '
             f'{len(states) - states.count("pass") - states.count("fail") - pending} unresolved/reviewed.',
             'Tool-free: six qualification, two implementation, one tester and three Manager cases.']
    for role in sorted(covered):
        lines.append(f'{role}: {roles[role]["model"]} {roles[role]["effort"]}')
    lines.append('Not tested: ' + ', '.join(sorted(set(roles) - covered)))
    if any(state in ('interrupted', 'running') for state in states):
        lines.append('Paused on an unresolved claim. Inspect pi-bench report.')
    path = access.state() / 'benchmarks/latest.md'
    lines.append(str(path))
    digest = fingerprint([snapshot, [(key, status) for key, _, status, _ in attempts]])
    return dict(summary='\n'.join(lines), digest=digest, revision=snapshot['revision'],
                requests=pending, submitted=states.count('submitted'))


def save(db, snapshot):
    rows = plan(db, snapshot, False)
    info = describe(snapshot, rows)
    root = access.state() / 'benchmarks'
    root.mkdir(mode=0o700, exist_ok=True)
    first = rows[0][1]
    report = root / f"{first['suite'][:20]}-{first['repetition'] + 1}.md"
    lines = ['# ' + info['summary'].replace('\n', '  \n'), '',
             '| Task | Role | Model | Effort | Result | Tokens | Seconds | Trial |',
             '|---|---|---|---|---|---:|---:|---|']
    for key, spec, status, metrics in rows:
        p = spec['profile']
        tokens = metrics.get('usage', {}).get('totalTokens', '—')
        lines.append(f"| {spec['task']} | {p['role']} | {p['model']} | {p['effort']} | {status} | "
                     f"{tokens} | {metrics.get('seconds', '—')} | `{key}` |")
    lines.extend(['', 'Missing receipts are unknown, not zero. No model judge or automatic retries.',
                  '', '## Frozen defaults', '```json', json.dumps(snapshot['roles'], sort_keys=True, indent=2), '```', ''])
    for path in (report, root / 'latest.md'):
        with NamedTemporaryFile(dir=root, delete=False) as tmp:
            tmp.write('\n'.join(lines).encode())
        os.replace(tmp.name, path)
    return info


def preflight(db, rows):
    binary = None
    models = {spec['profile']['model'] for _, spec, status, _ in rows if status == 'queued'}
    for model in sorted(models):
        access.check_breaker(db, model)
        if model.startswith('claude-bridge/'):
            access.check_breaker(db, model.replace('claude-bridge/', 'claude-code/'))
            binary, version = access.preflight()
            if model.endswith('-5-6') and tuple(map(int, version.split('.'))) < (2, 1, 354):
                raise ValueError('Claude Code 2.1.354 or later required')
        else:
            with TemporaryDirectory() as work:
                subscription(dict(model=model, packages=[]), work, access.clean_env())
    for _, spec, status, _ in rows:
        if status == 'queued':
            task.controls(spec['task'])
    return binary


def run(args):
    if args.results:
        if args.again or args.execute or args.confirm_no_overage:
            raise ValueError('results is read-only')
        path = access.state() / 'benchmarks/latest.md'
        if not path.exists():
            return dict(summary='No saved role benchmark yet.')
        return dict(summary=access.read_regular(path, 32768).decode().split('\n\n')[0])
    snapshot = native.defaults(RUNTIME.get('claudeEnabled'), RUNTIME.get('panes'))
    with bench.exclusive(), closing(bench.ledger()) as db, redirect_stdout(io.StringIO()):
        rows = plan(db, snapshot, args.again)
        info = describe(snapshot, rows)
        if args.execute is None and not args.confirm_no_overage:
            return info
        if not args.confirm_no_overage or args.execute != info['digest']:
            raise ValueError('review the exact current plan and confirm no overage')
        # Complete local grading before consulting provider gates. A stored
        # Claude answer needs neither a live login nor a second CLI launch.
        for key, spec, status, _ in rows:
            if status == 'submitted':
                task.controls(spec['task'])
                bench.run(db, [(key, spec)], 0)
                info = save(db, snapshot)
        if any(status in ('running', 'interrupted') for _, _, status, _ in rows):
            raise RuntimeError('unresolved claim; no retry')
        binary = preflight(db, rows)
        for key, spec, status, _ in rows:
            if status != 'queued':
                continue
            try:
                bench.run(db, [(key, spec)], 1, guarded_cli=binary)
            finally:
                info = save(db, snapshot)
            metrics = json.loads(db.execute('SELECT metrics FROM trials WHERE id=?', (key,)).fetchone()[0])
            if any(window.get('percent', 0) >= 75 for window in metrics.get('windows', {}).values()):
                info['summary'] += '\nStopped at a reported quota threshold. Review capacity before continuing.'
                break
        return info
