"""Read-only native Pi MCP: scripted controls and a bounded two-turn reviewer."""
import asyncio
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread
import time

from bench import clean_env, error_category, isolated_command
from delegation import Probe
from profiles import RUNTIME, resolve, subscription
from task import isolate, prompt, review_source


TOOLS = ('list_directory', 'read_text_file')
NAMES = ['mcp__evidence__' + tool for tool in TOOLS]


def configure(profile, work, snapshot, agent):
    if profile['role'] not in ('reviewer', 'scout') or profile['packages']:
        raise ValueError('only an unextended Scout or Reviewer may inspect the fixture')
    if (agent / 'mcp.json').is_symlink() or (agent / 'mcp.json').exists():
        raise ValueError('ambient MCP configuration is not allowed')
    if not snapshot.is_dir() or snapshot.is_symlink() or any(
            p.is_symlink() or not p.is_file() for p in snapshot.iterdir()):
        raise ValueError('expected a flat snapshot of regular files')
    cmd = isolated_command(profile, work)
    cmd.remove('--no-mcp')
    cmd.remove('--no-tools')
    # Use a separate network and mount namespace for the server, not the model
    # transport. Only the pinned server closure and reviewed task data are mounted.
    args = isolate(RUNTIME['evidencePaths']) + [
        '--ro-bind', str(snapshot), '/evidence', '--chdir', '/evidence',
        '--', RUNTIME['evidenceServer'], '/evidence']
    config = {'autoEnableCodemode': False, 'mcpServers': {'evidence': {
        'command': args[0], 'args': args[1:], 'timeout': 8,
        'exposure': 'hidden', 'toolExposure': {tool: 'direct' for tool in TOOLS},
    }}}
    (work / '.pi/mcp.json').write_text(json.dumps(config))
    return [*cmd, '-e', 'builtin:mcp', '--tools', ','.join(NAMES)]


class TrialFailure(RuntimeError):
    def __init__(self, reason, metrics):
        super().__init__(f'evidence trial interrupted ({reason}); review before retry')
        self.metrics = {**metrics, 'failure': reason}


async def collect(cmd, env, work, model, metrics):
    proc = await asyncio.create_subprocess_exec(*cmd, cwd=work, env=env, stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, limit=2**20)
    answer, settled, read = None, False, False
    try:
        while line := await proc.stdout.readline():
            event = json.loads(line)
            kind = event['type']
            if kind in ('compaction_start', 'auto_retry_start'):
                raise TrialFailure('unexpected_extra_work', metrics)
            if kind == 'message_end' and event['message']['role'] == 'assistant':
                msg = event['message']
                metrics['turns'] += 1
                usage = msg.get('usage', {})
                for k in metrics['usage']:
                    metrics['usage'][k] += usage.get(k, 0)
                metrics['peak_tokens'] = max(metrics['peak_tokens'], usage.get('totalTokens', 0))
                if msg['provider'] + '/' + msg['model'] != model:
                    raise TrialFailure('model_changed', metrics)
                if msg['stopReason'] == 'stop':
                    answer = ''.join(p['text'] for p in msg['content'] if p['type'] == 'text').strip()
                elif msg['stopReason'] != 'toolUse':
                    raise TrialFailure(error_category(msg.get('errorMessage', '')), metrics)
                elif metrics['turns'] > 1:
                    raise TrialFailure('turn_limit', metrics)
            elif kind == 'tool_execution_start':
                metrics['calls'] += 1
                if (event['toolName'] != NAMES[1] or metrics['calls'] != 1 or
                        event['args'].get('path') != '/evidence/changelog_gen.py'):
                    raise TrialFailure('unexpected_call', metrics)
            elif kind == 'tool_execution_end':
                if event['isError']:
                    raise TrialFailure('evidence_unavailable', metrics)
                read = True
            elif kind == 'agent_settled':
                settled = not event['aborted']
        if await proc.wait() or not settled or answer is None:
            raise TrialFailure('unsettled', metrics)
        # An ungrounded guess is not a successful review, even if it matches.
        return answer.encode() if read and metrics['turns'] == 2 else b''
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.communicate()


