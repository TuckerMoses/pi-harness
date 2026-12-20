"""End-to-end extension checks against the pinned Pi, with no inference."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer

from delegation import Probe
from profiles import command, resolve, RUNTIME


class ToolProbe(Probe):
    def do_GET(self):
        self.server.searches.append(self.path)
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(json.dumps({'results': [{'url': 'https://example.org/evidence',
            'title': 'LOCAL_SEARCH_MARKER', 'content': 'Evidence from the isolated fixture.'}]}).encode())

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.server.history.append(req)
        calls = self.server.calls
        call = calls[len(self.server.history) - 1] if len(self.server.history) <= len(calls) else None
        self.respond(req, call, 'done')


class TestPackages(unittest.TestCase):
    def invoke(self, role, package, tool=None):
        with tempfile.TemporaryDirectory() as tmp, ThreadingHTTPServer(('127.0.0.1', 0), ToolProbe) as endpoint:
            endpoint.history = []
            self.searches = endpoint.searches = []
            endpoint.calls = tool if isinstance(tool, list) else ([tool] if tool else [])
            agent = Path(tmp, '.pi/agent')
            agent.mkdir(parents=True)
            (agent / 'models.json').write_text(json.dumps({'providers': {'fixture': {
                'baseUrl': f'http://127.0.0.1:{endpoint.server_port}/v1', 'api': 'openai-completions',
                'apiKey': 'offline-fixture', 'models': [{'id':'test'}]}}}))
            (agent / 'lsp.json').write_text(json.dumps({'version': 1, 'servers': [{
                'id': 'pyright', 'enabled': True, 'bin': os.environ['TEST_PYRIGHT'], 'args':['--stdio'],
                'rootMarkers':['pyproject.toml'], 'include':['**/*.py'], 'cwd':'{root}',
                'languageIdByExtension':{'.py':'python'}, 'diagnosticsWaitMs': 2000}]}))
            if package == 'permissions':
                rules = agent / 'extensions/pi-permission-system/config.json'
                rules.parent.mkdir(parents=True)
                rules.write_text(json.dumps({'permission': {'*':'allow', 'bash':{'*':'ask', 'pwd':'allow'},
                                                          'path':{'*':'allow', '*.private':'deny'}}}))
            work = Path(tmp, 'work')
            work.mkdir()
            (work / 'file.private').write_text('DENIED_CONTENT')
            (work / 'ledger.md').write_text(''.join(
                f'## Record {i}\n\n' + ('coriander shipment fixed: LARCH442' if i == 25 else 'available for pickup ' * 8) + '\n\n'
                for i in range(500)))
            (work / 'pyproject.toml').write_text('[tool.pyright]\n')
            (work / 'source.py').write_text('def answer(): return 42\n')
            (work / 'main.py').write_text('from source import answer\nprint(answer())\n')
            packages = [package] if package else []
            cmd = command(resolve(role, 'fixture/test', packages, 'off'))
            env = dict(HOME=tmp, PATH=os.environ['PATH'], PI_OFFLINE='1', PI_CODING_AGENT_DIR=str(agent))
            if package == 'web':
                env['PI_WEB_ACCESS_RETRIEVAL_ONLY'] = '1'
                (agent / 'web-search.json').write_text(json.dumps({
                    'searxngBaseUrl': f'http://127.0.0.1:{endpoint.server_port}',
                    'webSearch': {'allowedProviders': ['searxng']},
                    'fetch': {'allowedModes': ['raw'], 'defaultMode': 'raw'},
                }))
            if package == 'context':
                env['CONTEXT_MODE_DATA_DIR'] = str(Path(tmp, 'context-db'))
            if package == 'billion':
                cfg = Path(tmp, 'bili.json')
                cfg.write_text(json.dumps({'pi':{'subagents':False},'autoUpdate':False}))
                env.update(BILI_CONFIG_FILE=str(cfg), ACP_AUTO_UPDATE='0', ACP_LOG_FILE='off')
            threading.Thread(target=endpoint.serve_forever, daemon=True).start()
            try:
                proc = subprocess.run([*cmd, '--mode', 'json', '--no-session', 'fixture'], cwd=work,
                                      stdin=subprocess.DEVNULL, env=env, capture_output=True, timeout=30)
            finally:
                endpoint.shutdown()
            self.assertEqual(proc.returncode, 0, proc.stderr[:450])
            self.assertTrue(endpoint.history, proc.stderr[:450])
            req = endpoint.history[0]
            actual = {t['function']['name'] for t in req.get('tools', [])}
            self.assertEqual(actual, set(resolve(role, packages=packages)['tools']), proc.stderr[:450])
            if tool:
                self.assertEqual(len(endpoint.history), 1 + len(endpoint.calls), proc.stderr[:450])
                if package == 'permissions':
                    result, = [json.loads(line) for line in proc.stdout.split(b'\n') if line and json.loads(line)['type'] == 'tool_execution_end']
                    return result
            self.scenario_bytes = sum(len(json.dumps(r).encode()) for r in endpoint.history)
            self.stderr = proc.stderr
            return str(endpoint.history[-1]['messages'])

    def test_web_provider(self):
        result = self.invoke('research', 'web', [
            ('web_search', {'query': 'coriander', 'workflow': 'none'}),
            ('web_search', {'query': 'should_not_leave', 'provider': 'exa'}),
            ('web_search', {'query': 'no_model', 'provider': 'openai'}),
        ])
        self.assertTrue('LOCAL_SEARCH_MARKER' in result, result[-900:])
        self.assertEqual(len(self.searches), 1, self.searches)
        self.assertIn('coriander', self.searches[0])
        self.assertRegex(result[-1200:].lower(), r'allowedproviders|not allowed|retrieval.only')
        with self.assertRaises(ValueError):
            command(resolve('research', packages=['web']))

    def test_search_payload(self):
        # Measure serialized request bytes, NOT token counts or task quality.
        for label, package, calls in [
            ('read', None, [('read', {'path':'ledger.md'})]),
            ('grep', None, [('grep', {'path':'ledger.md','pattern':'coriander'})]),
            ('codemode', 'codemode', [('codemode', {'code': 'console.log(await tools.grep({path:"ledger.md",pattern:"coriander"}))'})]),
            ('context', 'context', [('ctx_index', {'path':'ledger.md'}), ('ctx_search', {'queries':['coriander']})]),
        ]:
            with self.subTest(label=label):
                result = self.invoke('scout', package, calls)
                self.assertTrue('LARCH442' in result, result[-440:])
                print('payload', label, self.scenario_bytes, 'bytes')

    def test_billion(self):
        self.invoke('general', 'billion')
        self.assertNotIn(b'Failed to load extension', self.stderr)

    def test_permissions(self):
        denied = self.invoke('code', 'permissions', ('read', {'path':'file.private'}))
        self.assertTrue(denied['isError'])
        self.assertNotIn('DENIED_CONTENT', str(denied))
        allowed = self.invoke('code', 'permissions', ('bash', {'command':'pwd'}))
        self.assertFalse(allowed['isError'], str(allowed)[:230])
        ask = self.invoke('code', 'permissions', ('bash', {'command':'echo needs-approval'}))
        self.assertTrue(ask['isError'])

    def test_lsp(self):
        result = self.invoke('scout', 'lsp', ('lsp_definition', {'path': 'main.py', 'line':1, 'character':8}))
        self.assertIn('source.py', result[-1800:])

    def test_codemode(self):
        result = self.invoke('scout', 'codemode', ('codemode', {'code': 'console.log(997 * 997)'}))
        self.assertIn('994009', result[-1300:])

    def test_guidance(self):
        self.assertIn('modern-web-guidance', self.invoke('front', 'guidance'))
        for role in ('user', 'lead', 'engineer'):
            with self.assertRaises(ValueError):
                resolve(role, packages=['guidance'])
        cli = RUNTIME['guidanceBin'] + '/modern-web-guidance'
        results = json.loads(subprocess.check_output([cli, 'search', 'responsive layout'], timeout=15))
        self.assertIn('responsive-design', {r['id'] for r in results})
        self.assertTrue(subprocess.check_output([cli, 'retrieve', 'responsive-design'], timeout=15))
        self.assertEqual(subprocess.run([cli, 'legacy-scan', '.']).returncode, 64)


if __name__ == '__main__':
    unittest.main()
