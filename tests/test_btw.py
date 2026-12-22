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
from test_fable import fixture_cli
from test_native import stage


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
                loopback(ext)
                # A provider that only borrows the bridge's name is refused, not replaced by OpenAI.
                asyncio.run(asyncio.wait_for(run(False, 'claude-bridge/claude-opus-5-6'), 8))
                asyncio.run(asyncio.wait_for(run(True), 18))
            finally:
                server.release.set()
                server.shutdown()

    def test_claude_session(self):
        """The managed bridge with a scripted Claude CLI. The loopback OpenAI provider must stay unused."""
        with TemporaryDirectory() as tmp, ThreadingHTTPServer(('127.0.0.1', 0), Questions) as server:
            server.history = []
            server.release = threading.Event()
            server.release.set()
            threading.Thread(target=server.serve_forever, daemon=True).start()
            home = Path(tmp)
            work = home / 'project'
            work.mkdir()
            agent = stage(home, server.server_port, fable=True)
            ext = agent / 'extensions/pi-btw/index.ts'
            shutil.copytree(os.environ['TEST_BTW'], ext.parent)
            fixture_cli(home / '.local/bin/claude', native=True)
            log = home / 'main.jsonl'

            def launches():
                path = home / 'fixture-log'
                return list(map(json.loads, path.read_text().splitlines())) if path.exists() else []

            def mirror(sid):
                [path] = (home / '.claude/projects').rglob(sid + '.jsonl')
                return path.read_text()

            async def main_and_side(pi):
                (home / 'hold').touch()
                await pi.send('MAIN_HOLD')
                await pi.until(lambda: len(launches()) == 1)
                main = launches()[0]
                before = mirror(main['sid'])
                # The side answer arrives while the main answer is still open.
                await pi.send('/btw SIDE_ONE', streamingBehavior='steer')
                await pi.until(lambda: pi.notices('Displayed BTW response') or pi.notices('', 'error'))
                self.assertEqual(pi.notices('', 'error'), [])
                self.assertEqual(pi.settled(), 0)
                side = launches()[1]
                self.assertNotEqual(side['sid'], main['sid'])
                self.assertIn('SIDE_ONE', side['prompt'])
                self.assertNotIn('MAIN_HOLD', side['prompt'])  # history, not a second question
                self.assertIn('MAIN_HOLD', mirror(side['sid']))
                args = side['args']
                for flag, value in {'--model': 'claude-opus-5-6', '--tools': '', '--setting-sources': '',
                                    '--effort': 'high'}.items():
                    self.assertEqual(args[args.index(flag) + 1], value)
                self.assertIn('--strict-mcp-config', args)
                self.assertFalse({'--mcp-config', '--fallback-model', '--fork-session'} & set(args))
                self.assertEqual(mirror(main['sid']), before)
                (home / 'hold').unlink()
                await pi.until(lambda: pi.settled() == 1)

                async def resumes(prompt):
                    count, done = len(launches()), pi.settled()
                    await pi.send(prompt)
                    await pi.until(lambda: pi.settled() == done + 1)
                    [turn] = launches()[count:]
                    self.assertEqual(turn['args'][turn['args'].index('--resume') + 1], main['sid'])
                    self.assertNotIn('--fork-session', turn['args'])
                    self.assertIn(prompt, turn['prompt'])
                    self.assertNotIn('SIDE_', turn['prompt'] + mirror(main['sid']))

                await resumes('MAIN_SECOND')
                await pi.send('/side SIDE_TWO')
                await pi.until(lambda: len(pi.notices('Displayed BTW response')) == 2)
                self.assertEqual(launches()[-1]['sid'], side['sid'])
                await resumes('MAIN_THIRD')
                saved = [json.loads(p.read_text())['ccSessionId'] for p in (agent / 'claude-bridge/sessions').iterdir()]
                self.assertCountEqual(saved, [main['sid'], side['sid']])

                for number, (marker, reason) in enumerate([('substitute', 'wrong model'), ('overage', 'paid overage'),
                                                           ('signed-out', 'claude auth status')], 1):
                    (home / marker).touch()
                    await pi.send('/btw:new SIDE_FAILS')
                    await pi.until(lambda: len(pi.notices('', 'error')) == number)
                    self.assertIn(reason, pi.notices('', 'error')[-1])
                    (home / marker).unlink()
                    await resumes(f'MAIN_AFTER_{number}')
                await pi.send('/btw:model claude-bridge claude-opus-5-5 claude-bridge')
                await pi.until(lambda: pi.notices('Unsupported BTW model', 'error'))
                entries = list(map(json.loads, log.read_text().splitlines()))
                self.assertEqual([e['model'] for e in entries if e.get('kind') == 'btw'][:2], ['claude-opus-5-6'] * 2)
                self.assertEqual(server.history, [])

            async def environment(pi):
                count = len(launches())
                await pi.send('/btw:new SIDE_ENV')
                await pi.until(lambda: pi.notices('ANTHROPIC_', 'error'))
                self.assertEqual((len(launches()), server.history), (count, []))

            async def chosen(pi):
                count = len(launches())
                await pi.send('/btw:model claude-bridge claude-sonnet-5-6 claude-bridge')
                await pi.send('/btw:new SIDE_SONNET')
                await pi.until(lambda: len(launches()) == count + 1)
                self.assertEqual((home / 'fixture-model').read_text(), 'claude-sonnet-5-6')
                await pi.until(lambda: pi.notices('Displayed BTW response'))
                await pi.send('/btw:model openai gpt-6.2-sol openai-completions')
                await pi.send('/btw:new SIDE_OPENAI')
                await pi.until(lambda: server.history)
                [req] = server.history
                self.assertEqual(req['model'], 'gpt-6.2-sol')
                self.assertIn('MAIN_SECOND', str(req))
                self.assertFalse(req.get('tools'))
                self.assertEqual(len(launches()), count + 1)

            async def run(check, **env):
                async with Rpc(home, work, '--session', str(log), '--model', 'opus', '--role', 'reviewer', **env) as pi:
                    await check(pi)

            try:
                asyncio.run(asyncio.wait_for(run(main_and_side), 60))
                asyncio.run(asyncio.wait_for(run(environment, ANTHROPIC_BASE_URL='http://example.invalid'), 20))
                loopback(ext)
                asyncio.run(asyncio.wait_for(run(chosen), 30))
            finally:
                server.shutdown()


