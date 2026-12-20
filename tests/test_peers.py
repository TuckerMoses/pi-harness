"""Negative control: a transport reply from a busy worker isn't a model reply."""
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import threading
from http.server import ThreadingHTTPServer
import unittest

from delegation import Probe
from profiles import command, resolve


class Peers(Probe):
    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        s = self.server
        model = req['model']
        s.history.append(model)
        messages = req['messages']
        latest = str(messages[-1]['content'])
        call, text = None, 'done'
        tools = sorted(t['function']['name'] for t in req.get('tools', []))
        if len(s.history) > 20:
            s.errors.append('turn limit exceeded')
        elif model == 'lead':
            if any(marker in str(messages) for marker in ['WIRE_QUESTION', 'WIRE_ANSWER']):
                s.errors.append('lead observed the private payload')
            if len(s.history) == 1:
                call = 'subagent', {'agent': 'backend', 'task': 'Confirm the API contract', 'async': True}
            elif s.history.count('lead') == 2:
                call = 'subagent', {'agent': 'frontend', 'task': 'Confirm the API contract', 'async': False}
            elif 'BUSY_REFUSAL' in str(messages):
                s.completed = True
        elif tools != ['intercom']:
            s.errors.append('unexpected child capabilities: ' + str(tools))
        elif model == 'frontend':
            if s.sent:
                s.finished.set()
                if 'non-interactive mode and cannot respond' not in latest:
                    s.errors.append('unexpected headless behavior: ' + latest[:300])
                text = 'BUSY_REFUSAL'
            else:
                # In this two-worker fixture the sole other live peer must match
                # both the job scope and the working directory. No fuzzy names.
                s.ready.wait(3)
                s.sent = True
                call = 'intercom', {'action': 'ask', 'cwd': '.', 'message': 'WIRE_QUESTION: units?'}
        else:
            if s.history.count('backend') > 1:
                s.ready.set()
            if 'WIRE_QUESTION' in str(messages):
                s.errors.append('unexpected injection into busy headless peer')
            elif not s.finished.wait(.35):
                call = 'intercom', {'action': 'list'}
        self.respond(req, call, text)


class TestPeers(unittest.TestCase):
    def test_busy_noninteractive_intercom_refusal(self):
        with TemporaryDirectory() as tmp, ThreadingHTTPServer(('127.0.0.1', 0), Peers) as s:
            s.ready, s.finished = threading.Event(), threading.Event()
            s.completed = s.sent = False
            s.history, s.errors = [], []
            agent = Path(tmp, 'agent')
            work = Path(tmp, 'work')
            work.mkdir()
            for directory in ['agents', 'extensions/subagent', 'intercom']:
                (agent / directory).mkdir(parents=True)
            (agent / 'extensions/subagent/config.json').write_text(json.dumps({
                'intercomBridge': {'mode': 'off'}, 'toolActivation': 'eager',
            }))
            (agent / 'settings.json').write_text('{"retry":{"enabled":false}}')
            (agent / 'models.json').write_text(json.dumps({'providers': {'fixture': {
                'api': 'openai-completions', 'apiKey': 'fixture',
                'baseUrl': f'http://127.0.0.1:{s.server_port}/v1',
                'models': [{'id': name} for name in ('lead', 'frontend', 'backend')],
            }}}))
            for name in ('frontend', 'backend'):
                (agent / f'agents/{name}.md').write_text(f'''---
name: {name}
description: Test a contract
model: fixture/{name}
thinking: off
tools: intercom
extensions: {os.environ['TEST_INTERCOM']}
inheritSkills: false
allowNestedSubagents: false
---
Communicate with the other worker about units. Return only the result marker.
''')
            env = dict(HOME=tmp, PATH=os.environ['PATH'], PI_OFFLINE='1', PI_CODING_AGENT_DIR=str(agent),
                       PI_INTERCOM_SCOPE_ID='private-test-job', PI_INTERCOM_ASK_TIMEOUT_MS='4000')
            cmd = command(resolve('lead', 'fixture/lead', ['nicobailon'], 'off'))
            threading.Thread(target=s.serve_forever, daemon=True).start()
            try:
                proc = subprocess.run([*cmd, '--mode', 'json', '--no-session', 'Confirm contract'],
                                      env=env, cwd=work, capture_output=True, timeout=30, stdin=subprocess.DEVNULL)
            finally:
                s.shutdown()
            self.assertTrue(s.completed and s.finished.is_set() and not s.errors,
                            (s.errors[:3], s.history, proc.stderr[:280]))
