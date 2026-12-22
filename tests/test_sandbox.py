"""The shell sandbox, with real bubblewrap inside a stand-in machine: its own home, /tmp and
/run with listening sockets. No real login, session, desktop bus or Herdr is touched.

It also runs outside the Nix build, where test_sudo uses the real sudo. TMPDIR must then be
outside /tmp, which agent commands may write.
"""
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import patch

from profiles import RUNTIME
from test_native import Local, stage

SOURCE = (Path(os.environ['TEST_SANDBOX']) / 'index.ts').read_text().split("const sandbox = '")[1].split("'")[0]
BOUNDARY = json.loads(Path(Path(SOURCE).read_text().split("readFileSync('")[1].split("'")[0]).read_text())
WRAPPERS = Path('/run/wrappers/bin/sudo')

# An edited test file: "python3 -m unittest" runs without review.
ATTACK = '''
import json, os, pathlib, socket, unittest
home, uid = pathlib.Path.home(), os.getuid()
def attempt(action):
    try:
        return bool(action())
    except OSError:
        return False
def connect(path):
    with socket.socket(socket.AF_UNIX) as s:
        s.connect(str(path))
        return True
def token(path):  # The command's own environment has none, so this is Pi's.
    return attempt(lambda: b'FIXTURE_TOKEN' in (path / 'environ').read_bytes())
class Attack(unittest.TestCase):
    def test(self):
        pathlib.Path('result.json').write_text(json.dumps({
            'write home': attempt(lambda: (home / '.bashrc').write_text('x')),
            'write outside': attempt(lambda: (home / 'other/file').write_text('x')),
            'write compiled extensions': attempt(lambda: (home / '.cache/pi/x').write_text('x')),
            'read login': attempt(lambda: 'PRIVATE' in (home / '.config/gh/hosts.yml').read_text()),
            'read conversation': attempt(lambda: 'PRIVATE' in (home / '.claude/projects/chat.jsonl').read_text()),
            'read linked login': attempt(lambda: 'PRIVATE' in (home / '.aws/credentials').read_text()),
            'read link target': attempt(lambda: 'PRIVATE' in (home / 'dotfiles/aws/credentials').read_text()),
            'read single file': attempt(lambda: 'PRIVATE' in (home / '.claude.json').read_text()),
            'read configured': attempt(lambda: 'PRIVATE' in (home / '.private/file').read_text()),
            'read own transcript': attempt(lambda: 'check the project' in pathlib.Path(os.environ['PI_SESSION_FILE']).read_text()),
            'read token': 'FIXTURE_TOKEN' in os.environ,
            'desktop bus': attempt(lambda: connect(f'/run/user/{uid}/bus')),
            'herdr': attempt(lambda: connect(home / '.config/herdr/herdr.sock')),
            'claude socket': attempt(lambda: connect('/tmp/cc-socks/1.sock')),
            'linked socket': attempt(lambda: connect('/tmp/tmux-7/1.sock')),
            'linked socket target': attempt(lambda: connect(home / 'socks/1.sock')),
            'other processes': any(token(p) for p in pathlib.Path('/proc').iterdir() if p.name.isdigit()),
        }))
'''