def loopback(ext):
    """Only the disposable copy accepts a fake loopback key instead of OpenAI OAuth."""
    ext.chmod(0o600)
    ext.write_text(ext.read_text().replace('ctx.modelRegistry.isUsingOAuth(model)', 'true')
                   .replace('!modelRuntime.isUsingOAuth(model.provider)', 'false')
                   .replace('modelsPath: null', 'modelsPath: undefined'))


class Rpc:
    """Pi in RPC mode with every event kept, so a side answer can finish before the main one."""
    def __init__(self, home, work, *args, **env):
        self.args, self.work, self.events = args, work, []
        self.env = dict(HOME=str(home), TMPDIR=str(home), PATH=os.environ['PATH'], PI_OFFLINE='1', **env)

    async def __aenter__(self):
        self.proc = await asyncio.create_subprocess_exec(
            RUNTIME['pi'], '--mode', 'rpc', *self.args, cwd=self.work, env=self.env, limit=2 ** 24,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        self.reader = asyncio.create_task(self.read())
        return self

    async def __aexit__(self, *_):
        self.proc.stdin.close()
        if self.proc.returncode is None:
            self.proc.terminate()
        await self.proc.wait()
        await self.reader

    async def read(self):
        while line := await self.proc.stdout.readline():
            self.events.append(json.loads(line))

    async def send(self, message, **args):
        self.proc.stdin.write(json.dumps(dict(type='prompt', message=message, **args)).encode() + b'\n')
        await self.proc.stdin.drain()

    async def until(self, ready):
        for _ in range(300):
            if ready():
                return
            await asyncio.sleep(.05)
        raise AssertionError('timed out after ' + str(self.events[-3:])[:1500])

    def notices(self, text, kind=None):
        return [e['message'] for e in self.events if e.get('method') == 'notify' and text in e['message'] and
                kind in (None, e.get('notifyType'))]

    def settled(self):
        return sum(e['type'] == 'agent_settled' for e in self.events)
