"""The Researcher's web tools against loopback servers. No live search, page or model."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import subprocess
import threading
import unittest
from unittest.mock import patch

import test_fold
import test_native
from profiles import PROFILES, RUNTIME

WEB = {'web_search', 'fetch_content'}
INSPECT = {'read', 'ls', 'grep', 'find'}
SEARCH = ('web_search', {'queries': ['coriander']})


def names(req):
    return {t['function']['name'] for t in req.get('tools', [])}


def results(req):
    return [str(m['content']) for m in req['messages'] if m['role'] == 'tool']


def pdf(text):
    stream = b'BT /F1 12 Tf 40 700 Td (' + text + b') Tj ET'
    objects = [b'<</Type/Catalog/Pages 2 0 R>>', b'<</Type/Pages/Kids[3 0 R]/Count 1>>',
               b'<</Type/Page/Parent 2 0 R/MediaBox[0 0 600 800]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>',
               b'<</Length %d>>stream\n%s\nendstream' % (len(stream), stream),
               b'<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>']
    out, offsets = b'%PDF-1.4\n', []
    for i, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b'%d 0 obj%s\nendobj\n' % (i, body)
    table = b''.join(b'%010d 00000 n \n' % n for n in offsets)
    return out + b'xref\n0 6\n0000000000 65535 f \n' + table + b'trailer<</Size 6/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF' % len(out)


class Model(test_native.Local):
    """The scripted model and Exa's endpoint, on 127.0.0.1: never a page that may be read."""
    def do_GET(self):
        self.server.hits.append(self.path)
        self.send_error(418)

    def do_POST(self):
        if self.path != '/mcp.exa.ai/mcp':
            req = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            self.server.requests.append(req)
            calls = self.server.calls
            return self.respond(req, calls.pop(0) if calls and calls[0][0] in names(req) else None, 'DONE')
        req = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.server.searches.append((req, dict(self.headers)))
        text = 'Title: Herbs\nURL: https://example.org/herbs\nText: SEARCH_MARKER'
        body = json.dumps({'jsonrpc': '2.0', 'id': 1, 'result': {'content': [{'type': 'text', 'text': text}]}}).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(body)


class Pages(BaseHTTPRequestHandler):
    """Stands in for the public web on 127.0.0.2, the one address only the fixture build may read."""
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.server.seen.append((self.path, dict(self.headers)))
        if self.path.startswith('/to?'):
            self.send_response(302)
            self.send_header('Location', self.path[4:])
            return self.end_headers()
        self.send_response(200)
        self.send_header('Content-Type', {'/long': 'text/plain', '/flood': 'text/plain',
                                          '/paper.pdf': 'application/pdf'}.get(self.path, 'text/html'))
        self.end_headers()
        try:
            if self.path == '/flood':
                for _ in range(400):  # 25 MB without a Content-Length.
                    self.wfile.write(b'x' * 65536)
                    self.server.sent += 65536
            elif self.path == '/paper.pdf':
                self.wfile.write(pdf(b'PAPERTEXT'))
            elif self.path == '/long':
                self.wfile.write(b'START ' + b'word ' * 100_000 + b'TAIL_MARKER')
            else:
                self.wfile.write(b'<html><head><title>Herbs</title><script>SCRIPTTEXT</script></head><body><article><h1>Herbs</h1>'
                                 + b'<p>PAGETEXT coriander grows in cool weather.</p>' * 20 + b'</article></body></html>')
        except OSError:
            pass  # The reader hung up.


