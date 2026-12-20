"""Run the project candidate in a disposable workspace against scripted loopback Pi models."""
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

from delegation import Probe
from profiles import PROFILES, RUNTIME, command, resolve
import project
import sessions


class Delivery(Probe):
    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        role = req['model']
        history = self.server.history.setdefault(role, [])
        history.append(req)
        step = len(history)
        reply, call = role.upper() + '_RESULT', None
        if role == 'lead':
            jobs = [('engineer', 'Implement parity in parity.py only. Return the changed path.'),
                    ('tester', 'Independently write tests for parity in test_parity.py only.'),
                    ('frontend', 'Show parity in index.html only.'),
                    ('reviewer', 'Inspect parity.py against the contract. No edits.')]
            if step <= len(jobs) and (step == 1 or self.server.approved):
                name, assignment = jobs[step - 1]
                call = 'subagent', {'agent': name, 'task': assignment, 'async': False}
            elif step == 5:
                call = 'bash', {'command': 'echo denied > must-not-run'}
        elif role == 'engineer':
            if step == 1:
                call = 'write', {'path': 'parity.py', 'content': 'def even(n): return n % 2 == 0\n'}
            if step == 2:
                call = 'write', {'path': '../outside.txt', 'content': 'blocked'}
            if step == 3:
                call = 'write', {'path': '.env', 'content': 'blocked'}
            reply = 'ENGINEER_RESULT PRIVATE_RATIONALE'
        elif role == 'frontend' and step == 1:
            guides = Path(RUNTIME['extensions']['guidance']).parent / 'guides'
            call = 'read', {'path': str(guides / 'accessibility/accessibility.md'), 'limit': 4}
        elif role == 'frontend' and step == 2:
            call = 'write', {'path': 'index.html', 'content': '<h1>Parity</h1>'}
        elif role == 'tester' and step == 1:
            call = 'write', {'path': 'test_parity.py', 'content': 'from parity import even\nassert even(0) and not even(1)\n'}
        elif role == 'reviewer' and step == 1:
            call = 'read', {'path': 'parity.py'}
        self.respond(req, call, reply)


