"""Per-model prompt notes and edit counts. Scripted providers, no real inference."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import unittest
from unittest.mock import patch

import test_fold
import test_native
from profiles import PROFILES, RUNTIME, resolve

NOTES = {
    'sonnet': "When you report on your work, mention every change you made and anything important that failed, that you "
              "assumed, or that you didn't read or test. Only state as fact what your tool results show. Leave out routine steps.",
    'sol': 'Persist until the assigned task is complete. Do not end your turn while part of it is unfinished and an '
           'authorized next step within scope remains.',
}
SOL = NOTES['sol']
ASTRA = 'openai/gpt-6.3-astra'


def system(req):
    return '\n'.join(str(m['content']) for m in req['messages'] if m['role'] in ('system', 'developer'))


def tool(req):
    return sorted(json.dumps(t, sort_keys=True) for t in req['tools'])


class Base(unittest.TestCase):
    def fixture(self, name='test_context_baseline', **env):
        f = test_native.Native(name)
        self.addCleanup(f.doCleanups)
        with patch.dict(os.environ, env):
            f.setUp()
        return f

    def plain(self, **kwargs):
        return self.fixture(TEST_BASELINE=os.environ['TEST_NATIVE'], TEST_BASELINE_PROJECT=RUNTIME['project'], **kwargs)

    def without_notes(self, f):
        index = f.agent / 'extensions/pi-harness/index.ts'
        [path] = set(re.findall(r"readFileSync\('(/nix/store/[^']+/profiles\.json)'", index.read_text()))
        data = json.loads(Path(path).read_text())
        del data['modelNotes']
        copy = f.home / 'plain-profiles.json'
        copy.write_text(json.dumps(data))
        index.write_text(index.read_text().replace(path, str(copy)))

    def quiet(self, f):
        settings = f.agent / 'settings.json'
        settings.write_text(json.dumps(dict(json.loads(settings.read_text()), defaultProvider='openai',
                                            defaultModel='gpt-6-luna', lastChangelogVersion='1.10.0')))


class Notes(Base):
    def test_registry(self):
        self.assertEqual(PROFILES['modelNotes'], NOTES)
        self.assertLessEqual(set(PROFILES['modelNotes']), set(PROFILES['models']))

    def test_authority_is_unchanged(self):
        seen = []
        for strip in (False, True):
            f = self.plain()
            if strip:
                self.without_notes(f)
            sol, astra = f.pi('--role', 'engineer'), f.pi('--role', 'engineer', '--model', 'astra')
            policies = {e['data']['policy'] for p in (f.agent / 'sessions').rglob('*.jsonl')
                        for e in map(json.loads, p.read_text().splitlines()) if e.get('customType') == 'pi-harness:role/v1'}
            [policy] = policies
            config = (f.agent / 'extensions/pi-permission-system/config.json').read_text()
            clean = [system(r).replace(str(f.home), '') for r in (sol, astra)]
            seen.append((clean, tool(sol), tool(astra), policy, config))
        (noted, *with_notes), (bare, *without) = seen
        self.assertEqual(with_notes, without)
        self.assertEqual(noted[1], bare[1])  # No note: exactly the previous prompt.
        self.assertEqual(noted[0].replace('\n' + SOL, ''), bare[0])
        self.assertEqual((noted[0].count(SOL), bare[0].count(SOL)), (1, 0))
        # The built-in half of the fingerprint names capabilities and children only.
        roles = {k: dict(capabilities=v['capabilities'], children=v.get('children', [])) for k, v in PROFILES['roles'].items()}
        grants = json.dumps(dict(capabilities=PROFILES['capabilities'], roles=roles), sort_keys=True, separators=(',', ':'))
        self.assertIn(hashlib.sha256(grants.encode()).hexdigest(),
                      (Path(os.environ['TEST_NATIVE']) / 'index.ts').read_text())

    def test_model_and_role_commands(self):
        f = self.plain()
        self.quiet(f)
        fold = test_fold.Fold()
        self.addCleanup(fold.doCleanups)
        _, _, proc, expect = fold.start(f, 'general')  # Not a worker: its default may change here.

        def ask(answer, model, role, noted):
            f.s.answer = answer
            expect(answer, b'next\r')
            req = f.s.requests[-1]
            self.assertEqual(req['model'], model)
            self.assertIn(resolve(role)['prompt'], system(req))
            self.assertEqual(str(req['messages']).count(SOL), int(noted), answer)
        try:
            expect('general · gpt-6.2-sol · medium')
            ask('ANSWER_ONE', 'gpt-6.2-sol', 'general', True)
            expect('general · gpt-6.3-astra · medium', b'/model openai/gpt-6.3-astra\r')
            ask('ANSWER_TWO', 'gpt-6.3-astra', 'general', False)
            expect('Save general', b'/role model general sol high\r')
            expect('general · gpt-6.2-sol · high', b'\r')
            ask('ANSWER_THREE', 'gpt-6.2-sol', 'general', True)
            expect('architect · gpt-6.3-astra · high', b'/role architect\r')
            ask('ANSWER_FOUR', 'gpt-6.3-astra', 'architect', False)
            expect('tester · gpt-6.2-sol · medium', b'/role tester\r')
            ask('ANSWER_FIVE', 'gpt-6.2-sol', 'tester', True)
        finally:
            proc.terminate()
            proc.wait(timeout=8)

    def test_herdr_worker(self):
        f = self.fixture('test_native_fable', TEST_FABLE_NATIVE=os.environ['TEST_MIXED'])
        index = (f.agent / 'extensions/pi-harness/index.ts').read_text()
        [package] = set(re.findall(r"'(/nix/store/[^']+)/pi-extension/subagents/index\.ts'", index))
        for model, noted in [('sol', True), ('astra', False)]:
            path = f.home / f'worker-{model}.jsonl'
            proc = subprocess.run(
                [RUNTIME['pi'], '--mode', 'json', '--session', str(path), '-e',
                 package + '/maestro/adapters/pi/child/subagent-done.ts', '--model', PROFILES['models'][model],
                 '--thinking', 'medium', '--', 'Fix the parser'], cwd=f.work, capture_output=True, timeout=40,
                stdin=subprocess.DEVNULL, env=dict(HOME=str(f.home), TMPDIR=str(f.home), PATH=os.environ['PATH'],
                                                 PI_OFFLINE='1', PI_HERDR_AGENTS_SESSION=str(path), PI_SUBAGENT_AGENT='engineer'))
            self.assertTrue(f.s.requests, (proc.stderr[-900:], proc.stdout[-450:]))
            req = f.s.requests.pop()
            self.assertEqual(PROFILES['models'][model], 'openai/' + req['model'])
            self.assertIn('subagent_done', str(tool(req)))
            self.assertIn(resolve('engineer')['prompt'], system(req))
            self.assertEqual(system(req).count(SOL), int(noted))

    def test_claude_bridge(self):
        from test_fable import fixture_cli
        f = self.fixture('test_native_fable')
        cli = f.home / '.local/bin/claude'
        fixture_cli(cli, native=True)
        # Record everything the bridge hands to the CLI, by flag or by control request.
        code = cli.read_text()
        cli.write_text(code.replace('    req=json.loads(line)\n', "    req=json.loads(line)\n"
                                    "    with Path.home().joinpath('received').open('a') as log: log.write(json.dumps([args,req])+'\\n')\n"))
        self.assertNotEqual(cli.read_text(), code)
        for model, noted in [('sonnet', True), ('opus', False)]:
            received = f.home / 'received'
            received.unlink(missing_ok=True)
            subprocess.run([RUNTIME['pi'], '--mode', 'json', '--role', 'engineer', '--model', model, '--thinking', 'medium',
                            '--', 'Fix the parser'], cwd=f.work, capture_output=True, timeout=40, stdin=subprocess.DEVNULL,
                           env=dict(HOME=str(f.home), TMPDIR=str(f.home), PATH=os.environ['PATH'], PI_OFFLINE='1'))
            text = received.read_text()
            self.assertIn(resolve('engineer')['prompt'], text)
            self.assertEqual(NOTES['sonnet'] in text, noted)
            self.assertNotIn(SOL, text)


class Edits(Base):
    def setUp(self):
        self.f = self.plain()
        self.store = self.f.home / '.local/state/pi-harness/edit-counts.sqlite'

    def run_jobs(self, *jobs, role='engineer', **kwargs):
        self.f.s.jobs = list(jobs)
        self.f.pi('--role', role, '--model', 'astra', **kwargs)
        self.assertEqual(self.f.s.jobs, [])

    def rows(self):
        with closing(sqlite3.connect(self.store)) as db:
            return {row[0]: row[1:] for row in db.execute('SELECT * FROM edits')}

    @staticmethod
    def edit(path, old, new='NEW_TEXT'):
        return 'edit', {'path': path, 'edits': [{'oldText': old, 'newText': new}]}

    def test_counts(self):
        work = self.f.work
        (work / 'known_file').write_text('OLD_TEXT')
        self.run_jobs(self.edit('known_file', 'WRONG_TEXT'), self.edit('known_file', 'WRONG_TEXT'),
                      self.edit('./known_file', 'OLD_TEXT'),        # Fixes both failures above.
                      ('edit', {'path': 'known_file'}),             # Malformed: never runs, still a failure.
                      ('write', {'path': 'other_file', 'content': 'PRIVATE_CONTENT'}),
                      self.edit('missing_file', 'OLD_TEXT'),
                      ('write', {'path': 'refused.key', 'content': 'x'}),  # Refused by permissions.
                      ('read', {'path': 'absent'}))
        self.assertEqual((work / 'known_file').read_text(), 'NEW_TEXT')
        self.assertFalse((work / 'refused.key').exists())
        self.assertEqual(self.rows(), {ASTRA: (6, 4, 2)})
        # A later turn does not fix an earlier failure, and a role refusal is not a failure.
        self.f.s.jobs = [('write', {'path': 'missing_file', 'content': 'x'})]
        self.f.pi('--session', self.f.session())
        self.assertEqual(self.rows(), {ASTRA: (7, 4, 2)})
        self.run_jobs(('write', {'path': 'forbidden', 'content': 'x'}), role='reviewer')
        self.assertFalse((work / 'forbidden').exists())
        self.assertEqual(self.rows(), {ASTRA: (7, 4, 2)})
        self.assertEqual(self.store.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.store.parent.stat().st_mode & 0o777, 0o700)
        raw = b''.join(p.read_bytes() for p in self.store.parent.iterdir())
        for private in (b'_file', b'_TEXT', b'PRIVATE', b'refused', b'parser', b'Could not', str(work).encode()):
            self.assertNotIn(private, raw)

    def test_concurrent_sessions(self):
        self.f.s.jobs = [('write', {'path': f'page{i}', 'content': 'x'}) for i in range(24)]
        env = dict(HOME=str(self.f.home), TMPDIR=str(self.f.home), PATH=os.environ['PATH'], PI_OFFLINE='1')
        procs = [subprocess.Popen([RUNTIME['pi'], '--mode', 'json', '--role', 'engineer', '--model', 'astra', '--', 'go'],
                                  env=env, cwd=self.f.work, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL) for _ in range(4)]
        for proc in procs:
            self.assertEqual(proc.wait(timeout=60), 0)
        self.assertEqual(len(list(self.f.work.glob('page*'))), 24)
        self.assertEqual(self.rows(), {ASTRA: (24, 0, 0)})

    def test_bad_store_never_blocks(self):
        folder, target = self.store.parent, self.f.home / 'elsewhere'
        folder.mkdir(parents=True, mode=0o700)

        def works(name):
            self.run_jobs(('write', {'path': name, 'content': 'WRITTEN'}))
            self.assertEqual((self.f.work / name).read_text(), 'WRITTEN')
        self.store.write_text('not a database, ' * 400)
        works('damaged')
        self.assertIn('not a database', self.store.read_text())
        self.store.unlink()
        target.write_text('')
        self.store.symlink_to(target)
        works('linked')
        self.assertEqual(target.read_text(), '')
        self.store.unlink()
        os.mkfifo(self.store)
        works('pipe')
        self.store.unlink()
        folder.chmod(0o500)
        works('unwritable')
        folder.chmod(0o700)
        works('repaired')
        self.assertEqual(self.rows(), {ASTRA: (1, 0, 0)})
        with closing(sqlite3.connect(self.store, isolation_level=None)) as db:
            db.execute('BEGIN EXCLUSIVE')
            works('locked')
            db.execute('ROLLBACK')
        self.assertEqual(self.rows(), {ASTRA: (1, 0, 0)})

    def test_role_model_list(self):
        self.quiet(self.f)

        def listing(present):
            fold = test_fold.Fold()
            self.addCleanup(fold.doCleanups)
            _, screen, proc, expect = fold.start(self.f, 'reviewer')
            try:
                expect('reviewer · gpt-6.2-sol · high')
                expect('Undo: /role model reset ROLE', b'/role model list\r')
                if present:
                    expect('Edits by astra: 2 tried, 1 failed, 1 of those fixed in the same turn')
                self.assertEqual('\n'.join(screen.display).count('Edits by'), int(present))
            finally:
                proc.terminate()
                proc.wait(timeout=8)
        listing(False)
        (self.f.work / 'a').write_text('OLD')
        self.run_jobs(self.edit('a', 'WRONG'), self.edit('a', 'OLD'))
        requests = len(self.f.s.requests)
        listing(True)
        self.assertEqual(len(self.f.s.requests), requests)
        self.store.write_text('damaged ' * 400)
        listing(False)


if __name__ == '__main__':
    unittest.main()
