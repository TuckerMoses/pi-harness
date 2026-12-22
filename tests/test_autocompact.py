"""/autocompact changes Pi's own settings and the running session. No real inference."""
import asyncio
import json
import os
from pathlib import Path
import unittest

import test_native
from profiles import RUNTIME

OPUS = 'claude-bridge/claude-opus-5-6'
SONNET = 'claude-bridge/claude-sonnet-5-6'


class Autocompact(unittest.TestCase):
    def setUp(self):
        self.f = test_native.Native('test_native_fable')
        self.addCleanup(self.f.doCleanups)
        self.f.setUp()
        (self.f.agent / 'extensions/autocompact.ts').symlink_to(os.environ['TEST_AUTOCOMPACT'])
        self.settings = self.f.agent / 'settings.json'
        self.settings.write_text(json.dumps(dict(json.loads(self.settings.read_text()),
                                                 compaction={'keepRecentTokens': 0}, unrelated='keep')))

    def talk(self, path, *messages):
        """Send RPC prompts in one session; return notifications and compaction reasons."""
        async def run():
            proc = await asyncio.create_subprocess_exec(
                RUNTIME['pi'], '--mode', 'rpc', '--session', str(path), cwd=self.f.work,
                env=dict(HOME=str(self.f.home), TMPDIR=str(self.f.home), PATH=os.environ['PATH'], PI_OFFLINE='1'),
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
            notes, compactions = [], []
            try:
                for message in messages:
                    proc.stdin.write(json.dumps(dict(type='prompt', message=message)).encode() + b'\n')
                    await proc.stdin.drain()
                    end = 'response' if message.startswith('/') else 'agent_settled'
                    while True:
                        event = json.loads(await proc.stdout.readline())
                        if event.get('method') == 'notify':
                            notes.append(event['message'])
                        if event['type'] == 'compaction_start':
                            compactions.append(event['reason'])
                        if event['type'] == end:
                            break
            finally:
                proc.terminate()
                await proc.wait()
            return '\n'.join(notes), compactions
        return asyncio.run(asyncio.wait_for(run(), 30))

    def overrides(self):
        return json.loads(self.settings.read_text())['compaction'].get('modelOverrides')

    def test_set_list_and_reset(self):
        self.f.pi()  # The first launch fills in missing limits.
        path = self.f.session()
        limit = {'reserveTokens': 650000}
        self.assertEqual(self.overrides(), {OPUS: limit, SONNET: limit})
        notes, _ = self.talk(path, '/autocompact')
        self.assertIn('opus: compacts at 350k of 1M\n', notes)
        self.assertIn('fable: compacts at 184k of 200k', notes)
        for bad in ('opus 2m', 'opus 5k', 'opus lots', 'gpt 100k', 'fable 350k', 'opus'):
            before = self.settings.read_text()
            notes, _ = self.talk(path, '/autocompact ' + bad)
            self.assertIn('Error', notes)
            self.assertEqual(self.settings.read_text(), before)
        self.talk(path, '/autocompact opus 500k', '/autocompact sol 100k')
        self.f.pi()  # A later launch keeps the operator's choice.
        self.assertEqual(self.overrides()[OPUS], {'reserveTokens': 500000})
        self.talk(path, '/autocompact opus reset', '/autocompact sol reset')
        self.assertEqual(self.overrides(), {OPUS: limit, SONNET: limit})
        self.assertEqual(json.loads(self.settings.read_text())['unrelated'], 'keep')

    def test_running_session_uses_new_limit(self):
        self.f.pi()
        path = Path(self.f.session())
        rows = list(map(json.loads, path.read_text().splitlines()))
        last = next(r['message'] for r in reversed(rows) if r.get('message', {}).get('role') == 'assistant')
        last['usage'].update(input=190000, totalTokens=190010)
        path.write_text(''.join(json.dumps(r) + '\n' for r in rows))
        original = path.read_text()
        self.assertEqual(self.talk(path, 'continue')[1], [])
        path.write_text(original)
        self.assertEqual(self.talk(path, '/autocompact sol 100k', 'continue')[1], ['threshold'])

    def test_long_file_lists_are_dropped(self):
        self.f.pi()
        path = Path(self.f.session())
        tail = json.loads(path.read_text().splitlines()[-1])
        reads = '\n'.join(f'src/read-{i}.ts' for i in range(400))
        summary = f'KEPT_SUMMARY\n\n<read-files>\n{reads}\n</read-files>\n\n<modified-files>\nsrc/short.ts\n</modified-files>'
        with path.open('a') as f:
            f.write(json.dumps(dict(type='compaction', id='cef0343a', firstKeptEntryId='cef0343a',
                                    tokensBefore=90000, summary=summary, parentId=tail['id'],
                                    timestamp=tail['timestamp'])) + '\n')
        request = str(self.f.pi('--session', str(path)))
        self.assertIn('KEPT_SUMMARY', request)
        self.assertIn('src/short.ts', request)
        self.assertNotIn('src/read-1.ts', request)
        # The next compaction must not summarize the old list again either.
        rows = list(map(json.loads, path.read_text().splitlines()))
        last = next(r['message'] for r in reversed(rows) if r.get('message', {}).get('role') == 'assistant')
        last['usage'].update(input=190000, totalTokens=190010)
        path.write_text(''.join(json.dumps(r) + '\n' for r in rows))
        before = len(self.f.s.requests)
        self.assertEqual(self.talk(path, '/autocompact sol 100k', 'continue')[1], ['threshold'])
        later = str(self.f.s.requests[before:])
        self.assertIn('KEPT_SUMMARY', later)
        self.assertNotIn('src/read-1.ts', later)

    def test_split_turn_gets_one_summary(self):
        # Pi would summarize the current turn and the history before it separately, then join the two.
        self.f.pi(prompt='OWNER_DECISION use SQLite')
        path = Path(self.f.session())
        self.f.s.jobs = [('read', {'path': 'missing'})]
        self.f.pi('--session', str(path), '--model', 'astra', prompt='CURRENT_TURN')
        before = len(self.f.s.requests)
        self.f.s.answer = 'ONE_SUMMARY'

        async def compact():
            proc = await asyncio.create_subprocess_exec(
                RUNTIME['pi'], '--mode', 'rpc', '--session', str(path), cwd=self.f.work,
                env=dict(HOME=str(self.f.home), TMPDIR=str(self.f.home), PATH=os.environ['PATH'], PI_OFFLINE='1'),
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
            try:
                proc.stdin.write(b'{"type":"compact"}\n')
                await proc.stdin.drain()
                while (event := json.loads(await proc.stdout.readline()))['type'] != 'response':
                    pass
                self.assertTrue(event['success'], event)
            finally:
                proc.terminate()
                await proc.wait()
        asyncio.run(asyncio.wait_for(compact(), 30))
        [request] = self.f.s.requests[before:]
        text = str(request['messages'])
        self.assertLess(text.index('OWNER_DECISION'), text.index('CURRENT_TURN'))
        [saved] = [r for r in map(json.loads, path.read_text().splitlines()) if r['type'] == 'compaction']
        self.assertTrue(saved['summary'].startswith('ONE_SUMMARY'))
        self.assertNotIn('split turn', saved['summary'])

    def test_role_lookup_uses_model_limit(self):
        # Switching to a model whose own limit is already exceeded must be refused.
        self.f.pi()
        path = Path(self.f.session())
        rows = list(map(json.loads, path.read_text().splitlines()))
        last = next(r['message'] for r in reversed(rows) if r.get('message', {}).get('role') == 'assistant')
        last['usage'].update(input=150000, totalTokens=150010)
        path.write_text(''.join(json.dumps(r) + '\n' for r in rows))
        self.talk(path, '/autocompact fable 100k')
        blocked = self.f.pi('--session', str(path), '--model', 'fable', deny=True)
        self.assertIn(b'Destination context too small', blocked)


if __name__ == '__main__':
    unittest.main()
