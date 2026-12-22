"""A saved or running session resumes, or names the one command that recovers it. No real inference."""
import asyncio
import fcntl
import json
import os
from pathlib import Path
import pty
import re
import select
import shlex
import shutil
import struct
import subprocess
import sys
import termios
import time
import unittest

import pyte
import test_native
from profiles import RUNTIME

FIRST = 'review the parser: FIRST_REQUEST'


def claude_cli(binary):
    """A scripted Claude Code that, like the real one, keeps the transcript the bridge forks from."""
    binary.parent.mkdir(parents=True, exist_ok=True)
    binary.write_text('#!' + sys.executable + ' -I\n' + r'''
import json,os,re,sys,uuid
from pathlib import Path
if sys.argv[1:] == ['--version']:
    print('2.1.354')
    sys.exit()
if sys.argv[1:] == ['auth','status','--json']:
    print(json.dumps(dict(loggedIn=True,authMethod='claude.ai',apiProvider='firstParty',subscriptionType='max')))
    sys.exit()
args=[part for arg in sys.argv for part in (arg.split('=',1) if arg.startswith('--') else [arg])]
opt=lambda name: args[args.index(name)+1] if name in args else None
projects=Path.home()/'.claude/projects'/re.sub('[^a-zA-Z0-9]','-',os.getcwd())
projects.mkdir(parents=True,exist_ok=True)
resume,model=opt('--resume'),opt('--model')
sid=opt('--session-id') or resume
file=projects/(sid+'.jsonl')
rows=[]
if resume:
    for line in (projects/(resume+'.jsonl')).read_text().splitlines():
        try: rows.append(json.loads(line))
        except ValueError: pass
    if '--fork-session' in args:
        cut=[r.get('uuid') for r in rows].index(opt('--resume-session-at'))
        rows=[dict(r,sessionId=sid) for r in rows[:cut+1]]
        file.write_text(''.join(json.dumps(r)+'\n' for r in rows))
def keep(kind,ident,message):
    parent=next((r['uuid'] for r in reversed(rows) if r.get('uuid')),None)
    rows.append(dict(type=kind,uuid=ident,parentUuid=parent,sessionId=sid,cwd=os.getcwd(),message=message))
    if 'CLAUDE_CODE_SKIP_PROMPT_HISTORY' not in os.environ:
        with file.open('a') as out: out.write(json.dumps(rows[-1])+'\n')
def send(kind,ident=None,**kwargs):
    print(json.dumps(dict(type=kind,session_id=sid,uuid=ident or str(uuid.uuid4()),**kwargs)),flush=True)
for line in sys.stdin:
    req=json.loads(line)
    if req['type']=='control_request':
        send('control_response',response=dict(subtype='success',request_id=req['request_id'],response={}))
    if req['type']!='user':
        continue
    keep('user',req['uuid'],req['message'])
    with Path.home().joinpath('claude-requests').open('a') as out: out.write(json.dumps(rows)+'\n')
    send('system',subtype='init',tools=[],mcp_servers=[],model=model)
    send('user',req['uuid'],message=req['message'],parent_tool_use_id=None,isReplay=True)
    usage=dict(input_tokens=1,output_tokens=10,cache_creation_input_tokens=0,cache_read_input_tokens=0)
    msg=dict(id='msg_'+uuid.uuid4().hex,type='message',role='assistant',model=model,content=[],stop_reason=None,usage=usage)
    text='REPLY_%d'%len(rows)
    steps=[dict(type='message_start',message=msg),
           dict(type='content_block_start',index=0,content_block=dict(type='text',text='')),
           dict(type='content_block_delta',index=0,delta=dict(type='text_delta',text=text)),
           dict(type='content_block_stop',index=0),
           dict(type='message_delta',delta=dict(stop_reason='end_turn'),usage=usage),dict(type='message_stop')]
    said=json.dumps(req['message'])
    # After a crash the bridge sends the unanswered message together with the next one.
    hang='INTERRUPT_ME' in said and 'AFTER_CRASH' not in said
    for step in steps[:3] if hang else steps:
        send('stream_event',event=step,parent_tool_use_id=None)
    if hang:
        continue
    msg.update(content=[dict(type='text',text=text)],stop_reason='end_turn')
    ident=str(uuid.uuid4())
    keep('assistant',ident,msg)
    send('assistant',ident,message=msg,parent_tool_use_id=None)
    send('result',subtype='success',result=text,is_error=False,num_turns=1,usage=usage,modelUsage={model:{}},
         duration_ms=100,duration_api_ms=100,total_cost_usd=0,permission_denials=[])
''')
    binary.chmod(0o700)