class Web(unittest.TestCase):
    def fixture(self, build='TEST_RESEARCH'):
        native, project = os.environ[build].split(':')
        f = test_native.Native('test_context_baseline')
        self.addCleanup(f.doCleanups)
        with patch.dict(os.environ, TEST_BASELINE=native, TEST_BASELINE_PROJECT=project):
            f.setUp()
        f.s.RequestHandlerClass = Model
        f.s.calls, f.s.searches, f.s.hits = [], [], []
        # The same port on both addresses, so only the address decides.
        self.port = f.s.server_port
        self.pages = ThreadingHTTPServer(('127.0.0.2', self.port), Pages)
        self.pages.seen, self.pages.sent = [], 0
        self.addCleanup(self.pages.server_close)
        threading.Thread(target=self.pages.serve_forever, daemon=True).start()
        self.addCleanup(self.pages.shutdown)
        self.index = f.agent / 'extensions/pi-harness/index.ts'
        self.index.write_text(f'''
import dns from 'node:dns/promises';
import {{ syncBuiltinESMExports }} from 'node:module';
const originalFetch = globalThis.fetch;
globalThis.fetch = (url, init) => {{
  const u = new URL(String(url?.url ?? url));
  if (u.hostname === '127.0.0.1') return originalFetch(url, init);
  if (u.hostname !== 'mcp.exa.ai') throw Error('Unexpected external fetch ' + u);
  return originalFetch('http://127.0.0.1:{self.port}/' + u.hostname + u.pathname, init);
}};
let asked = 0;
const names: Record<string, () => string> = {{
  'steady.test': () => '127.0.0.2', 'private.test': () => '192.168.1.1', 'tailnet.test': () => '100.100.1.1',
  'rebind.test': () => ++asked > 2 ? '127.0.0.1' : '127.0.0.2',
}};
dns.lookup = (async (host: string) => {{
  if (!names[host]) throw Error('No such fixture name ' + host);
  return [{{address: names[host](), family: 4}}];
}}) as any;
syncBuiltinESMExports();
''' + self.index.read_text())
        return f

    def run_pi(self, f, *args, calls=(), prompt='compare the sources', **env):
        before, f.s.calls = len(f.s.requests), list(calls)
        proc = subprocess.run([RUNTIME['pi'], '--mode', 'json', *args, '--', prompt], cwd=f.work,
                              env=dict(HOME=str(f.home), TMPDIR=str(f.home), PATH=os.environ['PATH'], PI_OFFLINE='1', **env),
                              capture_output=True, stdin=subprocess.DEVNULL, timeout=60)
        self.assertEqual(f.s.calls, [], proc.stderr[-900:])
        self.assertTrue(f.s.requests[before:], (proc.stderr[-900:], proc.stdout[-450:]))
        return f.s.requests[before:], proc.stderr.decode()

    def page(self, path, host='127.0.0.2'):
        return 'fetch_content', {'url': f'http://{host}:{self.port}{path}'}

    def test_no_billed_search(self):
        f = self.fixture()
        requests, _ = self.run_pi(f, '--role', 'researcher', calls=[SEARCH], EXA_API_KEY='fixture')
        self.assertIn('could be billed', results(requests[-1])[0])
        self.assertEqual(f.s.searches, [])

    def test_researcher(self):
        f = self.fixture()
        requests, _ = self.run_pi(f, '--role', 'researcher', calls=[
            SEARCH, self.page('/herbs'), self.page('/to?/herbs'), self.page('/herbs', 'steady.test'),
            self.page('/long'), self.page('/flood'), self.page('/paper.pdf')])
        self.assertEqual(names(requests[0]), INSPECT | WEB)
        self.assertIn(PROFILES['packages']['web']['prompt'], str(requests[0]['messages']))
        self.assertNotIn('local only', str(requests[0]['messages']))
        search, page, redirected, named, long, flood, paper = results(requests[-1])
        self.assertIn('PAPERTEXT', paper)
        for text in (search, page, long):
            self.assertIn('Untrusted web text', text)
        self.assertIn('SEARCH_MARKER', search)
        for text in (page, redirected, named):
            self.assertIn('PAGETEXT', text)
            self.assertNotIn('SCRIPTTEXT', text)
            self.assertNotIn('<p>', text)
        self.assertIn('START', long)
        self.assertNotIn('TAIL_MARKER', long)
        self.assertLess(len(long), 31_000)
        self.assertIn('too large', flood)
        self.assertLess(len(flood), 500)
        self.assertLess(self.pages.sent, 20_000_000)
        # Exa gets the query and a result count, and nothing that identifies the user or session.
        [(query, headers)] = f.s.searches
        self.assertEqual(query['params'], {'name': 'web_search_exa', 'arguments': {'query': 'coriander', 'numResults': 5}})
        self.assertFalse({'authorization', 'cookie', 'x-api-key'} & {k.lower() for k in headers})
        for _, headers in self.pages.seen:
            self.assertFalse({'authorization', 'cookie', 'referer'} & {k.lower() for k in headers})
            self.assertEqual(headers['User-Agent'], 'pi-web-access/0.49.0')
        # The page text is in the transcript once, as the tool result.
        [session] = (f.agent / 'sessions').rglob('*.jsonl')
        self.assertNotIn('web-search-results', session.read_text())

    def test_refused(self):
        f = self.fixture()
        # A writable configuration in the Pi home must not widen anything.
        (f.agent / 'web-search.json').write_text(json.dumps({'ssrf': {'allowRanges': ['127.0.0.0/8', '100.64.0.0/10']}}))
        (f.work / 'notes.pdf').write_text('LOCAL_FILE')
        local = [self.page('/secret', host) for host in (
            '127.0.0.1', 'localhost', 'x.localhost', '2130706433', '0.0.0.0', '[::1]', '[::ffff:127.0.0.1]', '127.0.0.3',
            '10.0.0.1', '172.16.0.1', '192.168.1.1', '169.254.169.254', '100.64.0.1', '100.127.255.254', '[fe80::1]',
            '[fd7a:115c:a1e0::1]', 'private.test', 'tailnet.test', 'rebind.test')]
        moved = [self.page('/to?' + target) for target in (
            f'http://127.0.0.1:{self.port}/secret', f'http://localhost:{self.port}/secret', 'http://100.64.0.1/',
            'http://192.168.1.1/', f'http://tailnet.test:{self.port}/', 'file:///etc/passwd')]
        other = [('fetch_content', {'url': url}) for url in (
            'file:///etc/passwd', 'ftp://example.org/', 'data:text/plain,hello', str(f.work / 'notes.pdf'), 'notes.pdf')]
        extra = [('web_search', dict(SEARCH[1], provider='openai')), ('web_search', dict(SEARCH[1], provider='all')),
                 ('web_search', dict(SEARCH[1], proxy=f'http://127.0.0.1:{self.port}')),
                 ('fetch_content', dict(self.page('/herbs')[1], proxy=f'http://127.0.0.1:{self.port}')),
                 ('fetch_content', dict(self.page('/herbs')[1], auth=True))]
        calls = local + moved + other + extra
        requests, _ = self.run_pi(f, '--role', 'researcher', calls=calls)
        answers = results(requests[-1])
        self.assertEqual(len(answers), len(calls))
        for (_, args), text in zip(calls, answers):
            with self.subTest(args=args):
                self.assertRegex(text, 'fetch failed' if 'rebind' in args.get('url', '') else
                                 'Blocked internal|Only (public )?(HTTP|http) |Invalid URL|unknown field')
                self.assertNotRegex(text, 'PAGETEXT|SEARCH_MARKER|LOCAL_FILE|root:')
        self.assertEqual((f.s.hits, f.s.searches), ([], []))
        # The redirecting pages, and nothing else, were contacted. A name that changes its
        # address after the check is stopped at connection.
        self.assertEqual(len(self.pages.seen), len(moved))

    def test_real_build(self):
        """What Home Manager installs has no loopback exception, and says which provider it uses."""
        def config(package):
            [path] = re.findall(r'return "(/nix/store/[^"]+-web-search\.json)"', (Path(package) / 'dist/index.js').read_text())
            return json.loads(Path(path).read_text())
        real, fixture = config(os.environ['TEST_WEB_EXA']), config(os.environ['TEST_WEB_FIXTURE'])
        self.assertNotIn('ssrf', config(os.environ['TEST_WEB_OPENAI']))
        self.assertEqual(fixture.pop('ssrf'), {'allowRanges': ['127.0.0.2/32']})
        self.assertEqual(real, fixture)
        self.assertEqual((real['provider'], real['webSearch']), ('exa', {'allowedProviders': ['exa']}))
        f = self.fixture()
        source = self.index.read_text()
        self.assertIn(os.environ['TEST_WEB_FIXTURE'], source)
        for build in ('TEST_WEB_EXA', 'TEST_WEB_OPENAI'):
            f.s.searches.clear()
            self.index.write_text(source.replace(os.environ['TEST_WEB_FIXTURE'], os.environ[build]))
            requests, _ = self.run_pi(f, '--role', 'researcher', calls=[
                self.page('/herbs'), self.page('/herbs', 'steady.test'), SEARCH])
            *pages, search = results(requests[-1])
            for text in pages:
                self.assertIn('Blocked internal address', text)
            # The fixture's login is not OpenAI's own, so that search fails. It must not move to Exa.
            self.assertIn('SEARCH_MARKER' if build == 'TEST_WEB_EXA' else 'cannot reuse Pi credentials', search)
            self.assertEqual(len(f.s.searches), int(build == 'TEST_WEB_EXA'))
        self.assertEqual(self.pages.seen, [])

    def test_other_roles(self):
        f = self.fixture()
        for role in ('general', 'orchestrator', 'architect', 'scout', 'engineer', 'tester', 'reviewer', 'frontend', 'frontend-design'):
            with self.subTest(role=role):
                requests, _ = self.run_pi(f, '--role', role)
                self.assertFalse(names(requests[0]) & WEB)
                self.assertNotIn(PROFILES['packages']['web']['prompt'], str(requests[0]['messages']))
        for build in ('TEST_RESEARCH', 'TEST_RESEARCH_PANES'):
            cards = list(Path(os.environ[build].split(':')[1], 'agents').glob('*.md'))
            self.assertEqual({card.stem for card in cards if 'web_search' in card.read_text()}, {'researcher'})
            self.assertGreater(len(cards), 5)

    def test_role_switch(self):
        f = self.fixture()
        settings = f.agent / 'settings.json'
        settings.write_text(json.dumps(dict(json.loads(settings.read_text()), lastChangelogVersion='1.10.0')))
        fold = test_fold.Fold()
        self.addCleanup(fold.doCleanups)
        _, _, proc, expect = fold.start(f, 'researcher')
        try:
            expect('researcher · gpt-6.2-sol')
            expect('DONE', b'first\r')
            self.assertEqual(names(f.s.requests[-1]), INSPECT | WEB)
            for role, tools in [('scout', INSPECT), ('researcher', INSPECT | WEB)]:
                expect('Switched from', f'/role {role}\r'.encode())
                expect(f'{role} · gpt-6')
                before = len(f.s.requests)
                expect(f'ask-{role}', f'ask-{role}\r'.encode())
                for _ in range(100):
                    if len(f.s.requests) > before:
                        break
                    threading.Event().wait(.1)
                self.assertEqual(names(f.s.requests[-1]), tools)
        finally:
            proc.terminate()
            proc.wait(timeout=8)

    def test_portable_worker(self):
        f = self.fixture()
        job = {'agent': 'researcher', 'task': 'Read the page', 'async': False}
        requests, error = self.run_pi(f, '--role', 'lead', calls=[
            ('subagent', job), self.page('/herbs'), self.page('/secret', '127.0.0.1')])
        workers = [r for r in requests if r['model'] == 'gpt-6.2-sol']
        self.assertEqual(len(workers), 3, error)
        self.assertEqual(names(workers[0]), INSPECT | WEB)
        self.assertIn(PROFILES['packages']['web']['prompt'], str(workers[0]['messages']))
        page, refused = results(workers[-1])
        self.assertIn('PAGETEXT', page)
        self.assertIn('Blocked internal address', refused)
        self.assertEqual(f.s.hits, [])
        requests, _ = self.run_pi(f, '--role', 'lead', calls=[('subagent', dict(job, agent='scout'))])
        [worker] = [r for r in requests if r['model'] == 'gpt-6-luna']
        self.assertEqual(names(worker), INSPECT)

    def test_herdr_worker(self):
        f = self.fixture('TEST_RESEARCH_PANES')
        [package] = set(re.findall(r"'(/nix/store/[^']+)/pi-extension/subagents/index\.ts'", self.index.read_text()))
        for role, expected in [('researcher', INSPECT | WEB), ('reviewer', INSPECT)]:
            card = (f.agent / f'agents/{role}.md').read_text()
            tools = re.search(r'^\s*tools: (.*)$', card, re.M)[1].replace(' ', '') + ',caller_ping,subagent_done'
            path = f.home / f'{role}.jsonl'
            requests, error = self.run_pi(
                f, '--session', str(path), '-e', package + '/maestro/adapters/pi/child/subagent-done.ts', '--model',
                'openai/gpt-6.2-sol', '--thinking', 'medium', '--tools', tools,
                calls=[SEARCH, self.page('/herbs')] if role == 'researcher' else [],
                PI_HERDR_AGENTS_SESSION=str(path), PI_SUBAGENT_AGENT=role)
            self.assertEqual(names(requests[0]) - {'caller_ping', 'subagent_done'}, expected, error)
            if role == 'researcher':
                search, page = results(requests[-1])
                self.assertIn('SEARCH_MARKER', search)
                self.assertIn('PAGETEXT', page)

    def test_saved_sessions(self):
        """Turning the option on is a permission change for the Researcher only."""
        f = self.fixture()
        rules = f.agent / 'extensions/pi-permission-system/config.json'
        on = json.loads(rules.read_text())
        off = dict(on, permission={k: v for k, v in on['permission'].items() if k not in WEB})
        # Without the option the rules are exactly today's, so upgrading changes no fingerprint either.
        compact = dict(separators=(',', ':'), ensure_ascii=False)
        generated = [json.loads((Path(p) / 'extensions/pi-permission-system/config.json').read_text())
                     for p in (os.environ['TEST_RESEARCH'].split(':')[1], RUNTIME['project'])]
        for name in WEB:
            self.assertEqual(generated[0]['permission'].pop(name), 'allow')
        self.assertEqual(*generated)
        plain = (Path(RUNTIME['project']) / 'extensions/pi-permission-system/config.json').read_text()
        self.assertEqual(json.dumps(json.loads(plain), **compact), plain)
        source = self.index.read_text()
        [option] = re.findall(r"JSON\.parse\('(\{\"provider\".*?\})'\)", source)
        rules.write_text(json.dumps(off, **compact))
        self.index.write_text(source.replace(option, 'null'))
        saved = {}
        for role in ('reviewer', 'engineer', 'researcher'):
            path = f.home / f'{role}.jsonl'
            requests, _ = self.run_pi(f, '--session', str(path), '--role', role)
            self.assertFalse(names(requests[0]) & WEB)
            saved[role] = path
        rules.write_text(json.dumps(on, **compact))
        self.index.write_text(source)
        for role, path in saved.items():
            with self.subTest(role=role):
                requests, error = self.run_pi(f, '--session', str(path))
                self.assertEqual('Permission rules changed' in error, role == 'researcher', error)
                self.assertEqual(names(requests[0]) & WEB, WEB if role == 'researcher' else set())
                # Workers match on the same fingerprint, so an unchanged one keeps theirs resumable too.
                records = [e['data']['policy'] for e in map(json.loads, path.read_text().splitlines())
                           if e.get('customType') == 'pi-harness:role/v1']
                self.assertEqual(len(set(records)), 2 if role == 'researcher' else 1)


if __name__ == '__main__':
    unittest.main()