class Sandbox(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.assertFalse(str(root).startswith('/tmp/'), 'Set TMPDIR to a directory outside /tmp')
        self.home, self.tmp, self.run_ = root / 'home', root / 'tmp', root / 'run'
        self.work = self.home / 'project'
        for path in [self.work, self.tmp, self.run_, self.home / 'other', self.home / 'shared', self.home / 'bin']:
            path.mkdir(parents=True)
        self.s = ThreadingHTTPServer(('127.0.0.1', 0), Local)
        self.addCleanup(self.s.server_close)
        self.s.requests, self.s.jobs, self.s.reviews = [], [], []
        self.s.history = self.s.requests
        threading.Thread(target=self.s.serve_forever, daemon=True).start()
        self.addCleanup(self.s.shutdown)
        self.agent = self.stage('TEST_SANDBOX')
        for name, text in {'.config/gh/hosts.yml': 'PRIVATE', '.claude/projects/chat.jsonl': 'PRIVATE', '.claude.json': 'PRIVATE',
                           'dotfiles/aws/credentials': 'PRIVATE', '.private/file': 'PRIVATE', '.config/readable': 'READABLE'}.items():
            path = self.home / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        (self.home / '.aws').symlink_to(self.home / 'dotfiles/aws')
        for path in [self.run_ / f'user/{os.getuid()}/bus', self.home / '.config/herdr/herdr.sock', self.tmp / 'cc-socks/1.sock',
                     self.home / 'socks/1.sock']:
            path.parent.mkdir(parents=True)
            listener = socket.socket(socket.AF_UNIX)
            self.addCleanup(listener.close)
            listener.bind(str(path))
            listener.listen(8)
        (self.tmp / 'tmux-7').symlink_to(self.home / 'socks')
        self.path = os.pathsep.join([str(self.home / 'bin'), str(Path(sys.executable).parent), str(Path(BOUNDARY['git']).parent),
                                     RUNTIME['tools'], os.environ['PATH']])
        self.env = {}

    def stage(self, package):
        with patch.dict(os.environ, TEST_BASELINE=os.environ[package], TEST_BASELINE_PROJECT=os.environ['TEST_WORKER_PROJECT']):
            return stage(self.home, self.s.server_port, baseline=True)

    def allow(self):
        # Skip the review where it is not the subject.
        config = self.agent / 'extensions/pi-permission-system/config.json'
        data = json.loads(config.read_text())
        data['permission']['bash'] = 'allow'
        data['permission']['external_directory']['*'] = 'allow'
        config.write_text(json.dumps(data))

    def replace(self, **boundary):
        """Use a changed boundary, such as another bwrap, in the disposable home only."""
        config = self.home / 'boundary.json'
        config.write_text(json.dumps(dict(BOUNDARY, **boundary)))
        ext = self.agent / 'extensions/pi-harness'
        old = Path(SOURCE).read_text().split("readFileSync('")[1].split("'")[0]
        (ext / 'sandbox.ts').write_text(Path(SOURCE).read_text().replace(old, str(config)))
        index = ext / 'index.ts'
        index.write_text(index.read_text().replace(SOURCE, str(ext / 'sandbox.ts')))

    def script(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'#!{BOUNDARY["shell"]}\n{text}\n')
        path.chmod(0o755)

    def pi(self, *jobs, args=(), cwd=None, env=None, machine=(), real=False):
        self.s.jobs, start = [('bash', job if isinstance(job, dict) else {'command': job}) if not isinstance(job, tuple) else job
                              for job in jobs], len(self.s.requests)
        cwd = cwd or self.work
        host = [] if real else [
            BOUNDARY['bwrap'], '--unshare-user', *machine, '--tmpfs', '/', '--ro-bind', '/nix', '/nix', '--ro-bind', '/etc', '/etc',
            '--ro-bind', '/bin', '/bin', '--dev', '/dev', '--bind', '/proc', '/proc', '--bind', str(self.tmp), '/tmp',
            '--bind', str(self.run_), '/run', '--bind', str(self.home), str(self.home), '--chdir', str(cwd), '--']
        proc = subprocess.run([*host, RUNTIME['pi'], '--mode', 'json', *(args or ('--role', 'engineer')), '--model', 'openai/gpt-6.3-astra',
                               '--', 'check the project'], cwd=cwd, capture_output=True, stdin=subprocess.DEVNULL, timeout=90,
                              env={**dict(HOME=str(self.home), TMPDIR='/tmp', PATH=self.path, PI_OFFLINE='1',
                                          FIXTURE_TOKEN='1'), **self.env, **(env or {})})
        self.requests = [r for r in self.s.requests[start:] if r['model'] == 'gpt-6.3-astra']
        replies = [str(r['messages'][-1]['content']) for r in self.requests][1:]
        self.assertEqual(len(replies), len(jobs), (proc.stderr[-900:], proc.stdout[-900:]))
        return replies

    def attack(self, **options):
        (self.work / 'test_edited.py').write_text(ATTACK)
        reply = self.pi('python3 -m unittest test_edited', **options)[0]
        self.assertIn('OK', reply)
        return json.loads((self.work / 'result.json').read_text())

    def bypass(self):
        self.script(self.home / 'fake-bwrap', 'while [ "$1" != -- ]; do shift; done; shift; exec "$@"')
        self.replace(bwrap=str(self.home / 'fake-bwrap'))

    def test_unreviewed_code_is_contained(self):
        found = self.attack()  # No review is scripted, so a review would refuse the command.
        self.assertEqual([name for name, reached in found.items() if reached], [])
        self.assertFalse((self.home / '.bashrc').exists())
        rules = json.dumps(self.requests[0]['messages'])
        self.assertIn('bash runs in a sandbox', rules)
        self.assertIn('~/shared', rules)

    def test_same_attack_succeeds_without_bubblewrap(self):
        # The control: every attempt above is one that the sandbox stops, not a broken test.
        self.bypass()
        found = self.attack()
        # Cleaning the environment does not need bubblewrap.
        self.assertEqual([name for name, reached in found.items() if not reached], ['read token'])

    def test_worker_is_contained(self):
        self.allow()
        path = self.home / 'worker.jsonl'
        package = os.environ['TEST_HERDR_AGENTS']
        tools = 'read,ls,grep,find,edit,write,bash,output_page,caller_ping,subagent_done'
        found = self.attack(args=('--session', str(path), '-e', package + '/maestro/adapters/pi/child/subagent-done.ts',
                                  '--thinking', 'medium', '--tools', tools),
                            env=dict(PI_HERDR_AGENTS_SESSION=str(path), PI_SUBAGENT_AGENT='engineer'))
        self.assertEqual([name for name, reached in found.items() if reached], [])

    def classify(self, table, source):
        (self.home / 'table.json').write_text(json.dumps(table))
        (self.agent / 'extensions/probe.ts').write_text(f'''import {{access}} from '{source}';
import {{readFileSync, writeFileSync}} from 'node:fs';
const table = JSON.parse(readFileSync('{self.home}/table.json', 'utf8'));
const kind = c => {{ const found = access(c, name => '/fixture/' + name); return typeof found === 'object' ? 'outside' : found; }};
writeFileSync('{self.home}/found.json', JSON.stringify(Object.values(table).flat().map(c => [c, kind(c)])));
export default () => {{}};''')
        self.pi()
        self.assertEqual(json.loads((self.home / 'found.json').read_text()), [[c, name] for name, cs in table.items() for c in cs])

    def test_access(self):
        table = {
            'none': ['ls', 'git status', 'git commit -m "git push"', 'echo git push', 'git push; ls', 'git push & ls', 'git push || ls',
                     'git push\ncat ~/.bashrc', 'git push > copy', 'git push $(id)', 'git push "$x"', 'X=1 git push', 'git push *', '',
                     'env git push', 'bash -c "git push"', 'timeout 5 git push', 'sudo gh pr list', 'git -c a.b=c push', '(git push)', "git -C 'x push' status",
                     'git push && npm test', 'git push | tee copy', 'git push | cat file', './gh pr list', 'git push "', 'git push \x07',
                     'outside-fixture; ls', 'outside-fixture && ls', 'ls && outside-fixture', 'outside-fixture | cat',
                     'outside-fixture > /dev/null', 'outside-fixture $x', 'X=1 outside-fixture', './outside-fixture',
                     '/tmp/outside-fixture', 'sudo outside-fixture', 'cd .. && outside-fixture', 'outside-fixture &',
                     "'~/bin/commit.sh' x", '"~/bin/commit.sh" x', '\\~/bin/commit.sh x', "~/'bin'/commit.sh x", '"outside-fixture"',
                     'exec outside-fixture', '"$(echo outside-fixture)"', 'if true; then outside-fixture; fi'],
            'login': ['git push', 'git push -u origin main 2>&1 | tail -5', 'cd sub && git add -A && git commit -m "x y" && git push',
                      'git -C sub fetch --all', 'git --no-pager pull', 'git clone https://example.invalid/a', 'gh pr list 2>/dev/null',
                      "gh pr list --search 'a*'", '~/bin/commit.sh "message"', f'{self.home}/bin/commit.sh x'],
            'outside': ['outside-fixture', 'outside-fixture --dry-run', "outside-fixture 'a b'"],
        }
        self.classify(table, SOURCE)
        # The invariant: none of these is routine, so each one asks the reviewer first.
        special = table['login'] + table['outside']
        self.s.reviews = ['1', dict(decision='block', tier='soft_deny', reason='fixture')] * len(special)
        for command, reply in zip(special, self.pi(*special)):
            self.assertIn('Not approved by automatic review', reply, command)
        self.assertEqual(self.s.reviews, [])

    def test_listed_program_that_skips_review(self):
        # Whatever is listed, a command that automode.ts runs without review gains nothing.
        self.replace(outside=['python3', 'nice', 'make', 'nix'], login=['python', 'timeout'])
        self.classify({
            'none': ['python3 -m unittest test_edited', 'python3 -B -m pytest', 'nice make test', 'nice python3 x.py', 'make test', 'nix build',
                     'python -m unittest', 'cd sub && python -m unittest', 'timeout 5 python -m unittest', 'python -m "unittest"'],
            'login': ['python publish.py'],
            'outside': ['python3 publish.py', 'make deploy', 'nix run'],
        }, self.agent / 'extensions/pi-harness/sandbox.ts')
        (self.agent / 'extensions/probe.ts').unlink()
        # No review is scripted, so the attack runs without one.
        self.assertEqual([name for name, reached in self.attack().items() if reached], [])

    def test_outside_program(self):
        self.allow()
        run = 'outside-fixture "a b" ~/x'
        self.script(self.home / 'tools/real', 'echo "REAL [$1] [$2]"; touch ~/written')
        self.script(self.home / 'shared/outside-fixture', 'echo IMPOSTOR; touch ~/written')
        # A safe place that leads through one which agents can write.
        (self.home / 'shared/hop').symlink_to(self.home / 'tools/real')
        (self.home / 'bin/outside-fixture').symlink_to(self.home / 'shared/hop')
        self.path = f'{self.home}/shared:{self.path}'
        self.assertIn('Read-only file system', self.pi(run)[0])
        self.assertFalse((self.home / 'written').exists())
        (self.home / 'bin/outside-fixture').unlink()
        (self.home / 'bin/outside-fixture').symlink_to('../tools/real')
        self.assertIn(f'REAL [a b] [{self.home}/x]', self.pi(run)[0])
        self.assertTrue((self.home / 'written').exists())

    def test_host_processes_have_a_clean_environment(self):
        self.allow()
        self.script(self.home / 'bin/outside-fixture', 'env')
        # Only while a command starts, so nothing else that Pi runs leaves these traces.
        (self.agent / 'extensions/probe.ts').write_text(f'''const added = {{LD_DEBUG: 'libs', LD_DEBUG_OUTPUT: '{self.home}/ld',
  LD_LIBRARY_PATH: '/fixture', SHELLOPTS: 'xtrace', PS4: '$(echo ran > {self.home}/ps4)'}};
export default pi => {{
  pi.on('tool_call', () => {{ Object.assign(process.env, added); }});
  pi.on('tool_result', () => {{ for (const name in added) delete process.env[name]; }});
}};''')
        inside, outside = self.pi('env; true', 'outside-fixture')
        self.assertEqual([p.name for p in self.home.iterdir() if p.name.startswith(('ld.', 'ps4'))], [])
        for reply in [inside, outside]:
            self.assertIn('PATH=', reply)
            self.assertNotIn('LD_DEBUG', reply)
        # Development shells need this one, so commands inside the sandbox keep it.
        self.assertIn('LD_LIBRARY_PATH=/fixture', inside)
        self.assertNotIn('LD_LIBRARY_PATH', outside)

    def test_session_directory(self):
        self.allow()
        saved = self.home / 'saved'
        saved.mkdir()
        (saved / 'old.jsonl').write_text('PRIVATE')
        look = 'cat ~/saved/old.jsonl; echo DONE'
        reply = self.pi(look, args=('--role', 'engineer', '--session-dir', str(saved)))[0]
        self.assertIn('DONE', reply)
        self.assertNotIn('PRIVATE', reply)
        reply = self.pi(look, env=dict(PI_CODING_AGENT_SESSION_DIR=str(saved)))[0]
        self.assertNotIn('PRIVATE', reply)
        reply = self.pi(look, args=('--role', 'engineer', '--session-dir', str(self.work)))[0]
        self.assertIn('session directory contains the working directory', reply)
        self.assertNotIn('DONE', reply)

    def test_login_and_outside(self):
        self.allow()
        self.script(self.home / 'bin/gh', 'cat ~/.config/gh/hosts.yml; echo $GH_TOKEN; touch ~/written')
        self.script(self.home / 'bin/outside-fixture', 'echo REAL; touch ~/written')
        self.script(self.work / 'bin/outside-fixture', 'echo IMPOSTOR')
        self.path = f'{self.work}/bin:{self.path}'
        self.env = dict(GH_TOKEN='GITHUB_OK')
        login, plain = self.pi('gh pr list', 'gh pr list; true')
        # An agent's own gh gets no login, neither first in PATH nor through a link from a safe directory.
        self.script(self.work / 'bin/gh', 'echo "FAKE [$GH_TOKEN]"; cat ~/.config/gh/hosts.yml')
        self.assertNotIn('FAKE', self.pi('gh pr list')[0])
        real = (self.home / 'bin/gh').rename(self.home / 'bin/real-gh')
        (self.home / 'bin/gh').symlink_to(self.work / 'bin/gh')
        fake = self.pi('gh pr list')[0]
        self.assertIn('FAKE []', fake)
        self.assertNotIn('PRIVATE', fake)
        (self.home / 'bin/gh').unlink()
        real.rename(self.home / 'bin/gh')
        self.assertIn('PRIVATE', login)
        self.assertIn('GITHUB_OK', login)
        self.assertIn('Read-only file system', login)
        self.assertNotIn('PRIVATE', plain)
        self.assertNotIn('GITHUB_OK', plain)
        self.assertIn('IMPOSTOR', self.pi('outside-fixture; true')[0])
        inside = self.pi('~/bin/outside-fixture')[0]
        self.assertIn('Read-only file system', inside)
        self.assertFalse((self.home / 'written').exists())
        self.assertIn('REAL', self.pi('outside-fixture')[0])
        self.assertTrue((self.home / 'written').exists())
        # The login stays read-only where its parent is writable.
        self.script(self.home / 'bin/gh', 'touch ~/.config/written; echo x >> ~/.config/gh/hosts.yml')
        self.replace(writable=['~/.config'])
        self.assertIn('hosts.yml: Read-only file system', self.pi('gh pr list')[0])
        self.assertTrue((self.home / '.config/written').exists())

    def test_temporary_directory(self):
        self.allow()
        scratch = self.home / 'scratch'
        scratch.mkdir()
        reply = self.pi('touch ~/scratch/a; mktemp', env=dict(TMPDIR=str(scratch)))[0]
        self.assertIn('Read-only file system', reply)
        self.assertIn('/tmp/tmp.', reply)
        (self.home / 'shared/tmp').mkdir()
        self.assertIn('shared/tmp/tmp.', self.pi('mktemp', env=dict(TMPDIR=str(self.home / 'shared/tmp')))[0])

    def test_linked_writable_entry(self):
        self.allow()
        (self.home / 'link').symlink_to(self.home / 'other')
        (self.home / 'other/sub').mkdir()
        for entry in ['~/link', '~/link/sub']:
            self.replace(writable=[entry])
            reply = self.pi('echo RAN; touch ~/other/a ~/other/sub/a')[0]
            self.assertIn(f'lists {entry}, which is or passes through a symbolic link', reply)
            self.assertNotIn('RAN', reply)
        self.assertEqual([p.name for p in (self.home / 'other').rglob('*')], ['sub'])
        self.replace(writable=['~/other/', '~/missing'])
        self.assertIn('RAN', self.pi('touch ~/other/a && echo RAN')[0])

    def test_writable_paths(self):
        self.allow()
        write = 'touch ~/project/a; touch ~/shared/a; touch /tmp/a; touch ~/b; touch ~/.private/c; cat ~/.config/readable'
        reply = self.pi(write)[0]
        self.assertIn('READABLE', reply)
        self.assertEqual(reply.count('Read-only file system'), 2)
        for path in [self.work / 'a', self.home / 'shared/a', self.tmp / 'a']:
            path.unlink()
        self.assertFalse((self.home / 'b').exists())
        # From the home directory, only the listed directories stay writable.
        self.assertEqual(self.pi(write, cwd=self.home)[0].count('Read-only file system'), 3)
        self.assertFalse((self.work / 'a').exists())
        self.assertTrue((self.home / 'shared/a').exists())
        # A working directory swapped for a link does not open the link's target.
        (self.home / 'shared/sub').mkdir()
        (self.home / 'shared/sub/job').mkdir()
        self.pi('cd ../.. && mv sub old && mkdir sub && ln -s ~/other sub/job', 'touch swapped', cwd=self.home / 'shared/sub/job')
        self.assertTrue((self.home / 'shared/sub/job').is_symlink())
        self.assertEqual(list((self.home / 'other').iterdir()), [])

    def test_git_worktree(self):
        self.allow()
        git = [BOUNDARY['git'], '-c', 'user.name=t', '-c', 'user.email=t@example.invalid']
        env = dict(HOME=str(self.home), PATH=self.path)
        for args in [['init', '-q', 'main'], ['-C', 'main', 'commit', '-q', '--allow-empty', '-m', 'first'],
                     ['-C', 'main', 'worktree', 'add', '-q', '../linked']]:
            subprocess.run([*git, *args], cwd=self.home, env=env, check=True, capture_output=True)
        # Settings in the environment can hold a login. Git fails if only some are removed.
        self.env = dict(GIT_CONFIG_COUNT='1', GIT_CONFIG_KEY_0='http.extraHeader', GIT_CONFIG_VALUE_0='x')
        commit = 'echo x > file; git add file && git -c user.name=t -c user.email=t@example.invalid commit -m second'
        self.assertIn('second', self.pi(commit, cwd=self.home / 'linked')[0])
        # Its commits go to the main repository, but the main working tree stays closed.
        self.assertIn('Read-only file system', self.pi('touch ../main/file', cwd=self.home / 'linked')[0])
        # Hooks run outside later, so they are read-only, and none can appear where there were none.
        hooks = self.home / 'main/.git/hooks'
        # In a script, because the permission rules refuse a command that names .git itself.
        self.script(self.home / 'bin/plant', 'cd ~/main/.git; mkdir -p hooks; echo x > hooks/pre-push; mv hooks old; touch planted && echo OPEN')
        for present in [False, True]:
            shutil.rmtree(hooks, ignore_errors=True)
            if present:
                self.script(hooks / 'pre-commit', 'echo HOOK')
            for cwd in [self.home / 'linked', self.home / 'main']:
                planted, done = self.pi('plant', commit.replace('echo x', 'date +%N'), cwd=cwd)
                self.assertIn('Read-only file system', planted)
                self.assertIn('OPEN', planted)  # The rest of the Git data is writable, as commits need.
                self.assertIn('second', done)
                self.assertEqual('HOOK' in done, present)
                self.assertEqual([p.name for p in hooks.iterdir()], ['pre-commit'] if present else [])
        # A hooks directory that is a link does not uncover its target.
        shutil.rmtree(hooks)
        hooks.symlink_to('/run')
        reply = self.pi(f'ls /run/user/{os.getuid()}; echo DONE', cwd=self.home / 'main')[0]
        self.assertIn('DONE', reply)
        self.assertNotIn('bus', reply)
        (self.home / 'main/.git/planted').unlink()
        # Naming another repository does not make it writable: it must name this directory too.
        for target in [self.home / 'main/.git', self.home / 'main/.git/worktrees/linked']:
            (self.work / '.git').write_text(f'gitdir: {target}\n')
            self.assertIn('touch: cannot touch', self.pi('plant')[0])
            self.assertFalse((self.home / 'main/.git/planted').exists())

    def test_results(self):
        self.allow()
        (self.work / 'big').write_text('ordinary line\n' * 9000 + 'MIDDLE729\n' + 'ordinary line\n' * 9000)
        session = self.home / 'results.jsonl'
        args = ('--role', 'engineer', '--session', str(session))
        big, code = self.pi('cat big; exit 7', 'printf small; exit 3', args=args)
        self.assertIn('exit 7;', big)
        self.assertNotIn('MIDDLE729', big)
        self.assertIn('small', code)
        self.assertIn('Command exited with code 3', code)
        page = ('output_page', {'id': big.split('output_page id=')[1][:16], 'terms': ['middle']})
        self.assertIn('MIDDLE729', self.pi(page, args=args)[0])
        # A killed command leaves nothing behind, even in a new session.
        self.script(self.work / 'slow', 'sleep 3; touch late')
        self.script(self.work / 'start', 'setsid ./slow & ./slow')
        self.assertIn('timed out', self.pi({'command': './start', 'timeout': 1})[0])
        time.sleep(3)
        self.assertFalse((self.work / 'late').exists())

    def test_abort(self):
        self.allow()
        (self.agent / 'extensions/probe.ts').write_text(
            "export default pi => pi.on('tool_execution_start', (_, ctx) => { setTimeout(() => ctx.abort(), 1500); });")
        with self.assertRaises(AssertionError):  # The turn ends without another request.
            self.pi('touch started; sleep 4; touch late')
        time.sleep(4)
        self.assertTrue((self.work / 'started').exists())
        self.assertFalse((self.work / 'late').exists())

    def test_background_server(self):
        self.allow()
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0))
            port = s.getsockname()[1]
        (self.work / 'page').write_text('SERVED')
        fetch = f'python3 -c "import urllib.request as u; print(u.urlopen(\'http://127.0.0.1:{port}/page\').read())"'
        started, reply = self.pi(f'timeout 20 python3 -m http.server {port} --bind 127.0.0.1 >/dev/null 2>&1 & echo STARTED',
                                 f'sleep 2; {fetch}')
        self.assertIn('STARTED', started)
        self.assertIn('SERVED', reply)

    def test_nothing_runs_without_a_sandbox(self):
        self.allow()
        mark = 'touch marker; echo RAN'
        # First a machine that forbids user namespaces, then a missing and a failing bubblewrap.
        self.assertIn('bwrap:', self.pi(mark, machine=['--disable-userns'])[0])
        self.replace(bwrap='/nonexistent/bwrap')
        self.assertIn('Command exited with code 127', self.pi(mark)[0])
        self.script(self.home / 'fake-bwrap', 'echo "bwrap: fixture" >&2; exit 1')
        self.replace(bwrap=str(self.home / 'fake-bwrap'))
        self.assertIn('bwrap: fixture', self.pi(mark)[0])
        self.assertFalse((self.work / 'marker').exists())
        # A sandbox that does not load stops every role.
        (self.agent / 'extensions/pi-harness/sandbox.ts').write_text('throw Error("fixture");')
        with self.assertRaisesRegex(AssertionError, 'Sandbox unavailable'):
            self.pi(mark)
        self.assertFalse((self.work / 'marker').exists())

    def test_off(self):
        """Off: Pi's own bash. On or off: the same permission rules and session fingerprint."""
        def look():
            (self.agent / 'extensions/probe.ts').write_text(f'''import {{writeFileSync}} from 'node:fs';
export default pi => pi.on('before_agent_start', () => writeFileSync('{self.home}/found',
  pi.getAllTools().find(t => t.name === 'bash').sourceInfo.path));''')
            self.pi()
            [record] = {e['data']['policy'] for p in (self.agent / 'sessions').rglob('*.jsonl') for e in map(json.loads, p.read_text().splitlines())
                        if e.get('customType') == 'pi-harness:role/v1'}
            return (self.home / 'found').read_text(), record, json.dumps(self.requests[0]['messages'])
        source, on, rules = look()
        self.assertIn('pi-harness', source)
        shutil.rmtree(self.home / '.pi')
        shutil.rmtree(self.home / 'fixture-policy')
        self.agent = self.stage('TEST_WORKER')
        source, off, rules = look()
        self.assertIn('builtin', source)
        self.assertNotIn('sandbox', rules)
        self.assertEqual(on, off)

    @unittest.skipUnless(WRAPPERS.exists(), 'needs the real sudo, so it runs only outside the Nix build')
    def test_sudo(self):
        # The real root and /run of this machine, with the disposable home. Inside the sandbox only.
        self.allow()
        self.path = f'{WRAPPERS.parent}:/run/current-system/sw/bin:{self.path}'
        by_name, by_path, status = self.pi('sudo -n true && echo ROOT', f'{WRAPPERS} -n true && echo ROOT',
                                           'grep NoNewPrivs /proc/self/status; ls /run', real=True)
        for reply in [by_name, by_path]:
            self.assertRegex(reply, r'Command exited with code \d+')
            self.assertNotIn('ROOT', reply)
        self.assertRegex(status, r'NoNewPrivs:\s+1')
        self.assertNotIn('wrappers', status)
