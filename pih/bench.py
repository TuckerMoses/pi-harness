"""Paired, resumable trials. The host Pi has no tools; only the judge runs submitted code."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
import time

from profiles import RUNTIME, PROFILES, command, subscription
import task


def plan(profiles, repeats, name=task.DEFAULT):
    if not 1 <= repeats <= 20:
        raise ValueError('repeats must be in [1,20]')
    if len({json.dumps(p, sort_keys=True) for p in profiles}) != len(profiles):
        raise ValueError('duplicate configurations')
    for i in range(repeats):
        for profile in profiles[::1 if i % 2 == 0 else -1]:
            spec = dict(profile=profile, repetition=i, task=name, protocol='one-shot-bash',
                        revision=task.TASKS[name]['revision'], runtime=os.environ['PIH_RUNTIME'],
                        implementation=str(Path(__file__).parent))
            data = json.dumps(spec, sort_keys=True)
            yield hashlib.sha256(data.encode()).hexdigest()[:20], spec


def extract(stdout, model):
    turns = []
    settled = False
    for line in stdout.split(b'\n'):
        if not line:
            continue
        event = json.loads(line)
        if event['type'] in ('tool_execution_start', 'auto_retry_start', 'compaction_start'):
            raise RuntimeError('unexpected extra work in single-turn run')
        if event['type'] == 'message_end' and event['message']['role'] == 'assistant':
            turns.append(event['message'])
        if event['type'] == 'agent_settled':
            settled = not event['aborted']
    if not settled or len(turns) != 1 or turns[0]['stopReason'] != 'stop':
        raise RuntimeError('incomplete response; review before retry')
    msg = turns[0]
    if msg['provider'] + '/' + msg['model'] != model:
        raise RuntimeError('provider or model changed')
    answer = ''.join(c['text'] for c in msg['content'] if c['type'] == 'text').strip()
    block = re.fullmatch(r'```(?:sh|bash)?\n(.*?)\n```', answer, flags=re.S)
    program = block[1] if block else answer
    usage = {k: msg['usage'].get(k) for k in ('input', 'output', 'cacheRead', 'cacheWrite', 'totalTokens')}
    return program.encode(), usage


def infer(profile, name):
    if any(PROFILES['packages'][k]['kind'] != 'prompt' for k in profile['packages']):
        raise ValueError('this trial accepts prompt interventions only; no host-side extension tools')
    # Drop provider overrides, auth environment variables and all parent agent IDs.
    env = dict(HOME=str(Path.home()), PATH=RUNTIME['tools'], PI_OFFLINE='1', LANG='C.UTF-8')
    with TemporaryDirectory() as tmp:
        subscription(profile, tmp, env)
        cmd = command({**profile, 'tools': []})
        cmd += ['--no-context-files', '--no-session', '--mode', 'json', '--', task.prompt(name)]
        started = time.monotonic()
        proc = subprocess.run(cmd, cwd=tmp, env=env, stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=150)
        elapsed = round(time.monotonic() - started, 2)
    if proc.returncode:
        raise RuntimeError('Pi failed; not retrying or changing provider')
    program, usage = extract(proc.stdout, profile['model'])
    return program, dict(seconds=elapsed, bytes=len(program), usage=usage)


def ledger():
    root = Path(os.environ.get('XDG_STATE_HOME', Path.home() / '.local/state')) / 'pi-harness'
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    db = sqlite3.connect(root / 'trials.sqlite')
    db.execute('CREATE TABLE IF NOT EXISTS trials(id TEXT PRIMARY KEY, spec TEXT, status TEXT, '
               'started INTEGER, metrics TEXT, program BLOB)')
    return db


def report(db):
    # Never export submitted programs, host paths, provider headers or transcripts.
    rows = []
    for key, raw, status, started, metrics in db.execute(
            'SELECT id,spec,status,started,metrics FROM trials ORDER BY started,id'):
        spec = json.loads(raw)
        profile = spec['profile']
        rows.append(dict(id=key, started=started, status=status, task=spec['task'],
                         revision=spec['revision'], protocol=spec['protocol'],
                         role=profile['role'], model=profile['model'], effort=profile['effort'],
                         packages=profile['packages'], repetition=spec['repetition'],
                         metrics=json.loads(metrics) if metrics else None))
    return rows


def run(db, trials, budget):
    # Claim BEFORE inference. An interrupted request is deliberately not retried:
    # after a crash we cannot know whether the provider already charged for it.
    for trial_id, spec in trials:
        profile = spec['profile']
        if not profile['model'].startswith('openai/'):
            print(trial_id, 'paused: unverified provider usage/billing')
            continue
        if profile['role'] != 'engineer':
            raise ValueError('one-shot fixture is for the engineer role')
        row = db.execute('SELECT status,metrics,program FROM trials WHERE id=?', (trial_id,)).fetchone()
        if row and row[0] != 'submitted':
            print(trial_id, row[0], row[1] or '')
            if row[0] in ('running', 'interrupted'):
                raise RuntimeError('unresolved inference claim; review before continuing')
            continue
        if not row:
            if not budget:
                print(trial_id, 'queued')
                continue
            with db:
                db.execute('INSERT INTO trials VALUES (?,?,?, ?,NULL,NULL)',
                           (trial_id, json.dumps(spec), 'running', int(time.time())))
            budget -= 1
            try:
                program, metrics = infer(profile, spec['task'])
            except BaseException:
                with db:
                    db.execute("UPDATE trials SET status='interrupted' WHERE id=?", (trial_id,))
                raise
            with db:
                db.execute("UPDATE trials SET status='submitted',metrics=?,program=? WHERE id=?",
                           (json.dumps(metrics), program, trial_id))
        else:
            metrics, program = json.loads(row[1]), row[2]
        status = 'pass' if task.grade(task.compute(program, spec['task']), spec['task']) else 'fail'
        with db:
            db.execute('UPDATE trials SET status=? WHERE id=?', (status, trial_id))
        print(trial_id, profile['model'], profile['packages'], status, json.dumps(metrics), flush=True)


def run_trials(trials, budget):
    if not 1 <= budget <= 4:
        raise ValueError('choose an explicit batch of 1 to 4 requests')
    trials = list(trials)
    for name in sorted({spec['task'] for _, spec in trials}):
        print(task.controls(name), flush=True)
    with closing(ledger()) as db:
        run(db, trials, budget)
