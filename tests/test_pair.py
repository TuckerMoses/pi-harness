import asyncio
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest

from delegation import Probe
import pair


class Conversation(Probe):
    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.server.history.append(req)
        answer = ['PRICE_UNITS?', 'WIRE_CENTS', 'ACCEPT_CENTS'][len(self.server.history) - 1]
        self.respond(req, None, answer)


class PairTest(unittest.TestCase):
    def test_addressing(self):
        job = pair.Exchange()
        for args in [('another', 0, 'frontend'), (job.id, 0, 'reviewer'), (job.id, 1, 'engineer')]:
            with self.assertRaises(ValueError):
                job.claim(*args)
        job.claim(job.id, 0, 'frontend')
        with self.assertRaises(ValueError):
            job.claim(job.id, 0, 'frontend')
        job.expires = 0
        with self.assertRaisesRegex(ValueError, 'expired'):
            job.claim(job.id, 1, 'engineer')

    def exercise(self, cancel=False):
        with TemporaryDirectory() as tmp, ThreadingHTTPServer(('127.0.0.1', 0), Conversation) as s:
            s.history = []
            agent = Path(tmp, 'agent')
            agent.mkdir()
            profiles = pair.participants()
            for role, profile in profiles.items():
                profile.update(model='fixture/' + role, effort='off')
            (agent / 'models.json').write_text(json.dumps({'providers': {'fixture': {
                'api': 'openai-completions', 'apiKey': 'fixture',
                'baseUrl': f'http://127.0.0.1:{s.server_port}/v1', 'models': [{'id': r} for r in profiles],
            }}}))
            (agent / 'AGENTS.md').write_text('GLOBAL_CANARY')
            env = dict(HOME=tmp, PATH=os.environ['PATH'], PI_OFFLINE='1', PI_CODING_AGENT_DIR=str(agent))
            receipts = []
            def approve(role, content):
                return not cancel or role == 'frontend'
            def record(key, role, answer, usage):
                receipts.append((key, role, answer, usage))
            threading.Thread(target=s.serve_forever, daemon=True).start()
            try:
                task = pair.discuss(profiles, Path(tmp), env, 'Show price', 'BACKEND_CANARY', approve, record)
                if cancel:
                    with self.assertRaisesRegex(RuntimeError, 'cancelled'):
                        asyncio.run(task)
                    self.assertEqual(len(s.history), 1)
                    return
                self.assertEqual(asyncio.run(task), 'ACCEPT_CENTS')
            finally:
                s.shutdown()
            self.assertEqual([r['model'] for r in s.history], ['frontend', 'engineer', 'frontend'])
            self.assertEqual(len({r[0] for r in receipts}), 3)
            self.assertFalse(any(req.get('tools') for req in s.history))
            self.assertNotIn('GLOBAL_CANARY', str(s.history))
            self.assertIn('PRICE_UNITS?', str(s.history[1]))
            self.assertIn('BACKEND_CANARY', str(s.history[1]))
            self.assertNotIn('BACKEND_CANARY', str(s.history[2]))
            self.assertIn('WIRE_CENTS', str(s.history[2]))
            self.assertTrue(any(m['role'] == 'assistant' and 'PRICE_UNITS?' in str(m)
                                for m in s.history[2]['messages']))

    def test_two_way_delivery(self):
        self.exercise()

    def test_cancel_before_forwarding(self):
        self.exercise(cancel=True)
