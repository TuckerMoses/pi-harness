"""Use Pi's documented RPC prompt path to steer one running child. Nix sandbox only."""
import json
import os
from pathlib import Path
import queue
import subprocess
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer

from delegation import Probe
from profiles import RUNTIME, command, resolve


class Steering(Probe):
    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        server = self.server
        server.history.append(req['model'])
        call, text = None, 'done'
        if req['model'] in ('worker', 'gpt-6-luna'):
            server.started.set()
            if 'OWNER_UPDATE' in str(req['messages']):
                server.consumed.set()
                text = 'completed after steering'
            elif not server.stop.is_set() and len(server.history) < 20:
                time.sleep(0.35)
                call = 'read', {'path': 'fixture.txt'}
        elif len(server.history) == 1:
            name = 'scout' if server.native else 'probe'
            call = 'subagent', {'agent':name, 'task':'Inspect fixture.txt', 'async':True}
        elif not server.consumed.is_set() and 'OWNER_UPDATE' in str(req['messages']):
            server.relay.set()
        self.respond(req, call, text)


class TestSteer(unittest.TestCase):
    def test_owner_to_worker(self):
        self.exercise(False)

    def test_native_owner_to_worker(self):
        self.exercise(True)

    def exercise(self, native):
        with tempfile.TemporaryDirectory() as tmp, ThreadingHTTPServer(('127.0.0.1',0), Steering) as server:
            server.history = []
            server.native = native
            server.stop, server.started, server.consumed, server.relay = [threading.Event() for _ in range(4)]
            if native:
                from test_native import stage
                stage(Path(tmp), server.server_port, approved=True)
            else:
                agent = Path(tmp, '.pi/agent')
                (agent/'agents').mkdir(parents=True)
                (agent/'agents/probe.md').write_text('''---
name: probe
description: read one fixture
model: fixture/worker
tools: read
extensions: []
skills: []
---
Inspect fixture.txt, then wait for the owner's update.
''')
                (agent/'models.json').write_text(json.dumps({'providers': {'fixture': {
                    'api':'openai-completions', 'apiKey':'offline-fixture',
                    'baseUrl':f'http://127.0.0.1:{server.server_port}/v1',
                    'models':[{'id':'parent'}, {'id':'worker'}]}}}))
            work = Path(tmp,'work')
            work.mkdir()
            (work/'fixture.txt').write_text('READ_OK')
            env = dict(HOME=tmp, PATH=os.environ['PATH'], PI_OFFLINE='1')
            cmd = [RUNTIME['pi']] if server.native else command(resolve('lead','fixture/parent',['nicobailon'],'off'))
            threading.Thread(target=server.serve_forever, daemon=True).start()
            proc = subprocess.Popen([*cmd,'--mode','rpc'], cwd=work, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
            events = queue.Queue()
            def listen():
                for line in proc.stdout:
                    events.put(json.loads(line))
            thread = threading.Thread(target=listen, daemon=True)
            thread.start()
            def send(key, message):
                proc.stdin.write(json.dumps(dict(type='prompt', id=key, message=message)).encode()+b'\n')
                proc.stdin.flush()
            try:
                send('launch', 'Coordinate the project' if server.native else 'Start the probe')
                run = None
                deadline = time.monotonic() + 20
                while time.monotonic() < deadline:
                    event = events.get(timeout=15)
                    if event['type'] == 'tool_execution_end':
                        result = event['result']
                        self.assertFalse(event['isError'], str(result)[:400])
                        run = result['details'].get('asyncId') or result['details'].get('id')
                        self.assertTrue(run, str(result)[:620])
                    if event['type'] == 'agent_settled':
                        break
                self.assertTrue(run)
                self.assertTrue(server.started.wait(10), str(server.history))
                send('steer', f'/subagents-steer {run} OWNER_UPDATE')
                self.assertTrue(server.consumed.wait(8), str(server.history))
                self.assertFalse(server.relay.is_set())
            finally:
                server.stop.set()
                proc.stdin.close()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
                thread.join(2)
                proc.stdout.close()
                server.shutdown()
