"""Check edit scope with the real Pi read tool and a scripted provider across restarts."""
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import threading
import unittest

from delegation import Probe
from profiles import RUNTIME


class Tasks(Probe):
    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.server.history.append(req)
        self.respond(req, self.server.queue.pop(0) if self.server.queue else None, 'OK')


class Boundaries(unittest.TestCase):
    def test_ten_tasks_and_restart(self):
        with TemporaryDirectory() as tmp, ThreadingHTTPServer(('127.0.0.1', 0), Tasks) as server:
            work = Path(tmp, 'project')
            work.mkdir()
            agent = Path(tmp, '.pi/agent')
            agent.mkdir(parents=True)
            (agent / 'models.json').write_text(json.dumps({'providers': {'fixture': {
                'api': 'openai-completions', 'apiKey': 'offline', 'baseUrl': f'http://127.0.0.1:{server.server_port}/v1',
                'models': [{'id': 'lab', 'contextWindow': 272000}],
            }}}))
            (agent / 'settings.json').write_text(json.dumps({'cacheWarming': 'off', 'retry': {'enabled': False}}))
            transcript = Path(tmp, 'run.jsonl')
            env = dict(HOME=tmp, PATH=os.environ['PATH'], PI_OFFLINE='1')
            server.history = []
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.shutdown)
            names = [f'item-{i}' for i in range(10)]
            for i, name in enumerate(['prior', *names]):
                (work / name).write_text('a' * 3100 + f'BURIED_{name}!' + 'b' * 3100)
            server.queue = [('read', {'path': 'prior'}), ('todo_boundary', {'tasks': names}),
                            ('read', {'path': 'missing.txt'}), ('read', {'path': names[0]}),
                            ('todo_boundary', {'done': names[1], 'evidence': 'OUT_OF_ORDER'})]
            start = 0
            for stop in (0, 1, 3, 5, 10):
                for i in range(start, stop):
                    if i:
                        server.queue.append(('read', {'path': names[i]}))
                    server.queue.append(('todo_boundary', {'done': names[i], 'evidence': f'RECEIPT_{i} claimed'}))
                proc = subprocess.run([RUNTIME['pi'], '--session', str(transcript), '--mode', 'json', '--no-extensions',
                                       '-e', os.environ['TEST_TODO'], '--provider', 'fixture', '--model', 'lab',
                                       '--tools', 'read,todo_boundary', '--', 'OWNER_INVARIANT'],
                                      cwd=work, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
                self.assertEqual(proc.returncode, 0, proc.stderr[:300])
                self.assertFalse(server.queue)
                raw = transcript.read_text()
                entries = [json.loads(row) for row in raw.splitlines()]
                edits = [e['targetId'] for e in entries if e['type'] == 'context_edit']
                self.assertEqual(len(edits), stop)
                self.assertEqual(len(set(edits)), stop)
                visible = str(server.history[-1]['messages'])
                for needle in ['OWNER_INVARIANT', 'BURIED_prior!', 'missing.txt', 'first pending task']:
                    self.assertIn(needle, visible)
                if not stop:
                    self.assertIn('BURIED_item-0!', visible)
                for i in range(stop):
                    self.assertNotIn(f'BURIED_{names[i]}!', visible)
                    self.assertIn(f'BURIED_{names[i]}!', raw)
                    self.assertIn(f'RECEIPT_{i} claimed', visible)
                start = stop
