"""Paired, resumable trials. The host Pi has no tools; only the judge runs submitted code."""
from contextlib import closing, contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
import time

from access import check_breaker, clean_env, state
from profiles import PROFILES, command, subscription
import task
import visual


def trial_key(spec):
    return hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest()[:20]


def plan(profiles, repeats, name=task.DEFAULT, frames=None):
    if not 1 <= repeats <= 20:
        raise ValueError('repeats must be in [1,20]')
    if len({json.dumps(p, sort_keys=True) for p in profiles}) != len(profiles):
        raise ValueError('duplicate configurations')
    if any(p['role'] != task.role(name) for p in profiles):
        raise ValueError('task requires ' + task.role(name))
    if (name in visual.CASES) != (frames is not None):
        raise ValueError('replay task and frames must be paired')
    protocol = ('shopping-replay' if frames is not None else
                'manager-document' if name in task.MANAGER else
                'mcp-review' if name in task.REVIEWS else
                'one-shot-json' if name in task.FIXTURES else
                'one-shot-pytest' if name == task.TESTER else 'one-shot-bash')
    for i in range(repeats):
        for profile in profiles[::1 if i % 2 == 0 else -1]:
            spec = dict(profile=profile, repetition=i, task=name, protocol=protocol,
                        revision=visual.revision(frames) if frames is not None else task.TASKS[name]['revision'],
                        runtime=os.environ['PI_HARNESS_RUNTIME'],
                        implementation=str(Path(__file__).parent))
            yield trial_key(spec), spec


def error_category(message):
    # Persist a category, not raw error text, HTTP bodies, headers or account details.
    if not isinstance(message, str):
        return 'unclassified'
    for category, pattern in [
        ('quota_or_limit', r'\b429\b|rate.limit|quota|credits|usage limit|overage'),
        ('authentication', r'\b40[13]\b|unauthorized|forbidden|authentication|sign.in|'
                           r'invalid (api key|credentials)|permission denied|access denied'),
        ('transport', r'connection|network|timeout|timed out|fetch failed'),
        ('unclassified', r'\b5\d\d\b|temporar|overloaded|try again|service unavailable|\baccess\b|\bpermissions?\b'),
        # This is the only category that lets a different model keep spending.
        # A 404/model_not_found can also mean missing account permissions. Accept
        # only a standalone, positive statement of unsupported-model status.
        ('unsupported_model', r'\A\s*(?:unsupported_model|model_not_supported|'
                              r'(?:the )?model(?: [`"\']?[\w./-]+[`"\']?)? (?:is )?not supported'
                              r'(?: by this account)?)\.?\s*\Z'),
        ('bad_request', r'\b400\b|invalid.request|unsupported'),
    ]:
        if re.search(pattern, message, re.I):
            return category
    return 'unclassified'


def submission(answer, script):
    block = re.fullmatch(r'```(?:sh|bash)?\n(.*?)\n```', answer, flags=re.S)
    return (block[1] if script and block else answer).encode()


def _reported_usage(msg):
    usage = msg.get('usage')
    counts = {}
    for key in ('input', 'output', 'cacheRead', 'cacheWrite', 'totalTokens'):
        value = usage.get(key) if isinstance(usage, dict) else None
        counts[key] = value if type(value) is int and value >= 0 else None
    return counts


def _failure_metrics(reason, msg):
    # On an error Pi may supply an all-zero placeholder before receiving any usage.
    counts = {k: v for k, v in _reported_usage(msg).items() if v is not None}
    metrics = dict(failure=reason)
    if any(counts.values()):
        metrics['usage'] = counts
    return metrics


class _IncompleteResponse(RuntimeError):
    def __init__(self, reason, msg, *, process_failed=False):
        super().__init__(f'Pi failed ({reason}); not retrying or changing provider' if process_failed else
                         f'incomplete response ({reason}); review before retry')
        self.metrics = _failure_metrics(reason, msg)


def _single_turn(stdout, model):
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
    if len(turns) != 1:
        category = 'unclassified' if turns else 'no_assistant_response'
        raise RuntimeError(f'incomplete response ({category}); review before retry')
    msg = turns[0]
    if f"{msg.get('provider')}/{msg.get('model')}" != model:
        raise RuntimeError('provider or model changed')
    return msg, settled


