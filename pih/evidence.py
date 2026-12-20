"""Qualify native Pi MCP against one disposable read-only snapshot, without inference."""
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread

from bench import isolated_command
from delegation import Probe
from profiles import RUNTIME, resolve
from task import isolate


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


class Reader(Probe):
    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        calls = [(NAMES[0], {'path': '/evidence'}), (NAMES[1], {'path': '/evidence/contract.txt'})]
        self.server.history.append(req)
        step = len(self.server.history) - 1
        self.respond(req, calls[step] if step < len(calls) else None, 'complete')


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
        server.history = []
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            proc = subprocess.run([*cmd, '--mode', 'json', '--', 'Read the fixture'], cwd=work, env=env,
                                  stdin=subprocess.DEVNULL, timeout=30, capture_output=True)
        finally:
            server.shutdown()
        sets = [sorted(t['function']['name'] for t in req.get('tools', [])) for req in server.history]
        if proc.returncode or sets != [NAMES] * 3:
            raise RuntimeError(('unexpected MCP exposure', sets, proc.stderr[:360]))
        messages = [str(req['messages']) for req in server.history]
        if ('contract.txt' not in messages[1] or 'PRICE_UNIT_CENTS' not in messages[2] or
                'PRICE_UNIT_CENTS' in messages[1] or 'NO_PROJECT_MARKER' in str(messages)):
            raise RuntimeError(('missing evidence or unexpected context', messages[2][-450:]))
        return 'MCP: isolated filesystem server, exact two-tool surface and staged retrieval passed'
