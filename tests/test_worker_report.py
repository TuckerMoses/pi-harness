"""The report a coordinator receives, from the packaged Maestro reader."""
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest

NUDGE = 'Is your task complete? If it is, call subagent_done now without writing anything else, so your previous answer'
REPORT = 'FULL REPORT\n' + 'evidence ' * 40


def user(text):
    return {'type': 'message', 'message': {'role': 'user', 'content': [{'type': 'text', 'text': text}]}}


def says(text='', call=None):
    content = [{'type': 'text', 'text': text}] if text else []
    if call:
        content.append({'type': 'toolCall', 'id': 'x', 'name': call, 'arguments': {}})
    return {'type': 'message', 'message': {'role': 'assistant', 'content': content}}


RESULT = {'type': 'message', 'message': {'role': 'toolResult', 'content': [{'type': 'text', 'text': 'tool output'}]}}


class WorkerReport(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        # Pi supplies this peer at run time.
        peer = self.root / 'node_modules/@earendil-works'
        peer.mkdir(parents=True)
        (peer / 'pi-coding-agent').symlink_to(Path(os.environ['TEST_PI_ROOT']) / 'lib/node_modules/pi-monorepo')
        shutil.copytree(Path(os.environ['TEST_HERDR_AGENTS']) / 'node_modules/@nubl/maestro', self.root / 'maestro')

    def summary(self, *entries):
        script = self.root / 'read.mjs'
        script.write_text("import { findLastAssistantSummary as f } from './maestro/dist/maestro/adapters/pi/session.js';\n"
                          'console.log(JSON.stringify(f(JSON.parse(process.argv[2]))));')
        proc = subprocess.run([os.environ['TEST_NODE'], str(script), json.dumps(entries)],
                              capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr[-600:])
        return json.loads(proc.stdout)['summary']

    def test_closing_line_keeps_report(self):
        report = REPORT.strip()
        for name, entries, closing in [
            ('after the question', [says(REPORT), user(NUDGE), says('It is in my previous message.', 'subagent_done')],
             'It is in my previous message.'),
            ('after the call', [says(REPORT), says(call='subagent_done'), RESULT, says('Written above.')], 'Written above.'),
            ('after a combined call', [says(REPORT, 'subagent_done'), RESULT, says('Done.')], 'Done.'),
            ('question, call and afterword',
             [says(REPORT), user(NUDGE), says('Yes.', 'subagent_done'), RESULT, says('Report is above.')], 'Yes.\n\nReport is above.'),
            ('saved to a file first', [says(REPORT, 'write'), RESULT, says('Saved.', 'subagent_done')], 'Saved.'),
        ]:
            with self.subTest(name):
                self.assertTrue(self.summary(user('task'), *entries).startswith(report))
                self.assertIn(closing.split('\n')[-1], self.summary(user('task'), *entries))

    def test_failed_request_after_the_call(self):
        failed = says()
        failed['message'].update(stopReason='error', errorMessage='usage limit reached')
        reported = [user('task'), says(REPORT, 'subagent_done'), RESULT]
        self.assertEqual(self.summary(*reported, failed), REPORT.strip())
        half = says('HALF AN ANSWER ' * 40)  # Longer than the report, and cut off.
        half['message'].update(stopReason='error', errorMessage='terminated')
        self.assertEqual(self.summary(*reported, half), REPORT.strip())
        self.assertEqual(self.summary(user('task'), says(REPORT), says(call='subagent_done'), RESULT, half), REPORT.strip())
        # Any other failure is still the result, also in the next task of a resumed worker.
        for entries in ([user('task'), says(REPORT), failed], [*reported, user('next task'), failed]):
            self.assertEqual(self.summary(*entries), 'Subagent error: usage limit reached')

    def test_ordinary_results_unchanged(self):
        report = REPORT.strip()
        for name, entries, expected in [
            ('plain', [user('task'), says('Looking.', 'read'), RESULT, says(REPORT)], report),
            ('one message', [user('task'), says('Looking.', 'read'), RESULT, says(REPORT, 'subagent_done')], report),
            ('repeated report', [user('task'), says(REPORT), user(NUDGE), says(REPORT, 'subagent_done')], report),
            ('silent answer to the question', [user('task'), says(REPORT), user(NUDGE), says(call='subagent_done')], report),
            # An earlier task's or an owner's exchange is not this result.
            ('new message', [user('task'), says(REPORT), user('Now a short answer'), says('42', 'subagent_done')], '42'),
        ]:
            with self.subTest(name):
                self.assertEqual(self.summary(*entries), expected)


if __name__ == '__main__':
    unittest.main()