def _failed_turn(stdout, model, *, timed_out=False):
    # A timeout can split the following event. Preserve complete records,
    # including a valid final event without a newline. Never skip interior errors.
    stdout = stdout or b''
    if timed_out and not stdout.endswith(b'\n'):
        prefix, _, tail = stdout.rpartition(b'\n')
        try:
            json.loads(tail)
        except (ValueError, RecursionError):
            stdout = prefix
    try:
        msg, _ = _single_turn(stdout, model)
        return msg
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError, RuntimeError):
        return {}


def extract(stdout, model, script=True):
    msg, settled = _single_turn(stdout, model)
    reason = msg.get('stopReason')
    if not settled or reason != 'stop':
        category = reason if reason in ('length', 'incomplete', 'aborted') else error_category(msg.get('errorMessage'))
        raise _IncompleteResponse(category, msg)
    answer = ''.join(c['text'] for c in msg['content'] if c['type'] == 'text').strip()
    return submission(answer, script), _reported_usage(msg)


def isolated_command(profile, tmp):
    # Project settings only take effect with trust. Approve this empty private
    # directory, never the launcher's cwd or a checkout containing task files.
    root = Path(tmp)
    if any(root.iterdir()):
        raise ValueError('one-shot workspace must be empty')
    (root / '.pi').mkdir(mode=0o700)
    (root / '.pi/settings.json').write_text(json.dumps({
        'retry': {'enabled': False, 'maxRetries': 0, 'provider': {'maxRetries': 0}},
        'compaction': {'enabled': False}, 'cacheWarming': 'off', 'enableAnalytics': False,
    }))
    cmd = command({**profile, 'tools': []})
    cmd[cmd.index('--no-approve')] = '--approve'
    return cmd + ['--no-context-files', '--no-session']


def one_shot_command(profile, tmp, prompt):
    return isolated_command(profile, tmp) + ['--mode', 'json', '--', prompt]


def infer(profile, name, frames=None):
    if any(PROFILES['packages'][k]['kind'] != 'prompt' for k in profile['packages']):
        raise ValueError('this trial accepts prompt interventions only; no host-side extension tools')
    # Drop provider overrides, auth environment variables and all parent agent IDs.
    env = clean_env()
    with TemporaryDirectory() as tmp:
        subscription(profile, tmp, env)
        if frames is None:
            cmd = one_shot_command(profile, tmp, task.prompt(name))
        else:
            cmd = isolated_command(profile, tmp) + ['--mode', 'json', '--']
            for i, png in enumerate(frames):
                path = Path(tmp) / f'frame-{i + 1}.png'
                path.write_bytes(png)
                cmd.append('@' + path.name)
            cmd.append(visual.PROMPT)
        started = time.monotonic()
        try:
            proc = subprocess.run(cmd, cwd=tmp, env=env, stdin=subprocess.DEVNULL,
                                  capture_output=True, timeout=150)
        except subprocess.TimeoutExpired as exc:
            exc.metrics = _failure_metrics('TimeoutExpired', _failed_turn(exc.output, profile['model'], timed_out=True))
            raise
        elapsed = round(time.monotonic() - started, 2)
    if proc.returncode:
        category = error_category(proc.stderr.decode(errors='replace'))
        raise _IncompleteResponse(category, _failed_turn(proc.stdout, profile['model']), process_failed=True)
    program, usage = extract(proc.stdout, profile['model'], name in task.OUTPUTS)
    return program, dict(seconds=elapsed, bytes=len(program), usage=usage)


@contextmanager
def exclusive():
    with (state() / 'runner.lock').open('a') as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError('another benchmark runner is active') from None
        yield


def ledger():
    db = sqlite3.connect(state() / 'trials.sqlite')
    db.execute('CREATE TABLE IF NOT EXISTS trials(id TEXT PRIMARY KEY, spec TEXT, status TEXT, '
               'started INTEGER, metrics TEXT, program BLOB)')
    return db


