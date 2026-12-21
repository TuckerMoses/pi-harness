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
        # An upgrade should be recoverable in the same TUI, without an answer
        # or classifier request, and persist even if the user exits immediately.
        source = fixture.agent / 'extensions/pi-harness/index.ts'
        source.write_text(source.read_text() + '\n// new generation\n')
        count = len(fixture.s.requests)
        terminal(122, '--session', path, recover=True)
        self.assertEqual(len(fixture.s.requests), count)
        request = fixture.pi('--session', path)
        self.assertEqual(request['model'], 'gpt-6.3-astra')
        self.assertTrue(any(fenced in str(m['content']) for m in request['messages'] if m['role'] == 'assistant'))
        self.assertEqual(len(fixture.calls), 2)
