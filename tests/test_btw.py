"""Pi auto-discovery and concurrent /btw using only a loopback provider."""
import asyncio
from http.server import ThreadingHTTPServer
import json
import os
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
        side = 'SIDE_ONLY' in str(req)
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
            ext = agent / 'extensions/btw.ts'
            ext.parent.mkdir(parents=True)
            ext.symlink_to(os.environ['TEST_BTW'])
            (agent / 'settings.json').write_text(json.dumps({'cacheWarming': 'off', 'retry': {'enabled': False}}))
            (agent / 'models.json').write_text(json.dumps({'providers': {'openai': {
                'apiKey': 'offline', 'baseUrl': f'http://127.0.0.1:{server.server_port}/v1',
                'models': [{'id': 'gpt-6.2-sol', 'api': 'openai-completions', 'reasoning': True}],
            }}}))
            log = home / 'session.jsonl'

            async def run(approved):
                proc = await asyncio.create_subprocess_exec(
                    RUNTIME['pi'], '--mode', 'rpc', '--session', str(log), '--provider', 'openai',
                    '--model', 'gpt-6.2-sol', '--no-tools', cwd=home,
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
                    self.assertIn('btw', [c['name'] for c in commands['commands']])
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
                    self.assertNotIn('MAIN_ONLY', str(server.history[1]))
                    self.assertIn('SIDE_ONLY', str(server.history[1]))
                    self.assertFalse(server.history[1].get('tools'))
                    server.release.set()
                    while json.loads(await proc.stdout.readline())['type'] != 'agent_settled':
                        pass
                    while not log.exists() or 'btw-answer' not in log.read_text():
                        await asyncio.sleep(.05)
                    await send('prompt', message='Next turn')
                    while len(server.history) < 3:
                        await asyncio.sleep(.05)
                    self.assertIn('MAIN_ANSWER', str(server.history[2]))
                    self.assertNotIn('SIDE_', str(server.history[2]))
                    entries = [json.loads(s) for s in log.read_text().splitlines()]
                    self.assertTrue(any(e.get('kind') == 'btw' for e in entries))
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
                ext.unlink()
                ext.write_text(source.replace('!ctx.modelRegistry.isUsingOAuth(model)', 'false'))
                asyncio.run(asyncio.wait_for(run(True), 12))
            finally:
                server.release.set()
                server.shutdown()
