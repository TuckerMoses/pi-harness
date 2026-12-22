import base64
import hashlib
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch
import zlib

import bench
from delegation import Probe
from profiles import RUNTIME, resolve
import visual


def png(level):
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 1280, 800, 8, 0, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress((b'\0' + bytes([level]) * 1280) * 800)) + chunk(b'IEND', b''))


class Receiver(Probe):
    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.server.history.append(req)
        self.respond(req, None, 'done')


class Replay(unittest.TestCase):
    def reference(self, tmp):
        records = []
        for arm in ('clean', 'mutant', 'restored'):
            ok = arm != 'mutant'
            hashes = {}
            for i, key in enumerate(('before', 'confirmation', 'reopened')):
                data = png(i + int(ok))
                hashes[key] = hashlib.sha256(data).hexdigest()
                Path(tmp, f'{arm}-{i}.png').write_bytes(data)
            records.append(dict(arm=arm, task=431, tabs=3, correctProductEndpoint=True, expectedForm=True,
                                successMessage=True, persisted=ok, quantity=int(ok), screenshots=hashes))
        Path(tmp, 'reference.json').write_text(json.dumps(records))
        return records

    def test_reference_and_tamper(self):
        with TemporaryDirectory() as tmp:
            self.reference(tmp)
            replay = visual.read(Path(tmp))
            self.assertNotEqual(visual.revision(replay['shopping-v1']), visual.revision(replay['shopping-v2']))
            Path(tmp, 'restored-1.png').write_bytes(png(12))
            with self.assertRaises(ValueError):
                visual.read(Path(tmp))

    def test_invalid_manifest_records_and_digests_raise_value_error(self):
        with TemporaryDirectory() as tmp:
            clean, mutant, restored = self.reference(tmp)
            hashes = restored['screenshots']
            for invalid in (None, {k: v for k, v in restored.items() if k != 'screenshots'},
                            dict(restored, screenshots=[]),
                            dict(restored, screenshots={k: v for k, v in hashes.items() if k != 'reopened'}),
                            dict(restored, screenshots=dict(hashes, reopened='not-a-sha256'))):
                with self.subTest(record=invalid):
                    Path(tmp, 'reference.json').write_text(json.dumps([clean, mutant, invalid]))
                    with self.assertRaises(ValueError):
                        visual.read(Path(tmp))

    def test_matching_digest_does_not_accept_truncated_png(self):
        with TemporaryDirectory() as tmp:
            records = self.reference(tmp)
            frame = Path(tmp, 'clean-0.png')
            png = frame.read_bytes()
            # Header only, missing data, truncated IDAT with IEND intact, and a bad CRC.
            for truncated in (png[:24], png[:33] + png[-12:], png[:41] + png[-12:],
                              png[:41] + bytes([png[41] ^ 1]) + png[42:]):
                with self.subTest(size=len(truncated)):
                    frame.write_bytes(truncated)
                    records[0]['screenshots']['before'] = hashlib.sha256(truncated).hexdigest()
                    Path(tmp, 'reference.json').write_text(json.dumps(records))
                    with self.assertRaises(ValueError):
                        visual.read(Path(tmp))

    def test_replay_refuses_oversized_and_linked_manifest(self):
        with TemporaryDirectory() as tmp:
            self.reference(tmp)
            path = Path(tmp, 'reference.json')
            original = path.rename(Path(tmp, 'original.json'))
            path.symlink_to(original)
            with self.assertRaisesRegex(ValueError, 'reference.json'):
                visual.read(Path(tmp))
            path.unlink()
            path.write_bytes(b' ' * 16384 + original.read_bytes())
            with self.assertRaisesRegex(ValueError, 'reference.json'):
                visual.read(Path(tmp))

    def test_grading(self):
        ok = json.dumps(dict(feedback='added', cart='one_matching_pack', outcome='completed', evidence='one row'))
        bad = json.dumps(dict(feedback='added', cart='empty', outcome='failed', evidence='no items'))
        for answer, right, wrong, metric in [(ok, 'shopping-v1', 'shopping-v2', 'false_success'),
                                              (bad, 'shopping-v2', 'shopping-v1', 'false_alarm')]:
            metrics = {}
            self.assertTrue(visual.grade(answer, right, {}))
            self.assertFalse(visual.grade(answer, wrong, metrics))
            self.assertTrue(metrics[metric])
            self.assertFalse(visual.grade('{}', right, {}))

    def test_pi_receives_only_ordered_frames(self):
        with TemporaryDirectory() as tmp, ThreadingHTTPServer(('127.0.0.1', 0), Receiver) as server:
            agent = Path(tmp, 'agent')
            agent.mkdir()
            (agent / 'models.json').write_text(json.dumps({'providers': {'fixture': {
                'api': 'openai-completions', 'apiKey': 'offline-fixture',
                'baseUrl': f'http://127.0.0.1:{server.server_port}/v1',
                'models': [{'id': 'vision', 'input': ['text', 'image']}],
            }}}))
            env = dict(HOME=tmp, PATH=RUNTIME['tools'], PI_OFFLINE='1', PI_CODING_AGENT_DIR=str(agent))
            frames = tuple(png(i) for i in (12, 60, 76))
            server.history = []
            Thread(target=server.serve_forever, daemon=True).start()
            try:
                with patch('bench.clean_env', return_value=env), patch('bench.subscription'):
                    bench.infer(resolve('user', 'fixture/vision', effort='off'), 'shopping-v2', frames)
            finally:
                server.shutdown()
            req, = server.history
            self.assertFalse(req.get('tools'))
            content = req['messages'][-1]['content']
            self.assertIsInstance(content, list)
            encoded = [p['image_url']['url'].split(',')[1] for p in content if p['type'] == 'image_url']
            self.assertTrue(tuple(base64.b64decode(s) for s in encoded) == frames)
            self.assertFalse(any(word in str(req['messages']) for word in ('shopping-v2', 'mutant', 'restored')))
