"""Pi auto-discovery and concurrent /btw using only a loopback provider."""
import asyncio
from http.server import ThreadingHTTPServer
import json
import os
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest

from delegation import Probe
from profiles import RUNTIME


class Questions(Probe):
    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.server.history.append(req)
        side = 'SIDE_' in str(req['messages'][-1])
        if 'MAIN_ONLY' in str(req) and len(self.server.history) == 1:
            self.server.release.wait(10)
        self.respond(req, None, 'SIDE_ANSWER' if side else 'MAIN_ANSWER')


class Btw(unittest.TestCase):
    def test_autoload_and_isolation(self):
        with TemporaryDirectory() as tmp, ThreadingHTTPServer(('127.0.0.1', 0), Questions) as server:
            server.history = []
            server.release = threading.Event()
            threading.Thread(target=server.serve_forever, daemon=True).start()
            home = Path(tmp)
            agent = home / '.pi/agent'
            ext = agent / 'extensions/pi-btw/index.ts'
            shutil.copytree(os.environ['TEST_BTW'], ext.parent)
            (agent / 'btw.json').write_text(json.dumps({'extensions': ['bad-path'], 'workspace': 'ssh',
                                                       'providerExtensions': ['also-blocked']}))
            (agent / 'settings.json').write_text(json.dumps({'cacheWarming': 'off', 'retry': {'enabled': False}}))
            (agent / 'models.json').write_text(json.dumps({'providers': {'openai': {
                'apiKey': 'offline', 'baseUrl': f'http://127.0.0.1:{server.server_port}/v1',
                'models': [{'id': 'gpt-6.2-sol', 'api': 'openai-completions', 'reasoning': True}],
            }, 'claude-bridge': {
                'apiKey': 'offline', 'baseUrl': f'http://127.0.0.1:{server.server_port}/v1',
                'models': [{'id': 'claude-opus-5-6', 'api': 'openai-completions', 'reasoning': True}],
            }}}))

            async def run(approved, main='openai/gpt-6.2-sol'):
                provider, model = main.split('/')
                log = home / f'{model}-{approved}.jsonl'
                proc = await asyncio.create_subprocess_exec(
                    RUNTIME['pi'], '--mode', 'rpc', '--session', str(log), '--provider', provider,
                    '--model', model, '--no-tools', cwd=home,
                    env=dict(HOME=tmp, PATH=os.environ['PATH'], PI_OFFLINE='1'),
                    stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)

                async def send(kind, **args):
                    proc.stdin.write(json.dumps(dict(type=kind, **args)).encode() + b'\n')
                    await proc.stdin.drain()
                    while True:
                        event = json.loads(await proc.stdout.readline())
                        if event['type'] == 'response':
                            self.assertTrue(event['success'], str(event)[:300])
                            return event.get('data')

                try:
                    commands = await send('get_commands')
                    names = [c['name'] for c in commands['commands']]
                    self.assertEqual(names.count('btw'), 1)
                    self.assertTrue({'side', 'btw:new', 'btw:tangent', 'btw:ask', 'btw:clear'} <= set(names))
                    if not approved:
                        await send('prompt', message='/btw SIDE_ONLY')
                        await asyncio.sleep(.2)
                        self.assertFalse(server.history)
                        return
                    await send('prompt', message='MAIN_ONLY')
                    while not server.history:
                        await asyncio.sleep(.05)
                    await send('prompt', message='/btw SIDE_ONLY', streamingBehavior='steer')
                    while len(server.history) < 2:
                        await asyncio.sleep(.05)
                    self.assertEqual([r['model'] for r in server.history], [model, 'gpt-6.2-sol'])
                    self.assertIn('MAIN_ONLY', str(server.history[1]))
                    self.assertIn('SIDE_ONLY', str(server.history[1]))
                    self.assertFalse(server.history[1].get('tools'))
                    server.release.set()
                    while json.loads(await proc.stdout.readline())['type'] != 'agent_settled':
                        pass
                    while not log.exists() or 'btw-thread-entry' not in log.read_text():
                        await asyncio.sleep(.05)
                    await send('prompt', message='Next turn')
                    while len(server.history) < 3:
                        await asyncio.sleep(.05)
                    self.assertIn('MAIN_ANSWER', str(server.history[2]))
                    self.assertNotIn('SIDE_', str(server.history[2]))
                    while json.loads(await proc.stdout.readline())['type'] != 'agent_settled':
                        pass
                    for index, question in enumerate(['/side SIDE_AGAIN', '/btw:new SIDE_FRESH',
                                                      '/btw:tangent SIDE_TANGENT', '/btw:ask SIDE_READ'], 4):
                        await send('prompt', message=question)
                        while len(server.history) < index:
                            await asyncio.sleep(.05)
                        req = server.history[index - 1]
                        self.assertFalse(req.get('tools'))
                        self.assertEqual('SIDE_ONLY' in str(req), index == 4)
                        self.assertEqual('SIDE_ANSWER' in str(req), index == 4)
                        self.assertEqual('Next turn' in str(req), index in [5, 7])
                    await send('prompt', message='/btw:clear')
                    entries = [json.loads(s) for s in log.read_text().splitlines()]
                    self.assertEqual(sum(e.get('kind') == 'btw' for e in entries), 5)
                    self.assertFalse(any(e['type'] == 'custom_message' for e in entries))
                    self.assertIn('SIDE_ANSWER', log.read_text())
                finally:
                    proc.stdin.close()
                    if proc.returncode is None:
                        proc.terminate()
                    await proc.wait()

            try:
                asyncio.run(asyncio.wait_for(run(False), 8))
                # Only the disposable copy accepts a fake loopback key instead of OAuth.
                source = ext.read_text()
                ext.chmod(0o600)
                ext.write_text(source.replace('ctx.modelRegistry.isUsingOAuth(model)', 'true')
                               .replace('!modelRuntime.isUsingOAuth(model.provider)', 'false')
                               .replace('modelsPath: null', 'modelsPath: undefined'))
                asyncio.run(asyncio.wait_for(run(True), 18))
                server.history.clear()
                server.release.clear()
                asyncio.run(asyncio.wait_for(run(True, 'claude-bridge/claude-opus-5-6'), 18))
            finally:
                server.release.set()
                server.shutdown()
