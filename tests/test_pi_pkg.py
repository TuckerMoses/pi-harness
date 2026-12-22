"""pi-pkg against a local registry and stub Nix; the package builder and native tools against real Pi."""
import base64
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
import threading
import unittest
from urllib.parse import unquote

from profiles import RUNTIME
import test_native

TOOL = ('export default pi => pi.registerTool({name: "%s", label: "t", description: "d", '
        'parameters: {type: "object"}, execute() {}})')
STORE = '/nix/store/00000000000000000000000000000000-source/'
# Stands in for evaluation and the build. The real builder is tested below and in the flake check.
NIX = '''#!{python}
import json, os, pathlib, sys
home = pathlib.Path(os.environ['HOME'])
packages = home / 'flake/pi/packages'
if 'eval' in sys.argv:
    print(json.dumps(dict(directory={store!r} + 'pi/packages', managed=['pi-tidy'])))
elif 'build' in sys.argv:
    if (home / 'fail-build').exists():
        sys.exit('pi-packages> pi-pkg: this is not a Pi package')
    names = [next(iter(json.loads(f.read_text())['dependencies'])) for f in packages.glob('*/package.json')]
    tree = home / 'tree'
    tree.mkdir(exist_ok=True)
    (tree / 'resources.json').write_text(json.dumps({{n: dict(extensions=['index.ts'], tools=['fixture_tool'],
        skills=[], prompts=[], themes=[], warnings=['FIXTURE_WARNING']) for n in names}}))
    print(tree)
'''
SWITCH = '''#!/bin/sh
echo "$@" >> "$HOME/switches"
git -C "$HOME/flake" ls-files pi > "$HOME/seen"
! test -e "$HOME/fail-switch"
'''


