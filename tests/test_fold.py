"""Render actual Pi terminal frames, never a real account or a real workspace."""
import fcntl
import json
import os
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
        fixture = test_native.Native('test_decisions_provisional')
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        fixture.router()
        fixture.choices = ['clarify', 'frontend']
        fixture.s.answer = 'What are you building?'
        settings = fixture.agent / 'settings.json'
        settings.write_text(json.dumps(dict(json.loads(settings.read_text()), defaultProvider='openai',
                                            defaultModel='gpt-6-luna', lastChangelogVersion='1.10.0')))
        (fixture.agent / 'extensions/fold-reads.ts').symlink_to(os.environ['TEST_FOLD'])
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
                    fixture.s.answer = 'INSPECTED_ALL'
                    os.write(fd, b'build a UI\r')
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
                expect('3 reads · 1 search')
                expect('missing.txt')
                self.assertNotIn('READ_CONTENT_0', '\n'.join(screen.display))
                self.assertIn('READ_CONTENT_0', str(fixture.s.requests[-1]))
                os.write(fd, b'\x0f')
                expect('READ_CONTENT_0')
                os.write(fd, b'\x0f')
                expect('3 reads · 1 search')
            finally:
                proc.kill()
                proc.wait()

        terminal(142)
        path = fixture.session()
        terminal(77, '--session', path)
        # An upgrade should be recoverable in the same TUI, without an answer
        # or classifier request, and persist even if the user exits immediately.
        source = fixture.agent / 'extensions/pi-harness/index.ts'
        source.write_text(source.read_text() + '\n// new generation\n')
        count = len(fixture.s.requests)
        terminal(122, '--session', path, recover=True)
        self.assertEqual(len(fixture.s.requests), count)
        self.assertEqual(fixture.pi('--session', path)['model'], 'gpt-6.3-astra')
        self.assertEqual(len(fixture.calls), 2)
