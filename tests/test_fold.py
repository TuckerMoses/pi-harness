"""Render actual Pi terminal frames, never a real account or a real workspace."""
import fcntl
import json
import os
from pathlib import Path
import pty
import select
import struct
import subprocess
import termios
import time
import unittest

import pyte
import test_native
from profiles import RUNTIME


class Fold(unittest.TestCase):
    def test_role_commands(self):
        self.role_commands(repair=False)

    def test_role_repair(self):
        self.role_commands(repair=True)

    def test_role_switch(self):
        from unittest.mock import patch
        fixture = test_native.Native('test_context_baseline')
        self.addCleanup(fixture.doCleanups)
        with patch.dict(os.environ, TEST_BASELINE=os.environ['TEST_TASKS'],
                        TEST_BASELINE_PROJECT=os.environ['TEST_TASKS_PROJECT']):
            fixture.setUp()
        settings = fixture.agent / 'settings.json'
        settings.write_text(json.dumps(dict(json.loads(settings.read_text()), defaultProvider='openai',
                                            defaultModel='gpt-6-luna', lastChangelogVersion='1.10.0')))
        fd, screen, proc, expect = self.start(fixture, 'reviewer')

        def ask(text, answer):
            fixture.s.answer = answer
            expect(answer, text.encode() + b'\r')
            req = fixture.s.requests[-1]
            return req, {t['function']['name'] for t in req['tools']}
        try:
            expect('reviewer · gpt-6.2-sol · high')
            req, tools = ask('FIRST_TOPIC', 'ANSWER_ONE')
            self.assertNotIn('subagent', tools)
            expect('orchestrator · gpt-6.3-astra · high', b'/role orchestrator\r')
            fixture.s.jobs = [('todo', {'action': 'create', 'subject': 'TODO_PROOF'})]
            req, tools = ask('SECOND_TOPIC', 'ANSWER_TWO')
            self.assertEqual(req['model'], 'gpt-6.3-astra')
            self.assertTrue({'subagent', 'todo'} <= tools)
            self.assertIn('FIRST_TOPIC', str(req['messages']))
            self.assertIn('Keep one writer', str(req['messages']))
            expect('TODO_PROOF')
            expect('reviewer · gpt-6.2-sol · high', b'/role reviewer\r')
            req, tools = ask('THIRD_TOPIC', 'ANSWER_THREE')
            self.assertEqual(req['model'], 'gpt-6.2-sol')
            self.assertFalse({'subagent', 'write', 'edit'} & tools)
            self.assertNotIn('Keep one writer', str(req['messages']))
            expect('Role unchanged', b'/role nonsense\r')
            expect('orchestrator · gpt-6.3-astra · high', b'/role lead\r')
            expect('Reloaded keybindings', b'/reload\r')
            req, tools = ask('FOURTH_TOPIC', 'ANSWER_FOUR')
            self.assertEqual(req['model'], 'gpt-6.3-astra')
            self.assertIn('subagent', tools)
        finally:
            proc.terminate()
            proc.wait(timeout=8)

    def role_commands(self, repair):
        from unittest.mock import patch
        from test_fable import fixture_cli
        fixture = test_native.Native('test_native_fable')
        self.addCleanup(fixture.doCleanups)
        with patch.dict(os.environ, TEST_FABLE_NATIVE=os.environ['TEST_MIXED']):
            fixture.setUp()
        fixture_cli(fixture.home / '.local/bin/claude', native=True)
        runtime = fixture.home / 'runtime.json'
        runtime.write_text(json.dumps(dict(json.loads(runtime.read_text()), modelPreset='claude', panes=True,
                                          claudeEnabled=True)))
        settings = fixture.agent / 'settings.json'
        settings.write_text(json.dumps(dict(json.loads(settings.read_text()), defaultProvider='openai',
                                            defaultModel='gpt-6-luna', lastChangelogVersion='1.10.0')))
        original = settings.read_text()
        path = fixture.agent / 'role-models.json'
        if repair:
            stale = {name: {'model': 'claude-bridge/removed', 'effort': 'medium'} for name in ['engineer', 'tester']}
            stale['reviewer'] = {'model': 'openai/gpt-6.2-sol', 'effort': 'high'}
            path.write_text(json.dumps(stale))
            path.chmod(0o600)
        fd, screen, proc, expect = self.start(fixture, 'engineer')
        try:
            self.role_steps(repair, fixture, fd, screen, expect, path, settings, original, stale if repair else None)
        finally:
            proc.terminate()
            proc.wait(timeout=8)

    def start(self, fixture, role):
        env = dict(HOME=str(fixture.home), TMPDIR=str(fixture.home), PATH=RUNTIME['tools'], SHELL=RUNTIME['shell'],
                   TERM='xterm-256color', LANG='C.UTF-8', PI_OFFLINE='1')
        screen = pyte.Screen(122, 54)
        stream = pyte.ByteStream(screen)
        fd, slave = pty.openpty()
        self.addCleanup(os.close, fd)
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH', 54, 122, 0, 0))
        proc = subprocess.Popen([RUNTIME['pi'], '--role', role], cwd=fixture.work, env=env,
                                start_new_session=True, stdin=slave, stdout=slave, stderr=slave)
        os.close(slave)

        def expect(text, send=b''):
            if send:
                os.write(fd, send)
            deadline = time.monotonic() + 10
            while text not in '\n'.join(screen.display):
                if time.monotonic() > deadline or proc.poll() is not None:
                    self.fail(f'Expected {text}: ' + '\n'.join(row.rstrip() for row in screen.display))
                if select.select([fd], [], [], .1)[0]:
                    data = os.read(fd, 65536)
                    if b'\033[?u' in data:
                        os.write(fd, b'\033[?0u')
                    stream.feed(data)
        return fd, screen, proc, expect

    def role_steps(self, repair, fixture, fd, screen, expect, path, settings, original, stale):
        if repair:
            expect('Run /role model reset engineer')
            expect('Remove incompatible engineer override?', b'/role model reset engineer\r')
            os.write(fd, b'\x1b')
            time.sleep(.25)
            self.assertEqual(json.loads(path.read_text()), stale)
            os.write(fd, b'/role model reset engineer\r')
            time.sleep(.5)
            expect('Removed engineer override.', b'\r')
            expect('Run /role model reset tester')
            expect('Remove incompatible tester override?', b'/role model reset tester\r')
            expect('Removed tester override.', b'\r')
            self.assertEqual(json.loads(path.read_text()), {'reviewer': stale['reviewer']})
            expect('Role blocked', b'do not send this\r')
            expect('Reloaded keybindings', b'/reload\r')
            expect('engineer · claude-sonnet-5-6 · medium')
            self.assertFalse((fixture.home / 'fixture-launch').exists())
            self.assertFalse(fixture.s.requests)
            return
        expect('engineer · claude-sonnet-5-6 · medium')
        expect('/role model: see or change', b'/role\r')
        expect('restore a default', b'/role model ')
        expect('fable', b'engineer ')
        expect('xhigh', b'opus ')
        # Close the list, then clear the line. Sent together they read as one Alt chord.
        for key in (b'\x1b', b'\x15'):
            os.write(fd, key)
            time.sleep(.25)
        expect('Role defaults (claude', b'/role model list\r')
        expect('Change: /role model ROLE MODEL EFFORT')
        expect('Save engineer', b'/role model engineer opus high\r')
        expect('engineer · claude-opus-5-6 · high', b'\r')
        self.assertEqual(json.loads(path.read_text())['engineer']['model'], 'claude-bridge/claude-opus-5-6')
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        expect('Save reviewer', b'/role model reviewer sol medium\r')
        expect('Saved reviewer', b'\r')
        self.assertIn('engineer · claude-opus-5-6 · high', '\n'.join(screen.display))
        expect('Run the role benchmark?', b'/role benchmark\r')
        expect('12 new requests maximum')
        expect('engineer: claude-bridge/claude-opus-5-6 high')
        os.write(fd, b'\x1b')
        time.sleep(.25)
        expect('Reset engineer', b'/role model reset engineer\r')
        expect('Saved engineer: claude-bridge/claude-sonnet-5-6', b'\r')
        self.assertNotIn('engineer', json.loads(path.read_text()))
        self.assertFalse((fixture.home / 'fixture-launch').exists())
        # A switch that changes provider asks first, and cancelling leaves the role alone.
        expect('Switch to frontend-design on openai/gpt-6.3-astra?', b'/role frontend-design\r')
        os.write(fd, b'\x1b')
        time.sleep(.25)
        expect('engineer · claude-sonnet-5-6 · medium')
        expect('Lead requires Herdr', b'/role orchestrator\r')
        expect('Switch to frontend-design on openai/gpt-6.3-astra?', b'/role frontend-design\r')
        expect('frontend-design · gpt-6.3-astra · high', b'\r')
        self.assertFalse(fixture.s.requests)
        self.assertEqual(settings.read_text(), original)

    def test_live_expand_and_resume(self):
        self.exercise(tidy=False)

    def test_tidy_render_and_resume(self):
        self.exercise(tidy=True)

    def exercise(self, tidy):
        fixture = test_native.Native('test_decisions_provisional')
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        fixture.router()
        fixture.choices = ['clarify', 'frontend']
        fixture.s.answer = 'What are you building?'
        settings = fixture.agent / 'settings.json'
        settings.write_text(json.dumps(dict(json.loads(settings.read_text()), defaultProvider='openai',
                                            defaultModel='gpt-6-luna', lastChangelogVersion='1.10.0')))
        fold = fixture.agent / 'extensions/fold-reads.ts'
        fold.symlink_to(os.environ['TEST_FOLD'])
        renderer = fixture.agent / 'extensions/pi-better-render'
        fenced = '```bash\nprintf RENDER_PROOF\n```'
        for i in range(3):
            (fixture.work / f'page{i}').write_text(f'READ_CONTENT_{i}\nextra')
        env = dict(HOME=str(fixture.home), TMPDIR=str(fixture.home), PATH=RUNTIME['tools'] + ':' + RUNTIME['git'],
                   SHELL=RUNTIME['shell'], TERM='xterm-256color', LANG='C.UTF-8', PI_OFFLINE='1')

        def terminal(width, *args, recover=False):
            screen = pyte.Screen(width, 60)
            stream = pyte.ByteStream(screen)
            fd, slave = pty.openpty()
            self.addCleanup(os.close, fd)
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH', 60, width, 0, 0))
            try:
                proc = subprocess.Popen([RUNTIME['pi'], *args], cwd=fixture.work, env=env, start_new_session=True,
                                        stdin=slave, stdout=slave, stderr=slave)
            finally:
                os.close(slave)
            try:
                def expect(text, visible=True):
                    deadline = time.monotonic() + 8
                    while (text in '\n'.join(screen.display)) != visible:
                        if time.monotonic() > deadline or proc.poll() is not None:
                            self.fail(f'Expected {text} visible={visible}: ' + '\n'.join(row.rstrip() for row in screen.display))
                        if select.select([fd], [], [], .1)[0]:
                            data = os.read(fd, 65536)
                            if b'\033[?u' in data:
                                os.write(fd, b'\033[?0u')
                            stream.feed(data)

                if not args:
                    expect('Role: auto (gemini)')
                    os.write(fd, b'help me\r')
                    expect('What are you building?')
                    expect('general (provisional)')
                    fixture.s.jobs = [('read', {'path': f'page{i}'}) for i in range(3)] + [
                        ('grep', {'pattern': 'extra', 'path': 'page0'}), ('read', {'path': 'missing.txt'})]
                    fixture.s.answer = fenced + '\n\n| Item | Result |\n|---|---|\n| Display | OK |\n\nINSPECTED_ALL'
                    os.write(fd, b'build a UI\r')
                    expect('INSPECTED_ALL')
                    expect('```bash')
                    # Install while idle; /reload should repaint history without
                    # reopening the session or changing its managed role.
                    if tidy:
                        fold.unlink()
                        (fixture.agent / 'extensions/pi-tidy').symlink_to(os.environ['TEST_TIDY'])
                    renderer.symlink_to(os.environ['TEST_RENDER'])
                    os.write(fd, b'/reload\r')
                    expect('Reloaded keybindings')
                    expect('frontend · gpt-6.3-astra')
                    expect('Copy')
                    os.write(fd, b'/better-render off\r')
                    expect('```bash')
                    os.write(fd, b'/better-render on\r')
                    expect('Rich Markdown: on')
                    expect('```bash', visible=False)
                    if tidy:
                        fixture.s.jobs = [('read', {'path': 'page0'}), ('read', {'path': 'page1'}),
                                          ('edit', {'path': 'page1', 'edits': [
                                              {'oldText': 'READ_CONTENT_1', 'newText': 'EDIT_PROOF'}]})]
                    fixture.s.answer = '```bash\nprintf LIVE_CODE\n```\n\nLIVE_DONE'
                    os.write(fd, b'show a command\r')
                    expect('LIVE_DONE')
                    expect('printf LIVE_CODE')
                    self.assertTrue(any(fenced in str(m['content']) for m in fixture.s.requests[-1]['messages']
                                        if m['role'] == 'assistant'))
                if recover:
                    expect('/role recover frontend')
                    os.write(fd, b'/role recover frontend\r')
                    expect('Resume as frontend under current policy?')
                    os.write(fd, b'\x1b')
                    expect('Resume as frontend under current policy?', visible=False)
                    expect('/role recover frontend')
                    os.write(fd, b'/role recover frontend\r')
                    expect('Resume as frontend under current policy?')
                    os.write(fd, b'\r')
                    expect('Recovered frontend')
                expect('INSPECTED_ALL')
                expect('printf RENDER_PROOF')
                expect('Copy')
                self.assertNotIn('```', '\n'.join(screen.display))
                self.assertNotIn('| Item |', '\n'.join(screen.display))
                if tidy:
                    expect('5 calls')
                    expect('3 calls')
                    expect('1 failed')
                    expect('EDIT_PROOF', visible=False)
                    self.assertNotIn('missing.txt', '\n'.join(screen.display))
                    os.write(fd, b'/tidy turn\r')
                    expect('EDIT_PROOF')
                    os.write(fd, b'/tidy turn last\r')
                    expect('EDIT_PROOF', visible=False)
                else:
                    expect('3 reads · 1 search')
                    expect('missing.txt')
                self.assertNotIn('READ_CONTENT_0', '\n'.join(screen.display))
                self.assertIn('READ_CONTENT_0', str(fixture.s.requests[-1]))
                os.write(fd, b'\x0f')
                expect('READ_CONTENT_0')
                expect('missing.txt')
                os.write(fd, b'\x0f')
                expect('READ_CONTENT_0', visible=False)
                expect('5 calls' if tidy else '3 reads · 1 search')
            finally:
                proc.kill()
                proc.wait()

        terminal(142)
        path = fixture.session()
        self.assertIn('```bash', Path(path).read_text())
        terminal(77, '--session', path)
        if tidy:
            self.assertIn('EDIT_PROOF', (fixture.work / 'page1').read_text())
            self.assertEqual(len(fixture.calls), 2)
            return
        # Changed permissions should be recoverable in the same TUI, without an answer
        # or classifier request, and persist even if the user exits immediately.
        fixture.restrict()
        count = len(fixture.s.requests)
        terminal(122, '--session', path, recover=True)
        self.assertEqual(len(fixture.s.requests), count)
        request = fixture.pi('--session', path)
        self.assertEqual(request['model'], 'gpt-6.3-astra')
        self.assertTrue(any(fenced in str(m['content']) for m in request['messages'] if m['role'] == 'assistant'))
        self.assertEqual(len(fixture.calls), 2)
