"""Advisory subscription readings only. No account access tokens or inference."""
import asyncio
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time

from access import read_regular, state


def window(raw, used, reset):
    if not isinstance(raw, dict):
        return None
    pct, until = raw.get(used), raw.get(reset)
    if (type(pct) not in (float, int) or not 0 <= pct <= 100
            or type(until) is not int or until < 0):
        return None
    return {'used_percent': pct, 'resets_at': until}


def claude_windows(raw):
    if not isinstance(raw, dict):
        raise ValueError('expected a rate_limits object')
    # No raw status line, unrelated fields, session IDs or paths are persisted.
    return {key: window(raw.get(key), 'used_percentage', 'resets_at')
            for key in ('five_hour', 'seven_day')}


def cached_reading(path):
    # A stale or hand-edited cache must not become a source of arbitrary report fields.
    try:
        raw = json.loads(read_regular(path, 8192))
    except (FileNotFoundError, ValueError, RecursionError):
        return {}
    if not isinstance(raw, dict) or type(raw.get('received')) is not int or not 0 <= raw['received'] <= sys.maxsize:
        return {}
    windows = raw.get('windows')
    if not isinstance(windows, dict):
        return {}
    return dict(received=raw['received'], windows={
        key: window(windows.get(key), 'used_percent', 'resets_at') for key in ('five_hour', 'seven_day')})


def policy():
    config = Path(os.environ.get('XDG_CONFIG_HOME', Path.home() / '.config')) / 'pi-harness/usage.json'
    if not config.exists():
        return None
    settings = json.loads(config.read_text())
    keys = ['notify', 'review', 'pause', 'ceiling']
    if (not isinstance(settings, dict) or any(type(settings.get(k)) is not int for k in keys)
            or not 0 < settings['notify'] < settings['review'] < settings['pause'] < settings['ceiling'] <= 100):
        raise ValueError('usage thresholds require 0 < notify < review < pause < ceiling <= 100')
    return {key: settings[key] for key in keys}


def assess(reading, thresholds, now):
    windows = reading.get('windows', {})
    values = [windows.get(k) for k in ('five_hour', 'seven_day')]
    if any(not w or w['resets_at'] <= now for w in values):
        return 'unknown_or_reset'
    if not 0 <= now - reading['received'] <= 300:
        return 'stale'
    if not thresholds:
        return 'no_policy'
    used = max(w['used_percent'] for w in values)
    for code in ('ceiling', 'pause', 'review', 'notify'):
        if used >= thresholds[code]:
            return code
    return 'below_notification_threshold'


def claude(capture=False):
    path = state() / 'claude-windows.json'
    if capture:
        if sys.stdin.isatty():
            raise ValueError('pipe only the two documented rate-limit windows as JSON')
        raw = sys.stdin.buffer.read(8193)
        if len(raw) > 8192:
            raise ValueError('unexpectedly large reading')
        reading = dict(received=int(time.time()), windows=claude_windows(json.loads(raw)))
        temp = path.with_suffix(f'.{os.getpid()}.tmp')
        temp.write_text(json.dumps(reading))
        temp.replace(path)
    else:
        reading = cached_reading(path)
    alert = assess(reading, policy(), time.time())
    return dict(source='Claude Code rate_limits (reported, not polled)', reading=reading, alert=alert,
                inference='paused: plan, overage and separate Fable allowance require independent checks')


def codex_windows(result):
    limits = result.get('rateLimits') or {}
    rows = []
    for key in ('primary', 'secondary'):
        raw = limits.get(key)
        record = window(raw, 'usedPercent', 'resetsAt')
        if record and type(raw.get('windowDurationMins')) is int:
            rows.append(dict(**record, minutes=raw['windowDurationMins']))
    if not rows:
        raise RuntimeError('Codex returned no readable rolling limits')
    return dict(source='Codex account/rateLimits/read; identity not matched to Pi',
                windows=rows, received=int(time.time()))


async def codex():
    # Official stdio app-server methods only, no session start or model prompt.
    # An operator explicitly requests the account read. Discard every other field.
    with TemporaryDirectory() as cwd:
        proc = await asyncio.create_subprocess_exec('codex', 'app-server', cwd=cwd,
            env=dict(HOME=str(Path.home()), PATH=os.environ['PATH']),
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        async def request(key, method, params):
            proc.stdin.write(json.dumps(dict(id=key, method=method, params=params)).encode() + b'\n')
            await proc.stdin.drain()
            while line := await proc.stdout.readline():
                msg = json.loads(line)
                if msg.get('id') == key:
                    if not isinstance(msg.get('result'), dict):
                        break
                    return msg['result']
            raise RuntimeError('Codex account limits unavailable')
        try:
            async with asyncio.timeout(15):
                await request(1, 'initialize', {'clientInfo': {'name': 'pi-bench', 'title': 'Pi benchmark runner', 'version': '0.1.0'}})
                proc.stdin.write(b'{"method":"initialized"}\n')
                return codex_windows(await request(2, 'account/rateLimits/read', {}))
        finally:
            proc.stdin.close()
            try:
                await asyncio.wait_for(proc.wait(), 3)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.communicate()


def report(args):
    if args == ['codex']:
        result = asyncio.run(codex())
    elif args in ([], ['claude'], ['capture-claude']):
        result = claude(args == ['capture-claude'])
    else:
        raise ValueError('limits accepts claude, capture-claude or codex')
    print(json.dumps(result, indent=2))
