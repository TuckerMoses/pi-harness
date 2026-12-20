import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
from http.server import ThreadingHTTPServer
import subprocess
import unittest
from unittest.mock import patch

from delegation import Probe
from profiles import command, resolve, team_profile
import sessions


class Memory(Probe):
    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.server.history.append(req)
        self.respond(req, None, 'initial-answer' if len(self.server.history) == 1 else 'finished')


class TestSessions(unittest.TestCase):
    def test_resume_identity(self):
        with TemporaryDirectory() as tmp, patch.dict(os.environ, HOME=tmp):
            base = resolve('scout', 'sol', ['codemode'], 'medium')
            path = sessions.directory(base, False) / 'example.jsonl'
            path.write_text('nonempty')
            team = sessions.directory(team_profile(), True) / 'team.jsonl'
            team.write_text('other')
            self.assertEqual(sessions.resume('auto', False), (base, path))
            self.assertEqual(sessions.resume('auto', True), (team_profile(), team))
            with self.assertRaises(ValueError):
                sessions.resume('code', False)
            with patch('sessions.Path.cwd', return_value=Path(tmp, 'other')):
                with self.assertRaises(ValueError):
                    sessions.resume('auto', False)
            metadata = path.parent / 'profile.json'
            settings = json.loads(metadata.read_text())
            settings['packages'] = []
            metadata.write_text(json.dumps(settings))
            with self.assertRaisesRegex(ValueError, 'definition changed'):
                sessions.resume('scout', False)

    def test_actual_pi_transcript(self):
        with TemporaryDirectory() as tmp, patch.dict(os.environ, HOME=tmp), \
                ThreadingHTTPServer(('127.0.0.1', 0), Memory) as endpoint:
            endpoint.history = []
            agent = Path(tmp, 'agent')
            agent.mkdir()
            (agent / 'models.json').write_text(json.dumps({'providers': {'fixture': {
                'api': 'openai-completions', 'apiKey': 'offline', 'models': [{'id': 'test'}],
                'baseUrl': f'http://127.0.0.1:{endpoint.server_port}/v1',
            }}}))
            threading.Thread(target=endpoint.serve_forever, daemon=True).start()
            profile = resolve('review', 'fixture/test', effort='off')
            env = dict(HOME=tmp, PATH=os.environ['PATH'], PI_OFFLINE='1', PI_CODING_AGENT_DIR=str(agent))
            try:
                for step in (1, 2):
                    args = ['--session-dir', str(sessions.directory(profile, False)), '--mode', 'json']
                    if step == 2:
                        profile, transcript = sessions.resume('review', False)
                        args += ['--session', str(transcript)]
                    result = subprocess.run([*command(profile), *args, '--', f'message-{step}'],
                        env=env, cwd=Path.cwd(), capture_output=True, stdin=subprocess.DEVNULL, timeout=15)
                    self.assertEqual(result.returncode, 0, result.stderr[:230])
            finally:
                endpoint.shutdown()
            self.assertEqual(len(endpoint.history), 2)
            self.assertIn('initial-answer', str(endpoint.history[-1]['messages']))
            self.assertIn('message-2', str(endpoint.history[-1]['messages']))