class Registry(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.server.paths.append(unquote(self.path))
        data = self.server.packages.get(unquote(self.path)[1:])
        self.send_response(200 if data else 404)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(json.dumps(data or {'error': 'Not found'}).encode())

    def do_POST(self):
        self.server.paths.append('POST ' + self.path)
        self.send_error(500)


def publish(server, name, *versions, **fields):
    url = f'http://127.0.0.1:{server.server_port}/'
    out = {}
    for version in versions:
        data = io.BytesIO()
        with tarfile.open(fileobj=data, mode='w:gz'):
            pass
        integrity = 'sha512-' + base64.b64encode(hashlib.sha512(data.getvalue()).digest()).decode()
        out[version] = dict(fields, name=name, version=version,
                            dist=dict(tarball=f'{url}{name}/-/{version}.tgz', integrity=integrity))
    server.packages[name] = {'_id': name, 'name': name, 'dist-tags': {'latest': versions[-1]}, 'versions': out,
                             'time': {v: f'2026-01-0{i + 1}T00:00:00.000Z' for i, v in enumerate(versions)}}


class Command(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.s = ThreadingHTTPServer(('127.0.0.1', 0), Registry)
        self.addCleanup(self.s.server_close)
        self.s.packages, self.s.paths = {}, []
        threading.Thread(target=self.s.serve_forever, daemon=True).start()
        self.addCleanup(self.s.shutdown)
        publish(self.s, 'plain', '1.0.0', '1.1.0')
        publish(self.s, 'host-only', '9.9.9')
        publish(self.s, '@earendil-works/pi-tui', '1.10.0', dependencies={'host-only': '*'})
        publish(self.s, 'leaf', '2.0.0', '2.1.0', scripts={'postinstall': 'exit 1'}, hasInstallScript=True)
        publish(self.s, '@scope/parent', '3.0.0', dependencies={'leaf': '^2.0.0', '@earendil-works/pi-tui': '*'},
                peerDependencies={'@earendil-works/pi-coding-agent': '*'})
        bin = self.home / 'bin'
        bin.mkdir()
        for name, text in dict(nix=NIX.format(python=sys.executable, store=STORE), **{'highwind-switch': SWITCH}).items():
            (bin / name).write_text(text)
            (bin / name).chmod(0o755)
        self.env = dict(HOME=str(self.home), TMPDIR=str(self.home), PI_PKG_REGISTRY=f'http://127.0.0.1:{self.s.server_port}/',
                        PATH=f"{bin}:{RUNTIME['git']}:{os.environ['PATH']}", GIT_CONFIG_NOSYSTEM='1',
                        HIGHWIND_FLAKE=str(self.home / 'flake'))
        self.flake = self.home / 'flake'
        self.flake.mkdir()
        self.git('init', '-q')
        self.git('config', 'user.email', 'fixture@example.invalid')
        self.git('config', 'user.name', 'Fixture')
        for name in ['flake.nix', 'notes', 'staged']:
            (self.flake / name).write_text('original\n')
        self.git('add', '.')
        self.git('commit', '-qm', 'start')
        # The owner's unrelated work: edited, staged, and unknown to git.
        (self.flake / 'notes').write_text('edited\n')
        (self.flake / 'staged').write_text('staged\n')
        self.git('add', 'staged')
        (self.flake / 'untracked').write_text('new\n')

    def git(self, *args):
        return subprocess.run(['git', '-C', self.flake, *args], env=self.env, check=True, capture_output=True, text=True).stdout

    def state(self):
        files = {str(p.relative_to(self.flake)): p.read_bytes() if p.is_file() else None
                 for p in self.flake.rglob('*') if '.git' not in p.relative_to(self.flake).parts}
        return files, self.git('ls-files', '-s'), self.git('status', '--porcelain')

    def run_pkg(self, *args, fail=None):
        proc = subprocess.run([os.environ['TEST_PI_PKG'], *args], env=self.env, capture_output=True, text=True,
                              stdin=subprocess.DEVNULL, timeout=60)
        text = proc.stdout + proc.stderr
        self.assertEqual(proc.returncode != 0, fail is not None, text)
        if fail:
            self.assertIn(fail, text)
        return text

    def commit(self, text):
        [line] = [line for line in text.splitlines() if line.startswith('git -C ')]
        subprocess.run(['bash', '-c', line], env=self.env, check=True, capture_output=True)

    def test_add_update_remove(self):
        text = self.run_pkg('add', 'plain@1.0.0')
        for part in ['plain 1.0.0', '2026-01-01', 'dependencies  0', 'install scripts  none', 'fixture_tool', 'FIXTURE_WARNING']:
            self.assertIn(part, text)
        directory = self.flake / 'pi/packages/plain'
        self.assertEqual(json.loads((directory / 'package.json').read_text())['dependencies'], {'plain': '1.0.0'})
        self.assertIn('--flake', (self.home / 'switches').read_text())
        # The flake saw the new files, but their content is not staged.
        self.assertEqual((self.home / 'seen').read_text().split(), ['pi/packages/plain/package-lock.json', 'pi/packages/plain/package.json'])
        self.assertEqual(self.git('diff', '--cached', '--name-only').split(), ['staged'])
        self.assertEqual(self.run_pkg('list'), 'plain 1.0.0\n')
        self.run_pkg('add', 'plain@1.0.0', fail='already installed')
        self.commit(text)
        self.assertEqual(self.git('show', '--name-only', '--format=').split(),
                         ['pi/packages/plain/package-lock.json', 'pi/packages/plain/package.json'])

        # An update that fails to switch returns to the committed version.
        before = self.state()
        (self.home / 'fail-switch').touch()
        self.run_pkg('add', 'plain', fail='highwind-switch failed')
        self.assertEqual(self.state(), before)
        self.run_pkg('remove', 'plain', fail='highwind-switch failed')
        self.assertEqual(self.state(), before)
        (self.home / 'fail-switch').unlink()
        self.assertIn('plain 1.1.0 (now 1.0.0)', self.run_pkg('add', 'plain'))

        self.commit(self.run_pkg('remove', 'plain'))
        self.assertEqual(self.run_pkg('list'), '')
        self.run_pkg('remove', 'plain', fail='not installed')
        self.assertEqual(self.git('status', '--porcelain'), ' M notes\nM  staged\n?? untracked\n')
        self.assertNotIn('POST', ' '.join(self.s.paths))

    def test_dependencies_and_pi_peers(self):
        before = self.state()
        text = self.run_pkg('add', '@scope/parent')
        self.assertIn('dependencies  1', text)
        self.assertIn('leaf (never run)', text)
        lock = json.loads((self.flake / 'pi/packages/@scope+parent/package-lock.json').read_text())['packages']
        # Pi's own package went, and with it what only that needed.
        self.assertEqual(set(lock), {'', 'node_modules/@scope/parent', 'node_modules/leaf'})
        self.assertEqual(lock['node_modules/leaf']['version'], '2.1.0')
        self.assertTrue(all(p['integrity'].startswith('sha512-') for name, p in lock.items() if name))
        self.assertEqual(lock['node_modules/@scope/parent']['dependencies'], {'leaf': '^2.0.0'})
        # Never committed, so removal leaves no trace at all. Another broken package blocks a switch, not --no-switch.
        (self.home / 'fail-build').touch()
        self.run_pkg('remove', '@scope/parent', fail='not a Pi package')
        self.assertEqual(self.run_pkg('list'), '@scope/parent 3.0.0\n')
        self.assertNotIn('git -C', self.run_pkg('remove', '@scope/parent', '--no-switch'))
        shutil.rmtree(self.flake / 'pi')
        self.assertEqual(self.state(), before)

    def test_refusals_restore(self):
        before = self.state()
        self.run_pkg('add', 'missing', fail='npm has no package missing')
        self.run_pkg('add', 'plain@7.0.0', fail='7.0.0')
        self.run_pkg('add', 'plain@^1.0.0', fail='exact version')
        self.run_pkg('add', 'git:github.com/x/y', fail='not an npm package name')
        self.run_pkg('add', '@earendil-works/pi-tui', fail='part of Pi')
        self.s.paths.clear()
        self.run_pkg('add', 'pi-tidy', fail='already manages')
        self.assertEqual(self.s.paths, [])
        publish(self.s, 'broken', '1.0.0', dependencies={'missing': '1'})
        self.run_pkg('add', 'broken', fail='could not resolve')
        self.assertFalse((self.home / 'switches').exists())
        (self.home / 'fail-build').touch()
        self.assertNotIn('pi-packages>', self.run_pkg('add', 'plain', fail='pi-pkg: this is not a Pi package'))
        self.assertFalse((self.home / 'switches').exists())
        (self.home / 'fail-build').unlink()
        (self.home / 'fail-switch').touch()
        self.run_pkg('add', 'plain', fail='highwind-switch failed')
        self.assertEqual(self.state(), before)


class Builder(unittest.TestCase):
    def build(self, *packages, reserved=(), managed=None):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        tmp = Path(tmp.name)
        specs = []
        for i, files in enumerate(packages):
            root = tmp / f'src{i}'
            for path, text in files.items():
                (root / path).parent.mkdir(parents=True, exist_ok=True)
                (root / path).write_text(text if isinstance(text, str) else json.dumps(text))
            specs.append(dict(name=f'pkg{i}', version='1.0.0', root=str(root)))
        (tmp / 'managed.js').write_text(managed or 'export default () => {}')
        spec = tmp / 'spec.json'
        spec.write_text(json.dumps(dict(pi=os.environ['TEST_PI_ROOT'], packages=specs, reserved=reserved,
                                        extensions={'managed.js': str(tmp / 'managed.js')})))
        out = tmp / 'out'
        proc = subprocess.run([os.environ['TEST_NODE'], os.environ['TEST_PI_BUILDER'], spec, out],
                              env=dict(HOME=str(tmp), TMPDIR=str(tmp), PATH=os.environ['PATH']), capture_output=True, text=True, timeout=90)
        if proc.returncode:
            return proc.stderr, out
        return json.loads((out / 'resources.json').read_text()), out

    def test_refusals(self):
        tool = TOOL % 'todo'
        self.assertIn('pi-pkg: pkg0 1.0.0 is not a Pi package', self.build({'package.json': {}, 'index.js': ''})[0])
        self.assertIn('registers the tool todo, which the harness already manages',
                      self.build({'package.json': {}, 'extensions/a.js': tool}, reserved=['todo'])[0])
        # Pi exits at startup for each of these, so a switch would leave the owner without Pi.
        error = self.build({'package.json': {}, 'extensions/a.js': tool}, managed=tool)[0]
        self.assertIn('Tool "todo" conflicts with', error)
        self.assertIn('pi-pkg: Pi would not start with this set of packages', error)
        self.assertIn('not-there', self.build({'package.json': {}, 'extensions/a.js': 'import "not-there"; export default () => {}'})[0])
        prompt = {'package.json': {}, 'prompts/same.md': 'text'}
        self.assertIn('the prompt /same comes from both pkg0 and pkg1', self.build(prompt, prompt)[0])

    def test_warnings(self):
        result, out = self.build({
            'package.json': {'pi': {'extensions': ['./good.js', './late.js', './gone.js'], 'skills': ['./skills'],
                                    'themes': ['./themes'], 'agents': ['./agents']}},
            'good.js': TOOL % 'bash',
            'late.js': 'export default pi => pi.on("session_start", () => { throw Error("LATE") })',
            'skills/single.md': '---\nname: single\ndescription: One file\n---\n',
            'skills/mute/SKILL.md': '---\nname: mute\n---\n',
            'themes/broken.json': '{',
        }, {'package.json': {}, 'prompts/only.md': 'text'})
        pkg = result['pkg0']
        self.assertEqual(pkg['tools'], ['bash'])
        self.assertEqual(pkg['skills'], ['single'])
        self.assertTrue((out / 'skills/pkg0/single/SKILL.md').exists())
        warnings = '\n'.join(pkg['warnings'])
        for part in ['./gone.js', 'pi.agents', 'LATE', "Pi's own bash tool", 'mute', 'broken.json']:
            self.assertIn(part, warnings)
        self.assertEqual(result['pkg1']['warnings'], [])
        self.assertEqual(json.loads((out / 'extensions/package.json').read_text())['pi']['extensions'], ['./pkg0/good.js', './pkg0/late.js'])


class Tools(unittest.TestCase):
    """Real Pi with the fixture package that nix/packages.nix built."""
    setUp = test_native.Native.setUp
    pi = test_native.Native.pi
    session = test_native.Native.session

    def link(self):
        tree = Path(os.environ['TEST_PI_PACKAGES'])
        (self.agent / 'extensions/pi-packages').symlink_to(tree / 'extensions')
        for name in ['skills', 'prompts', 'themes']:
            (self.agent / name).mkdir(exist_ok=True)
        (self.agent / 'skills/pi-packages').symlink_to(tree / 'skills')
        (self.agent / 'prompts/fixture-prompt.md').symlink_to(tree / 'prompts/fixture-prompt.md')

    def names(self, request):
        return {t['function']['name'] for t in request['tools']}

    def test_direct_tools_policy_and_resume(self):
        added = {'fixture_note', 'fixture_late'}
        plain = self.names(self.pi('--role', 'architect'))
        self.assertFalse(added & plain)
        path = self.session()

        # Added: usable in a session saved before, but nobody approved the call here.
        self.link()
        self.s.jobs = [('fixture_note', {})]
        start = len(self.s.requests)
        first = self.pi('--session', path, prompt='/fixture-prompt now')
        self.assertEqual(self.names(first), plain | added)
        self.assertIn('FIXTURE_SKILL', json.dumps(first))
        self.assertIn('FIXTURE_PROMPT now', json.dumps(first))
        self.assertNotIn('FIXTURE_ANSWER', json.dumps(self.s.requests[start:]))
        self.assertIn('fixture_note', json.dumps(self.s.requests[-1]))

        # Removed: the same session opens without them.
        (self.agent / 'extensions/pi-packages').unlink()
        self.assertEqual(self.names(self.pi('--session', path, prompt='next')), plain)

    def test_allowed_tool_runs(self):
        self.link()
        config = self.agent / 'extensions/pi-permission-system/config.json'
        rules = json.loads(config.read_text())
        rules['permission']['fixture_note'] = 'allow'
        config.write_text(json.dumps(rules))
        self.s.jobs = [('fixture_note', {})]
        self.pi('--role', 'architect')
        self.assertIn('FIXTURE_ANSWER', json.dumps(self.s.requests[-1]))

    def test_workers_get_none(self):
        self.link()
        run = subprocess.run

        def worker(*args, env, **kwargs):
            return run(*args, env=dict(env, PI_HERDR_AGENTS_SESSION='fixture'), **kwargs)
        test_native.subprocess.run = worker
        self.addCleanup(setattr, test_native.subprocess, 'run', run)
        self.assertFalse({'fixture_note', 'fixture_late'} & self.names(self.pi('--role', 'engineer')))