def report(db):
    # Never export submitted programs, host paths, provider headers or transcripts.
    rows = []
    for key, raw, status, started, metrics, response in db.execute(
            'SELECT id,spec,status,started,metrics,CASE WHEN length(program)<=4096 THEN program END '
            'FROM trials ORDER BY started,id'):
        spec = json.loads(raw)
        profile = spec['profile']
        measured = json.loads(metrics) if metrics else None
        if measured and spec['task'] in task.REVIEWS and response is not None:
            measured.setdefault('checklist', task.review_metrics(response, spec['task']))
        rows.append(dict(id=key, started=started, status=status, task=spec['task'],
                         revision=spec['revision'], protocol=spec['protocol'],
                         role=profile['role'], model=profile['model'], effort=profile['effort'],
                         packages=profile['packages'], repetition=spec['repetition'],
                         metrics=measured))
    return rows


def summary(db):
    rows = report(db)
    groups = {}
    for row in rows:
        fields = {k: row[k] for k in ('role', 'model', 'effort', 'packages', 'protocol')}
        totals = groups.setdefault(json.dumps(fields), dict(**fields, attempts=0, passed=0, failed=0,
            unresolved=0, missing_usage=0, reported_tokens=0, pi_seconds=0, calls=0))
        totals['attempts'] += 1
        status = row['status']
        totals[{'pass': 'passed', 'fail': 'failed'}.get(status, 'unresolved')] += 1
        metrics = row['metrics'] or {}
        count = metrics.get('usage', {}).get('totalTokens')
        if count is None:
            totals['missing_usage'] += 1
        totals['reported_tokens'] += count or 0
        totals['pi_seconds'] = round(totals['pi_seconds'] + metrics.get('seconds', 0), 2)
        totals['calls'] += metrics.get('calls', 0)
        # Only protocols with individual provider receipts can report request hits.
        for receipt in metrics.get('receipts', []):
            if not all(isinstance(receipt.get(k), int) for k in ('input', 'cacheRead', 'cacheWrite')):
                continue
            cache = totals.setdefault('cache', dict(requests=0, hits=0, read=0, input=0, write=0))
            cache['requests'] += 1
            cache['hits'] += int(receipt['cacheRead'] > 0)
            cache['read'] += receipt['cacheRead']
            cache['input'] += receipt['input']
            cache['write'] += receipt['cacheWrite']
            prompt = cache['read'] + cache['input'] + cache['write']
            cache['read_fraction'] = round(cache['read'] / prompt, 4) if prompt else None
    return dict(scope='Recorded benchmark trials only. Not account-wide usage or cost.',
                attempts=len(rows), reported_tokens=sum(g['reported_tokens'] for g in groups.values()),
                missing_usage=sum(g['missing_usage'] for g in groups.values()), groups=list(groups.values()))


def crosscheck(db, tester_id, candidate_ids):
    """Re-evaluate saved engineer programs with an independent, qualified suite."""
    def load(key, expected):
        row = db.execute('SELECT spec,program,status FROM trials WHERE id=?', (key,)).fetchone()
        if not row or row[2] not in ('pass', 'fail') or not row[1]:
            raise ValueError('expected a completed trial with a saved submission')
        spec = json.loads(row[0])
        if spec['task'] != expected or spec['revision'] != task.TASKS[expected]['revision']:
            raise ValueError('incompatible task or revision for ' + key)
        return row[1]
    tests = load(tester_id, task.TESTER)
    if not task.grade(tests, task.TESTER):
        raise ValueError('suite did not pass reference and mutation controls')
    rows = []
    for key in candidate_ids:
        code = task.compute(load(key, task.CHANGELOG), task.CHANGELOG)
        rows.append(dict(tester=tester_id, engineer=key, upstream=task.grade(code, task.CHANGELOG),
                         independent=task.pytest_result(code, task.CHANGELOG, tests) == 0,
                         subject_only_patch=task.marker_probe(code, False),
                         body_major=task.marker_probe(code, True)))
    return rows


def acknowledge(db, trial_id):
    # Mark the attempt reviewed, never eligible for re-execution.
    with db:
        changed = db.execute("UPDATE trials SET status='reviewed' WHERE id=? "
                             "AND status IN ('interrupted','running')", (trial_id,))
        if not changed.rowcount:
            raise ValueError('expected the ID of an unresolved claim')


