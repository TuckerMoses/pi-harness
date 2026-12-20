"""Explicit single-turn Fable calibration. A login check is not a billing cap."""
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

import bench
import cc_guard
from cc_guard import MODEL
import task

TASKS = set(task.MANAGER) | {task.CHANGELOG, task.TESTER}


def environment():
    return {**bench.clean_env(), 'CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC': '1',
            'CLAUDE_CODE_SKIP_PROMPT_HISTORY': '1', 'DISABLE_AUTOUPDATER': '1',
            'CLAUDE_CODE_DISABLE_AUTO_MEMORY': '1', 'ENABLE_CLAUDEAI_MCP_SERVERS': '0',
            'DISABLE_AUTO_COMPACT': '1', 'CLAUDE_CODE_MAX_RETRIES': '0'}


def account(status):
    if not (status.get('loggedIn') is True and status.get('authMethod') == 'claude.ai'
            and status.get('apiProvider') == 'firstParty' and status.get('subscriptionType') in ('max', 'ultra')
            and not status.get('apiKeySource')):
        raise ValueError('requires a first-party Claude.ai Max/Ultra login without API keys')


def preflight():
    binary = Path.home() / '.local/bin/claude'
    if not binary.is_file() or not os.access(binary, os.X_OK):
        raise ValueError('expected a local Claude Code executable')
    binary = binary.resolve()
    with TemporaryDirectory() as tmp:
        def query(*args):
            proc = subprocess.run([binary, *args], env=environment(), cwd=tmp, capture_output=True,
                                  stdin=subprocess.DEVNULL, timeout=20)
            if proc.returncode:
                raise ValueError('Claude CLI preflight failed')
            return proc.stdout
        version = query('--version').decode().split()[0]
        if not re.fullmatch(r'\d+\.\d+\.\d+', version) or tuple(map(int, version.split('.'))) < (2, 1, 321):
            raise ValueError('Fable 5.2 requires Claude Code 2.1.321 or later')
        account(json.loads(query('auth', 'status', '--json')))
    return binary, version


# Sample before the old deadline. Only new, substantive content deltas can
# extend the SAME turn. No reprieve for startup, keepalives or hung shutdown.
DEADLINES = (120, 150, 180, 210, 240, 270, 300)


def progress(path, stdout):
    if path is not None:
        return json.loads(path.read_text()) if path.is_file() else {'windows': {}}
    receipt = {'windows': {}, 'launched': True}
    # TimeoutExpired.output is cumulative and may end mid-record.
    for line in (stdout or b'').split(b'\n')[:-1]:
        if line:
            cc_guard.inspect(json.loads(line), receipt)
    return receipt


def invoke(cmd, cwd, env, data=None, path=None):
    with subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, start_new_session=True) as proc:
        try:
            start = time.monotonic()
            previous = 0
            for i, deadline in enumerate(DEADLINES):
                try:
                    stdout, stderr = proc.communicate(data if not i else None,
                                                      timeout=max(0, start + deadline - time.monotonic()))
                    break
                except subprocess.TimeoutExpired as exc:
                    receipt = progress(path, exc.output)
                    count = receipt.get('deltas', 0)
                    # The SDK can emit an assistant record per block, before message_stop.
                    terminal = receipt.get('completed') or receipt.get('ended_response')
                    if i and (deadline == DEADLINES[-1] or count <= previous or terminal):
                        reason = 'hard_limit' if deadline == DEADLINES[-1] else 'finalization' if terminal else 'no_progress'
                        error = subprocess.TimeoutExpired('Claude trial', deadline)
                        error.receipt = dict(receipt, timeout_reason=reason, deadline=deadline)
                        raise error from None
                    previous = count
        except BaseException:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            raise
        if proc.returncode:
            category = bench.error_category(stderr.decode(errors='replace'))
            if b'Claude Code initialized unexpected session' in stderr:
                category = 'initialization_mismatch'
            raise RuntimeError(f'Claude trial failed ({category}); no retry')
        return stdout


def stock(binary, profile, name):
    with TemporaryDirectory() as tmp:
        cmd = [binary, '-p', '--output-format', 'stream-json', '--verbose', '--include-partial-messages',
               '--safe-mode', '--no-chrome',
               '--tools', '', '--strict-mcp-config', '--setting-sources', '', '--no-session-persistence',
               '--model', MODEL, '--effort', 'high', '--max-turns', '1']
        stdout = invoke(cmd, tmp, environment(), task.prompt(name).encode())
    receipt = {'windows': {}}
    for line in stdout.splitlines():
        event = json.loads(line)
        cc_guard.inspect(event, receipt)
        if event.get('type') == 'result':
            answer = bench.submission(event['result'].strip(), name in task.OUTPUTS)
    if not receipt.get('completed'):
        raise RuntimeError('missing Claude result')
    return answer, receipt


