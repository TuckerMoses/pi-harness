"""Run the rendered policy against an in-process local fixture, never a real provider."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer

from delegation import Probe
from profiles import RUNTIME, command, resolve, team_profile, team_environment


class Plan(Probe):
    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.server.history.append(req['model'])
        tools = sorted(t['function']['name'] for t in req.get('tools', []))
        self.server.tools[req['model']] = tools
        call = None
        text = 'done'
        if len(self.server.history) == 1:
            call = 'subagent', {'agent': 'scout', 'task': 'Read fixture.txt', 'async': False}
        elif req['model'] == 'scout':
            self.server.instructions = 'GLOBAL_POLICY_MARKER' in str(req['messages'])
            if 'READ_OK' in str(req['messages']):
                text = 'CHILD_OK'
            elif len(self.server.history) < 4:
                call = 'read', {'path':'fixture.txt'}
        elif 'CHILD_OK' in str(req['messages']):
            self.server.received = True
        self.respond(req, call, text)


class TestTeam(unittest.TestCase):
    def exercise(self, approved):
        with tempfile.TemporaryDirectory() as tmp, ThreadingHTTPServer(('127.0.0.1',0), Plan) as server:
            server.history, server.tools = [], {}
            server.instructions = server.received = False
            agent, work = Path(tmp,'.local/share/pi-harness/team'), Path(tmp,'work')
            agent.mkdir(parents=True)
            work.mkdir()
            (work/'fixture.txt').write_text('READ_OK')
            (agent/'AGENTS.md').write_text('GLOBAL_POLICY_MARKER')
            for path in Path(RUNTIME['team']).iterdir():
                (agent/path.name).symlink_to(path)
            env = team_environment(dict(HOME=tmp, PATH=os.environ['PATH']))
            # Only the fixture's model and approval decision differ from the HM links.
            for key in ('agents', 'extensions'):
                (agent/key).unlink()
                shutil.copytree(Path(RUNTIME['team'],key), agent/key)
                for p in [agent/key, *(agent/key).rglob('*')]:
                    p.chmod(0o700 if p.is_dir() else 0o600)
            scout = agent/'agents/scout.md'
            scout.write_text(scout.read_text().replace(resolve('scout')['model'], 'fixture/scout'))
            if approved:
                # Simulate an operator pre-approving only this controlled fixture.
                config = agent/'extensions/pi-permission-system/config.json'
                data = json.loads(config.read_text())
                data['permission']['subagent'] = 'allow'
                config.write_text(json.dumps(data))
            (agent/'models.json').write_text(json.dumps({'providers':{'fixture':{
                'api':'openai-completions','apiKey':'offline-fixture',
                'baseUrl':f'http://127.0.0.1:{server.server_port}/v1',
                'models':[{'id':'lead'},{'id':'scout'}]}}}))
            profile = dict(team_profile(), model='fixture/lead', effort='off')
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                proc = subprocess.run([*command(profile), '--no-session','--mode','json','Inspect fixture'],
                                      stdin=subprocess.DEVNULL, capture_output=True, timeout=35, cwd=work, env=env)
            finally:
                server.shutdown()
            self.assertEqual(proc.returncode, 0, proc.stderr[:350])
            self.assertIn('subagent', server.tools['lead'])
            events = [json.loads(line) for line in proc.stdout.split(b'\n') if line]
            result = next(e for e in events if e['type'] == 'tool_execution_end')
            if not approved:
                self.assertTrue(result['isError'])
                self.assertNotIn('scout', server.history)
            else:
                self.assertTrue(server.received, str(result['result'].get('content'))[:400])
                self.assertEqual(server.tools['scout'], ['find','grep','ls','read'])
                self.assertTrue(server.instructions)

    def test_unattended_launch_is_denied(self):
        self.exercise(False)

    def test_approved_launch(self):
        self.exercise(True)
