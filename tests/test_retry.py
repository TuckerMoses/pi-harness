"""Prove Pi's real one-shot settings suppress both automatic retry layers."""
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import bench
from profiles import resolve


class Busy(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.server.requests.append(req)
        self.send_response(503)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(b'{"error":{"message":"temporarily unavailable"}}')


class RetryTest(unittest.TestCase):
    def test_transient_error_is_not_retried(self):
        with TemporaryDirectory() as tmp, ThreadingHTTPServer(('127.0.0.1', 0), Busy) as server:
            server.requests = []
            work = Path(tmp, 'empty')
            work.mkdir()
            agent = Path(tmp, 'agent')
            agent.mkdir()
            (agent / 'models.json').write_text(json.dumps({'providers': {'fixture': {
                'api': 'openai-completions', 'apiKey': 'fixture', 'models': [{'id': 'test'}],
                'baseUrl': f'http://127.0.0.1:{server.server_port}/v1',
            }}}))
            (agent / 'AGENTS.md').write_text('PRIVATE_INSTRUCTION_CANARY')
            env = dict(PI_CODING_AGENT_DIR=str(agent), HOME=tmp, PATH=os.environ['PATH'])
            profile = resolve('engineer', 'fixture/test', effort='off')
            cmd = bench.one_shot_command(profile, work, 'Check availability')
            with self.assertRaises(ValueError):
                bench.one_shot_command(profile, work, 'Should reject nonempty directories')
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                proc = subprocess.run(cmd, cwd=work, env=env, stdin=subprocess.DEVNULL,
                                      timeout=15, capture_output=True)
            finally:
                server.shutdown()
            self.assertEqual(len(server.requests), 1, proc.stderr[:200])
            self.assertFalse(server.requests[0].get('tools'))
            self.assertNotIn('PRIVATE_INSTRUCTION_CANARY', str(server.requests))
            self.assertNotIn(b'auto_retry_start', proc.stdout)
            with self.assertRaises(RuntimeError):
                bench.extract(proc.stdout, profile['model'])
