"""Single-turn adapter for the pinned bridge's stream-json child. Not a general Claude launcher."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time
from uuid import UUID

MODEL = 'claude-fable-5-2'


def guarded(argv, model=MODEL, effort='high'):
    parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False, exit_on_error=False)
    for key, value in [('input-format', 'stream-json'), ('output-format', 'stream-json'), ('model', model),
                       ('effort', effort), ('tools', ''), ('setting-sources', 'user'),
                       ('permission-mode', 'bypassPermissions'), ('thinking-display', 'summarized')]:
        parser.add_argument('--' + key, choices=[value], required=True)
    for key in ('verbose', 'strict-mcp-config', 'include-partial-messages', 'replay-user-messages'):
        parser.add_argument('--' + key, action='store_true', required=True)
    parser.add_argument('--session-id', required=True, type=UUID)
    parser.add_argument('--settings', required=True)
    fresh = parser.parse_args(argv).session_id
    if fresh.version != 4:
        raise ValueError('expected a fresh bridge UUID')
    # Preserve the bridge's new session ID, never resume. Drop settings and bypass permissions.
    return ['-p', '--input-format', 'stream-json', '--output-format', 'stream-json', '--verbose',
            '--include-partial-messages', '--replay-user-messages', '--thinking-display', 'summarized',
            '--model', model, '--effort', effort, '--safe-mode', '--setting-sources', '', '--tools', '',
            '--strict-mcp-config', '--no-chrome', '--session-id', str(fresh), '--no-session-persistence', '--max-turns', '1']


def rates(info):
    data = {}
    windows = info.get('unifiedWindows') or {}
    for key in ('five_hour', 'seven_day', 'seven_day_fable'):
        raw = windows.get(key) or (info if info.get('rateLimitType') == key else {})
        used, reset = raw.get('utilization'), raw.get('resetsAt')
        if type(used) in (int, float) and 0 <= used <= 1:
            data[key] = {'percent': round(used * 100, 2), 'reset': reset if type(reset) is int else None}
    return data


def inspect(event, receipt, model=None):
    model = model or MODEL
    kind = event.get('type')
    if kind == 'system' and event.get('subtype') == 'init':
        if event.get('tools') or event.get('mcp_servers') or event.get('model') != model:
            raise RuntimeError('unexpected Claude tool surface or model')
        receipt['initialized'] = True
    if kind == 'stream_event':
        step = event.get('event', {})
        if step.get('type') == 'message_start':
            receipt['started_response'] = True
        if step.get('type') == 'content_block_delta':
            delta = step.get('delta', {})
            if delta.get('text') or delta.get('thinking'):
                receipt['deltas'] = receipt.get('deltas', 0) + 1
        if step.get('type') == 'message_stop':
            receipt['ended_response'] = True
    if kind == 'assistant':
        msg = event['message']
        if msg.get('model') != model or any(p['type'].endswith('tool_use') for p in msg['content']):
            raise RuntimeError('unexpected Claude assistant model or action')
        receipt['assistant_seen'] = True
    if kind == 'rate_limit_event':
        info = event['rate_limit_info']
        if info.get('isUsingOverage') or info.get('status') == 'rejected':
            raise RuntimeError('Claude subscription rejected or overage active; stop')
        receipt['windows'].update(rates(info))
    if kind == 'result':
        if (not receipt.get('initialized') or receipt.get('completed') or event.get('is_error') is not False
                or event.get('subtype') != 'success' or event.get('num_turns') != 1
                or set(event.get('modelUsage', {})) != {model}):
            raise RuntimeError('expected one successful Claude turn')
        tokens = event['usage']
        usage = {dest: tokens.get(src, 0) for dest, src in [('input', 'input_tokens'), ('output', 'output_tokens'),
                 ('cacheRead', 'cache_read_input_tokens'), ('cacheWrite', 'cache_creation_input_tokens')]}
        if not all(type(n) is int and n >= 0 for n in usage.values()):
            raise RuntimeError('unexpected usage')
        usage['totalTokens'] = sum(usage.values())
        receipt['usage'] = usage
        receipt['completed'] = True


def checkpoint(base, receipt):
    # The parent may kill the whole group at any point. Never persist CLI
    # messages, arguments, account identifiers, reasoning or partial answers.
    tmp = base / 'receipt.tmp'
    tmp.write_text(json.dumps(receipt))
    tmp.replace(base / 'receipt.json')


def main():
    base = Path(__file__).parent
    binary, env, model, effort = json.loads((base / 'launch.json').read_text())
    flags = guarded(sys.argv[1:], model, effort)
    # Even a second SDK spawn cannot launch a second Claude process for this trial.
    (base / 'claimed').touch(exist_ok=False)
    receipt = {'windows': {}, 'launched': True}
    with subprocess.Popen([binary, *flags], env=env, stdout=subprocess.PIPE) as proc:
        try:
            checkpoint(base, receipt)
            last = 0
            for line in proc.stdout:
                event = json.loads(line)
                inspect(event, receipt, model)
                now = time.monotonic()
                if (event['type'] in ('system', 'assistant', 'rate_limit_event', 'result') or now - last >= 1
                        or receipt.get('deltas') == 1
                        or (event.get('event') or {}).get('type') in ('message_start', 'message_stop')):
                    checkpoint(base, receipt)
                    last = now
                sys.stdout.buffer.write(line)
                sys.stdout.buffer.flush()
        finally:
            if proc.poll() is None:
                proc.terminate()
    return 0 if receipt.get('completed') else 1


if __name__ == '__main__':
    sys.exit(main())