def bridge(binary, profile, name):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        agent, work, scratch = (root / s for s in ('agent', 'work', 'cc'))
        for directory in (agent, work, scratch):
            directory.mkdir(mode=0o700)
        guard = root / 'claude'
        guard.write_text(f'#!{sys.executable} -I\n' + Path(cc_guard.__file__).read_text())
        guard.chmod(0o700)
        (root / 'launch.json').write_text(json.dumps([str(binary), environment()]))
        (agent / 'claude-bridge.json').write_text(json.dumps({'provider': {
            'pathToClaudeCodeExecutable': str(guard), 'strictMcpConfig': True, 'autoMemoryEnabled': False,
            'forceTwoHundredK': [MODEL], 'longContextExtraUsage': False}}))
        # Pi and the extension see only scratch storage. Only the guarded CLI uses its normal account.
        env = dict(bench.clean_env(), HOME=tmp, PI_CODING_AGENT_DIR=str(agent), CLAUDE_CONFIG_DIR=str(scratch))
        cmd = bench.one_shot_command(profile, work, task.prompt(name))
        path = root / 'receipt.json'
        try:
            stdout = invoke(cmd, work, env, path=path)
            answer, pi_usage = bench.extract(stdout, profile['model'], script=name in task.OUTPUTS)
            receipt = json.loads(path.read_text())
            if not receipt.get('completed'):
                raise RuntimeError('missing bridge completion receipt')
        except BaseException as exc:
            if path.is_file() and not hasattr(exc, 'receipt'):
                try:
                    exc.receipt = json.loads(path.read_text())
                except (OSError, ValueError):
                    pass
            raise
        receipt['pi_usage'] = pi_usage  # Same request. Do not add to Claude's token counts.
        return answer, receipt


def finish(db, key, name, answer, metrics):
    passed = task.grade(task.compute(answer, name), name, metrics)
    status = 'pass' if passed else 'fail'
    with db:
        db.execute('UPDATE trials SET status=?,metrics=? WHERE id=?', (status, json.dumps(metrics), key))
    print(key, name, status, json.dumps(metrics), flush=True)


def calibration(db, profile, name, engine, requalify=None):
    if (name not in TASKS or engine not in ('stock', 'bridge') or profile['model'] != 'claude-bridge/' + MODEL
            or profile['packages'] or profile['effort'] != 'high' or profile['role'] != task.role(name)):
        raise ValueError('requires a supported Fable 5.2 high trial, no extensions')
    _, spec = next(bench.plan([profile], 1, name))
    stock_cli = engine == 'stock'
    suffix = 'document' if name in task.MANAGER else 'changelog'
    spec.update(protocol=('claude-code-' if stock_cli else 'pi-bridge-') + suffix,
                profile=dict(profile, tools=[], children=[]))
    if stock_cli:
        spec['profile'].update(model='claude-code/' + MODEL, prompt='')
    if requalify:
        # One distinct, explicitly requested measurement after the legacy fixed
        # deadline. Never retry an unresolved, completed or progress-aware run.
        row = db.execute('SELECT spec,metrics FROM trials WHERE id=? AND status=\'reviewed\'', (requalify,)).fetchone()
        previous, metrics = (json.loads(v or '{}') for v in row) if row else ({}, {})
        if (stock_cli or name != task.TESTER or metrics.get('failure') != 'TimeoutExpired'
                or 'deadlines_seconds' in previous or any(previous.get(k) != spec[k]
                    for k in ('task', 'revision', 'profile', 'protocol'))):
            raise ValueError('expected a reviewed fixed-deadline bridge Tester timeout with matching task and profile')
        spec.update(protocol=spec['protocol'] + '-progress-v1', requalifies=requalify)
    for previous_id, raw, status in db.execute('SELECT id,spec,status FROM trials'):
        previous = json.loads(raw)
        if previous.get('task') == name and previous.get('protocol') == spec['protocol']:
            if status == 'submitted' and spec['revision'] == previous['revision']:
                print(task.controls(name), flush=True)
                program, raw_metrics = db.execute('SELECT program,metrics FROM trials WHERE id=?', (previous_id,)).fetchone()
                return finish(db, previous_id, name, program, json.loads(raw_metrics))
            raise ValueError('this calibration arm was already attempted; see pih report')
    for provider in ('claude-code', 'claude-bridge'):
        bench.check_breaker(db, provider + '/' + MODEL)
    print(task.controls(name), flush=True)
    binary, spec['cli_version'] = preflight()
    spec['deadlines_seconds'] = DEADLINES
    key = bench.trial_key(spec)
    with db:
        db.execute('INSERT INTO trials VALUES (?,?,?, ?,NULL,NULL)',
                   (key, json.dumps(spec), 'running', int(time.time())))
    try:
        started = time.monotonic()
        answer, metrics = (stock if stock_cli else bridge)(binary, profile, name)
        metrics.update(seconds=round(time.monotonic() - started, 2), bytes=len(answer))
    except BaseException as exc:
        failed = dict(getattr(exc, 'receipt', {}), failure=type(exc).__name__, seconds=round(time.monotonic() - started, 2))
        with db:
            db.execute("UPDATE trials SET status='interrupted',metrics=? WHERE id=?", (json.dumps(failed), key))
        raise
    with db:
        db.execute("UPDATE trials SET status='submitted',metrics=?,program=? WHERE id=?",
                   (json.dumps(metrics), answer, key))
    finish(db, key, name, answer, metrics)