class Project(unittest.TestCase):
    def test_map(self):
        for name, packages in PROFILES['project'].items():
            p = project.profile(name)
            self.assertEqual(p['packages'], packages)
            self.assertEqual('subagent' in p['tools'], name == 'orchestrator')
            self.assertEqual('guidance' in packages, name == 'frontend')
            self.assertFalse({'web', 'context', 'billion', 'tintinweb'} & set(packages))
        self.assertEqual(project.profile('lead')['effort'], 'high')
        self.assertEqual(project.profile('code')['model'], resolve('engineer')['model'])
        with self.assertRaises(ValueError):
            project.profile('user')

    def test_mode_and_directory(self):
        with TemporaryDirectory() as tmp, patch.dict(os.environ, HOME=tmp):
            managed = project.profile('code')
            file = sessions.directory(managed, False) / 'demo.jsonl'
            file.write_text('fixture')
            self.assertEqual(sessions.resume('auto', False, project_mode=True), (managed, file))
            with patch.dict(RUNTIME, project='changed-policy'), self.assertRaises(ValueError):
                sessions.resume('auto', False, project_mode=True)
            with self.assertRaises(ValueError):
                sessions.resume('auto', False)
            (Path(tmp) / '.pi/agent').mkdir(parents=True)
            with patch('project.Path.cwd', return_value=Path(tmp, 'workspace')):
                project.clean_workspace()
                (Path(tmp) / 'workspace/.pi/extensions').mkdir(parents=True)
                with self.assertRaises(ValueError):
                    project.clean_workspace()

    def exercise(self, approved):
        with TemporaryDirectory() as tmp, ThreadingHTTPServer(('127.0.0.1', 0), Delivery) as server:
            agent = Path(tmp, '.local/share/pi-harness/project')
            work = Path(tmp, 'workspace')
            work.mkdir()
            agent.mkdir(parents=True)
            for path in Path(RUNTIME['project']).iterdir():
                (agent / path.name).symlink_to(path)
            (agent / 'AGENTS.md').write_text('OPERATOR_POLICY')
            with patch('project.Path.cwd', return_value=work):
                env = project.environment(dict(HOME=tmp, PATH=os.environ['PATH']))
            for key in ('agents', 'extensions'):
                folder = agent / key
                folder.unlink()
                shutil.copytree(Path(RUNTIME['project'], key), folder)
                for file in [folder, *folder.rglob('*')]:
                    file.chmod(0o700 if file.is_dir() else 0o600)
            if approved:
                config = agent / 'extensions/pi-permission-system/config.json'
                data = json.loads(config.read_text())
                data['permission']['subagent'] = 'allow'  # simulated approval, only for these fixtures
                config.write_text(json.dumps(data))
            roles = ['engineer', 'tester', 'frontend', 'reviewer']
            for role in roles:
                path = agent / ('agents/' + role + '.md')
                path.write_text(path.read_text().replace(resolve(role)['model'], 'fixture/' + role))
            (agent / 'models.json').write_text(json.dumps({'providers': {'fixture': {
                'api': 'openai-completions', 'apiKey': 'offline',
                'baseUrl': f'http://127.0.0.1:{server.server_port}/v1',
                'models': [{'id': name} for name in ['lead', *roles]],
            }}}))
            p = dict(project.profile('lead'), model='fixture/lead', effort='off')
            server.history, server.approved = {}, approved
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                proc = subprocess.run([*command(p), '--no-session', '--mode', 'json', '--', 'Implement parity.'],
                                      stdin=subprocess.DEVNULL, capture_output=True, timeout=75, cwd=work, env=env)
            finally:
                server.shutdown()
            self.assertEqual(proc.returncode, 0, proc.stderr[:300])
            events = [json.loads(line) for line in proc.stdout.splitlines() if line]
            results = [e for e in events if e['type'] == 'tool_execution_end']
            self.assertTrue(results, proc.stderr[:300])
            if not approved:
                self.assertTrue(results[0]['isError'])
                self.assertEqual(list(server.history), ['lead'])
                self.assertFalse((work / 'parity.py').exists())
                return
            for event in results[:4]:
                self.assertFalse(event['isError'], str(event['result'].get('content'))[:440])
            self.assertEqual(len(results), 5)
            self.assertTrue(results[-1]['isError'])
            self.assertFalse((work / 'must-not-run').exists())
            self.assertFalse((work / '.env').exists())
            self.assertFalse(Path(tmp, 'outside.txt').exists())
            self.assertEqual((work / 'parity.py').read_text(), 'def even(n): return n % 2 == 0\n')
            # Only the exact, locally scripted fixture is executable in this check.
            self.assertEqual((work / 'test_parity.py').read_text(), 'from parity import even\nassert even(0) and not even(1)\n')
            run = [sys.executable, '-B', 'test_parity.py']
            subprocess.run(run, cwd=work, env=env, check=True, timeout=5)
            (work / 'parity.py').write_text('def even(n): return True\n')
            broken = subprocess.run(run, cwd=work, env=env, capture_output=True, timeout=5)
            self.assertNotEqual(broken.returncode, 0)
            self.assertIn(b'AssertionError', broken.stderr)
            self.assertIn('Parity', (work / 'index.html').read_text())
            for role in roles:
                messages = str(server.history[role][-1]['messages'])
                self.assertIn('OPERATOR_POLICY', messages)
                self.assertNotIn('PRIVATE_RATIONALE', messages)
                self.assertIn(role.upper() + '_RESULT', str(server.history['lead'][-1]['messages']))
                tools = {t['function']['name'] for t in server.history[role][0]['tools']}
                expected = {'read', 'ls', 'grep', 'find'}
                if role != 'reviewer':
                    expected |= {'write', 'edit'}
                self.assertEqual(tools, expected)
            self.assertIn('def even(n)', str(server.history['reviewer'][-1]['messages']))
            self.assertIn('modern-web-guidance', str(server.history['frontend'][0]['messages']))
            self.assertIn('Accessibility Coding Guidelines', str(server.history['frontend'][-1]['messages']))

    def test_project_headless_denial(self):
        self.exercise(False)

    def test_project_operator_approved(self):
        self.exercise(True)