class Rpc:
    """One running Pi, driven like an attached client."""
    def __init__(self, fixture, *args):
        self.fixture, self.args, self.notes = fixture, args, []

    async def __aenter__(self):
        f = self.fixture
        self.proc = await asyncio.create_subprocess_exec(
            RUNTIME['pi'], '--mode', 'rpc', *self.args, cwd=f.work, limit=2 ** 24,
            env=dict(HOME=str(f.home), TMPDIR=str(f.home), PATH=os.environ['PATH'], PI_OFFLINE='1'),
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        return self

    async def __aexit__(self, *_):
        if self.proc.returncode is None:
            self.proc.terminate()
        await self.proc.wait()

    async def send(self, kind, until='response', **args):
        self.proc.stdin.write(json.dumps(dict(type=kind, **args)).encode() + b'\n')
        await self.proc.stdin.drain()
        while line := await self.proc.stdout.readline():
            event = json.loads(line)
            if event.get('method') == 'notify':
                self.notes.append(event['message'])
            if event['type'] == 'message_end' and event['message'].get('stopReason') == 'error':
                raise AssertionError(event['message'].get('errorMessage'))
            if event['type'] == until:
                return event
        raise AssertionError(f'Pi exited before {until}: {self.notes}')

    async def prompt(self, text):
        await self.send('prompt', 'agent_settled', message=text)


def valid(path):
    """The entries Pi can read. A crash may leave a partial line."""
    lines = []
    for line in path.read_text().splitlines():
        try:
            json.loads(line)
        except ValueError:
            continue
        lines.append(line)
    return lines


class Recovery(unittest.TestCase):
    def fixture(self, build='test_review_restore_and_mismatch'):
        """Reuse a staged home from test_native. The method name selects the build."""
        self.f = test_native.Native(build)
        self.addCleanup(self.f.doCleanups)
        self.f.setUp()
        return self.f

    def saved(self, *build):
        f = self.fixture(*build)
        f.pi(prompt=FIRST)
        return Path(f.session())

    def run_pi(self, *args, prompt='continue', **env):
        before = len(self.f.s.requests)
        proc = subprocess.run([RUNTIME['pi'], '--mode', 'json', *args, '--', prompt], cwd=self.f.work,
                              env=dict(HOME=str(self.f.home), TMPDIR=str(self.f.home), PATH=os.environ['PATH'],
                                       PI_OFFLINE='1', **env),
                              capture_output=True, stdin=subprocess.DEVNULL, timeout=40)
        return self.f.s.requests[before:], proc.stderr.decode()

    def recover(self, path, blocked):
        """Resume, following at most the one displayed command. Saved entries must survive."""
        kept = valid(path)
        requests, error = self.run_pi('--session', str(path))
        self.assertEqual(not requests, blocked, error)
        if blocked:
            role = re.search(r'Run /role recover ([a-z-]+)', error)
            command = re.search(r'run `([^`]+)`', error, re.I)
            self.assertEqual(bool(role) + bool(command), 1, error)
            if role:  # The documented form of this command outside the TUI.
                requests, error = self.run_pi('--session', str(path), '--role', role[1],
                                              '--adopt-role-for', json.loads(kept[0])['id'])
            elif command[1].startswith('pi '):
                requests, error = self.run_pi(*shlex.split(command[1])[1:])
            else:
                subprocess.run(command[1], shell=True, check=True, env=dict(HOME=str(self.f.home), PATH=os.environ['PATH']))
                requests, error = self.run_pi('--session', str(path))
            self.assertTrue(requests, error)
        self.assertIn(FIRST, str(requests[0]['messages']))
        self.assertEqual(valid(path)[:len(kept)], kept)
        again, error = self.run_pi('--session', str(path))  # Recovered for good.
        self.assertTrue(again, error)
        return requests[0]

    def test_changed_permissions(self):
        path = self.saved()
        self.f.restrict()
        self.recover(path, blocked=True)

    def test_unusable_saved_model(self):
        path = self.saved()
        rows = list(map(json.loads, path.read_text().splitlines()))
        choice = next(r for r in rows if r.get('customType') == 'pi-harness:selection/v1')
        copy = self.f.home / "it's saved.jsonl"

        def save(data):
            copy.write_text(''.join(json.dumps(dict(r, data=data) if r is choice else r) + '\n' for r in rows))
        for data in ({'model': 'claude-bridge/claude-opus-5-6', 'effort': 'high'},  # Claude was switched off.
                     {'model': 'openai/gpt-0-gone', 'effort': 'high'}, {'model': 7, 'effort': 'high'},
                     {'model': 'openai/gpt-6.2-sol'}, None):
            with self.subTest(data=data):
                save(data)
                self.assertEqual(self.recover(copy, blocked=True)['model'], 'gpt-6.2-sol')
        # Permissions changed as well: the command carries both.
        save({'model': 'openai/gpt-0-gone', 'effort': 'high'})
        self.f.restrict()
        _, error = self.run_pi('--session', str(copy), '--role', 'reviewer', '--adopt-role-for', rows[0]['id'])
        command = shlex.split(re.search(r'run `(pi [^`]+)`', error)[1])
        requests, error = self.run_pi(*command[1:])
        self.assertTrue(requests, error)

    def test_invalid_role_models(self):
        path = self.saved()
        file = self.f.agent / 'role-models.json'
        good = json.dumps({'tester': {'model': 'sol', 'effort': 'high'}})
        for text, mode in [('{"tester": ', 0o600), ('[]', 0o600), ('{"gone": {}}', 0o600), (good, 0o644), ('\xff', 0o600)]:
            with self.subTest(text=text, mode=mode):
                file.write_text(text, 'latin-1')
                file.chmod(mode)
                self.recover(path, blocked=True)
                self.assertEqual((self.f.agent / 'role-models.json.bad').read_text('latin-1'), text)

    def test_invalid_settings(self):
        path = self.saved()
        file = self.f.agent / 'settings.json'
        good = json.loads(file.read_text())
        for text in ['{"retry": ', '[]', json.dumps(dict(good, retry='off')), json.dumps(dict(good, cacheWarming='on')),
                     json.dumps({k: v for k, v in good.items() if k != 'retry'}),
                     json.dumps(dict(good, compaction={'modelOverrides': {'openai/gpt-6.2-sol': {'reserveTokens': '9'}}}))]:
            with self.subTest(text=text):
                file.write_text(text)
                self.recover(path, blocked=True)
                self.assertEqual((self.f.agent / 'settings.json~').read_text(), text)
        file.unlink()
        self.recover(path, blocked=True)

    def test_crash_truncates_last_line(self):
        path = self.saved()
        lines = path.read_text().splitlines()
        user = next(i for i, line in enumerate(lines) if json.loads(line).get('message', {}).get('role') == 'user')
        copy = self.f.home / 'crashed.jsonl'
        self.assertGreater(len(lines), user + 1)
        for cut in range(user + 1, len(lines)):
            with self.subTest(line=json.loads(lines[cut])['type']):
                copy.write_text('\n'.join(lines[:cut] + [lines[cut][:len(lines[cut]) // 2]]))
                self.recover(copy, blocked=False)

    def claude(self):
        """A session that starts on OpenAI, so the bridge writes the first Claude transcript itself."""
        path = self.saved('test_native_fable')
        claude_cli(self.f.home / '.local/bin/claude')
        return path

    def claude_requests(self):
        return (self.f.home / 'claude-requests').read_text().splitlines()

    def replies(self, path):
        return [r['message'] for r in map(json.loads, valid(path)) if r.get('message', {}).get('role') == 'assistant']

    def test_interrupted_claude_turn(self):
        path = self.claude()

        async def interrupt():
            async with Rpc(self.f, '--session', str(path), '--model', 'fable') as pi:
                await pi.prompt('SECOND_REQUEST')
                for text in ('INTERRUPT_ME', 'INTERRUPT_ME again'):
                    await pi.send('prompt', 'message_update', message=text)
                    await pi.send('abort', 'agent_settled')
                await pi.prompt('AFTER_INTERRUPT')
                self.assertIsNone(self.replies(path)[-1].get('errorMessage'))
                await pi.send('prompt', 'message_update', message='INTERRUPT_ME at last')
                pi.proc.kill()  # A crash in the middle of a reply.
                await pi.proc.wait()
        asyncio.run(asyncio.wait_for(interrupt(), 40))
        for file in [path, *(self.f.home / '.claude/projects').rglob('*.jsonl')]:
            with file.open('a') as out:
                out.write('{"type":"assistant","uuid":"cut sh')
        self.run_pi('--session', str(path), prompt='AFTER_CRASH')
        last = self.replies(path)[-1]
        self.assertEqual((last['stopReason'], last.get('errorMessage')), ('stop', None))
        for text in (FIRST, 'SECOND_REQUEST', 'AFTER_INTERRUPT', 'AFTER_CRASH'):
            self.assertIn(text, self.claude_requests()[-1])
        self.assertEqual(len(self.f.s.requests), 1)  # Never a silent fallback to OpenAI.

    def test_role_checks_after_claude_request(self):
        # The SDK changes Pi's own environment, so only a second check in the same process shows it.
        path = self.claude()

        async def check():
            async with Rpc(self.f, '--session', str(path), '--model', 'fable') as pi:
                await pi.prompt('SECOND_REQUEST')
                await pi.send('set_model', provider='claude-bridge', modelId='claude-opus-5-6')
                await pi.prompt('THIRD_REQUEST')
                state = await pi.send('get_state')
                self.assertEqual(state['data']['model']['id'], 'claude-opus-5-6', pi.notes)
        asyncio.run(asyncio.wait_for(check(), 40))
        self.assertEqual(self.replies(path)[-1]['model'], 'claude-opus-5-6')
        self.assertIn('SECOND_REQUEST', self.claude_requests()[-1])

    def test_environment_override_is_named(self):
        path = self.claude()
        for name, args in [('CLAUDE_CONFIG_DIR', ['--model', 'fable']), ('OPENAI_BASE_URL', [])]:
            requests, error = self.run_pi('--session', str(path), *args, **{name: '/private/value'})
            self.assertFalse(requests)
            self.assertIn(f'run `unset {name}`', error)
            self.assertNotIn('/private/value', error)
        self.assertFalse((self.f.home / 'claude-requests').exists())

    def tui(self, *args):
        f = self.f
        settings = f.agent / 'settings.json'
        settings.write_text(json.dumps(dict(json.loads(settings.read_text()), lastChangelogVersion='1.10.0')))
        screen = pyte.Screen(122, 54)
        stream = pyte.ByteStream(screen)
        fd, slave = pty.openpty()
        self.addCleanup(os.close, fd)
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH', 54, 122, 0, 0))
        proc = subprocess.Popen([RUNTIME['pi'], *args], cwd=f.work, start_new_session=True,
                                env=dict(HOME=str(f.home), TMPDIR=str(f.home), PATH=RUNTIME['tools'],
                                         SHELL=RUNTIME['shell'], TERM='xterm-256color', LANG='C.UTF-8', PI_OFFLINE='1'),
                                stdin=slave, stdout=slave, stderr=slave)
        os.close(slave)
        self.addCleanup(proc.wait, 8)
        self.addCleanup(proc.terminate)

        def expect(text, send=b''):
            os.write(fd, send)
            deadline = time.monotonic() + 15
            while text not in ' '.join(' '.join(screen.display).split()):  # Messages wrap.
                if time.monotonic() > deadline or proc.poll() is not None:
                    self.fail(f'Expected {text}: ' + '\n'.join(row.rstrip() for row in screen.display))
                if select.select([fd], [], [], .1)[0]:
                    data = os.read(fd, 65536)
                    if b'\033[?u' in data:
                        os.write(fd, b'\033[?0u')
                    stream.feed(data)
        return expect

    def test_displayed_recovery_command(self):
        path = self.saved()
        self.f.restrict()
        expect = self.tui('--session', str(path))
        expect('/role recover reviewer')
        expect('Resume as reviewer', b'/role recover reviewer\r')
        expect('Recovered reviewer', b'\r')
        self.f.s.answer = 'ANSWER_AFTER_RECOVERY'
        expect('ANSWER_AFTER_RECOVERY', b'continue\r')
        self.assertIn(FIRST, str(self.f.s.requests[-1]['messages']))

    def test_configuration_switch(self):
        # Activation replaces the links under a running session, which keeps the old code.
        f = self.fixture('test_automode_shell')
        expect = self.tui('--role', 'engineer', '--model', 'astra')
        expect('engineer · gpt-6.3-astra')
        old, new = f.home / 'fixture-policy', f.home / 'next-policy'
        shutil.copytree(old, new)
        for name in ['agents', 'extensions/subagent', 'extensions/pi-permission-system']:
            (f.agent / name).unlink()
            (f.agent / name).symlink_to(new / name)
        (f.home / 'next.json').write_text((f.home / 'runtime.json').read_text().replace(str(old), str(new)))
        lookup, index = f.home / 'next-lookup', f.agent / 'extensions/pi-harness/index.ts'
        lookup.write_text((f.home / 'lookup').read_text().replace('/runtime.json', '/next.json'))
        lookup.chmod(0o700)
        index.write_text(index.read_text().replace(f"'{f.home}/lookup'", f"'{lookup}'"))
        f.s.reviews, f.s.answer = [], 'REFUSED_IT'
        f.s.jobs = [('bash', {'command': 'touch made'})]
        expect('REFUSED_IT', b'make the file\r')
        expect('Automatic review stopped.')
        expect('run /reload')
        self.assertFalse((f.work / 'made').exists())  # The check itself is as strict as before.
        expect('Reloaded keybindings', b'/reload\r')
        f.s.reviews, f.s.answer = ['0'], 'MADE_IT'
        f.s.jobs = [('bash', {'command': 'touch made'})]
        expect('MADE_IT', b'try again\r')
        self.assertTrue((f.work / 'made').exists())
        self.assertIn('make the file', str(f.s.requests[-1]['messages']))

    def compacted(self, *prompts):
        """A session whose saved summary is wrong about what the user decided."""
        f = self.fixture('test_context_baseline')
        f.pi('--role', 'engineer', prompt=prompts[0])
        path = Path(f.session())
        for prompt in prompts[1:]:
            self.run_pi('--session', str(path), prompt=prompt)
        tail = json.loads(path.read_text().splitlines()[-1])
        with path.open('a') as out:
            out.write(json.dumps(dict(type='compaction', id='cef0343a', firstKeptEntryId='cef0343a', tokensBefore=90000,
                                      summary='The database is undecided.', parentId=tail['id'],
                                      timestamp=tail['timestamp'])) + '\n')
        requests, error = self.run_pi('--session', str(path), prompt='what is next?')
        self.assertTrue(requests, error)
        return str(requests[0]['messages'])

    def test_decisions_outlive_a_long_history(self):
        text = self.compacted('OLD_TOPIC ' * 700, 'We use SQLite, not Postgres. Decided.', 'thanks')
        self.assertIn('We use SQLite, not Postgres. Decided.', text)
        self.assertNotIn('OLD_TOPIC', text)
        self.assertIn('Newest 2 of 3 messages', text)
        self.assertIn('search recall first', text)

    def test_wrong_summary_prompts_recall(self):
        text = self.compacted('We use SQLite, not Postgres. Decided.')
        self.assertIn('We use SQLite, not Postgres. Decided.', text)
        self.assertIn('search recall first', text)


if __name__ == '__main__':
    unittest.main()