def run(db, trials, budget, replay=None, *, guarded_cli=None):
    # Claim BEFORE inference. An interrupted request is deliberately not retried:
    # after a crash we cannot know whether the provider already charged for it.
    for trial_id, spec in trials:
        profile = spec['profile']
        claude = guarded_cli and profile['model'].startswith('claude-bridge/')
        if profile['role'] != task.role(spec['task']):
            raise ValueError('trial role mismatch')
        if spec['task'] in visual.CASES:
            if not replay or visual.revision(replay[spec['task']]) != spec['revision'] or profile['packages']:
                raise ValueError('replay mismatch or unexpected package')
        row = db.execute('SELECT status,metrics,program FROM trials WHERE id=?', (trial_id,)).fetchone()
        if row and row[0] != 'submitted':
            print(trial_id, row[0], row[1] or '')
            if row[0] in ('running', 'interrupted'):
                raise RuntimeError('unresolved inference claim; review before continuing')
            continue
        if not row:
            if not claude and not profile['model'].startswith('openai/'):
                print(trial_id, 'paused: unverified provider usage/billing')
                continue
            if not budget:
                print(trial_id, 'queued')
                continue
            check_breaker(db, profile['model'])
            with db:
                db.execute('INSERT INTO trials VALUES (?,?,?, ?,NULL,NULL)',
                           (trial_id, json.dumps(spec), 'running', int(time.time())))
            budget -= 1
            try:
                if claude:
                    import fable
                    started = time.monotonic()
                    program, metrics = fable.bridge(guarded_cli, profile, spec['task'])
                    metrics.update(seconds=round(time.monotonic() - started, 2), bytes=len(program))
                elif spec['task'] in task.REVIEWS:
                    import evidence
                    program, metrics = evidence.infer(profile, spec['task'])
                elif spec['task'] in visual.CASES:
                    program, metrics = infer(profile, spec['task'], replay[spec['task']])
                else:
                    program, metrics = infer(profile, spec['task'])
            except BaseException as exc:
                kind = re.search(r'^(?:incomplete response|Pi failed) \(([a-z_]+)\)', str(exc))
                failed = dict(getattr(exc, 'receipt', {}), failure=kind[1] if kind else type(exc).__name__)
                info = json.dumps(getattr(exc, 'metrics', failed))
                with db:
                    db.execute("UPDATE trials SET status='interrupted',metrics=? WHERE id=?", (info, trial_id))
                raise
            with db:
                db.execute("UPDATE trials SET status='submitted',metrics=?,program=? WHERE id=?",
                           (json.dumps(metrics), program, trial_id))
        else:
            metrics, program = json.loads(row[1]), row[2]
        if spec['task'] in visual.CASES:
            passed = visual.grade(program, spec['task'], metrics)
        else:
            passed = task.grade(task.compute(program, spec['task']), spec['task'], metrics)
        status = 'pass' if passed else 'fail'
        with db:
            db.execute('UPDATE trials SET status=?,metrics=? WHERE id=?', (status, json.dumps(metrics), trial_id))
        print(trial_id, profile['model'], profile['packages'], status, json.dumps(metrics), flush=True)


def blocked_models(profiles):
    return sorted({p['model'] for p in profiles if not p['model'].startswith('openai/')})


def run_trials(trials, budget, replay=None):
    if not 1 <= budget <= 4:
        raise ValueError('choose an explicit batch of 1 to 4 requests')
    trials = list(trials)
    blocked = blocked_models(spec['profile'] for _, spec in trials)
    if blocked:
        raise ValueError('entire batch paused: unverified subscription/usage for ' + ', '.join(blocked))
    if any(spec['task'] in task.REVIEWS for _, spec in trials):
        if budget != 1:
            raise ValueError('review pilot: one new two-turn trial per invocation')
        import evidence
        print(evidence.check(), flush=True)
    for name in sorted({spec['task'] for _, spec in trials}):
        if name not in visual.CASES:
            print(task.controls(name), flush=True)
    with exclusive(), closing(ledger()) as db:
        # Check even arms outside the budget before spending on their comparator.
        # Saved answers can still be graded offline during a provider pause.
        models, saved = set(), []
        for key, spec in trials:
            row = db.execute('SELECT status FROM trials WHERE id=?', (key,)).fetchone()
            if not row or row[0] in ('running', 'interrupted'):
                models.add(spec['profile']['model'])
            elif row[0] == 'submitted':
                saved.append((key, spec))
        try:
            for model in sorted(models):
                check_breaker(db, model)
        except RuntimeError:
            run(db, saved, 0, replay)
            raise
        run(db, trials, budget, replay)