def infer(profile, name, fixture=None):
    metrics = {'turns': 0, 'calls': 0, 'peak_tokens': 0,
               'usage': dict.fromkeys(('input', 'output', 'cacheRead', 'cacheWrite', 'totalTokens'), 0)}
    with TemporaryDirectory() as tmp:
        work, data = Path(tmp, 'work'), Path(tmp, 'data')
        work.mkdir()
        data.mkdir()
        (data / 'changelog_gen.py').write_bytes(review_source(name))
        env = clean_env()
        if fixture:
            env = fixture
            agent = Path(env['PI_CODING_AGENT_DIR'])
        else:
            agent = Path(env['HOME'], '.pi/agent')
            subscription(profile, tmp, env)
        cmd = configure(profile, work, data, agent) + ['--mode', 'json', '--', prompt(name)]
        started = time.monotonic()
        try:
            answer = asyncio.run(asyncio.wait_for(collect(cmd, env, work, profile['model'], metrics), 120))
        except TimeoutError:
            raise TrialFailure('timeout', metrics) from None
        metrics.update(seconds=round(time.monotonic() - started, 2), bytes=len(answer))
        return answer, metrics


class Reader(Probe):
    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        calls = [(NAMES[0], {'path': '/evidence'}), (NAMES[1], {'path': '/evidence/contract.txt'})]
        self.server.history.append(req)
        step = len(self.server.history) - 1
        if self.server.review:
            calls = [(NAMES[1], {'path': '/evidence/changelog_gen.py'})]
        self.respond(req, calls[step] if step < len(calls) else None, '[]')


def check():
    # This runs outside nix flake check: it needs user and network namespaces.
    with TemporaryDirectory() as tmp, ThreadingHTTPServer(('127.0.0.1', 0), Reader) as server:
        work, snapshot, agent = (Path(tmp, d) for d in ('work', 'data', 'agent'))
        for directory in (work, snapshot, agent):
            directory.mkdir()
        (snapshot / 'contract.txt').write_text('PRICE_UNIT_CENTS')
        (agent / 'AGENTS.md').write_text('NO_PROJECT_MARKER')
        (agent / 'models.json').write_text(json.dumps({'providers': {'fixture': {
            'api': 'openai-completions', 'apiKey': 'offline-fixture',
            'baseUrl': f'http://127.0.0.1:{server.server_port}/v1', 'models': [{'id': 'reader'}],
        }}}))
        env = dict(HOME=tmp, PATH=RUNTIME['tools'], PI_OFFLINE='1', PI_CODING_AGENT_DIR=str(agent))
        cmd = configure(resolve('review', 'fixture/reader', effort='off'), work, snapshot, agent)
        server.history, server.review = [], False
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            proc = subprocess.run([*cmd, '--mode', 'json', '--', 'Read the fixture'], cwd=work, env=env,
                                  stdin=subprocess.DEVNULL, timeout=30, capture_output=True)
            history, server.history, server.review = server.history, [], True
            answer, metrics = infer(resolve('review', 'fixture/reader', effort='off'), 'review-c2', env)
            if (answer != b'[]' or metrics['calls'] != 1 or metrics['turns'] != 2 or
                    'def get_dependencies' not in str(server.history[-1]['messages'])):
                raise RuntimeError('read-only review control failed')
        finally:
            server.shutdown()
        sets = [sorted(t['function']['name'] for t in req.get('tools', [])) for req in history]
        if proc.returncode or sets != [NAMES] * 3:
            raise RuntimeError(('unexpected MCP exposure', sets, proc.stderr[:360]))
        messages = [str(req['messages']) for req in history]
        if ('contract.txt' not in messages[1] or 'PRICE_UNIT_CENTS' not in messages[2] or
                'PRICE_UNIT_CENTS' in messages[1] or 'NO_PROJECT_MARKER' in str(messages)):
            raise RuntimeError(('missing evidence or unexpected context', messages[2][-450:]))
        return 'MCP: isolated filesystem server, exact two-tool surface and staged retrieval passed'
