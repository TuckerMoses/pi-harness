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
from unittest.mock import patch

import pyte
import test_native
from profiles import RUNTIME

FIRST = 'review the parser: FIRST_REQUEST'


def claude_cli(binary):
    """A scripted Claude Code that, like the real one, keeps the transcript the bridge forks from.

    claude-script.json maps a word in the prompt to steps: dict(tool=, input=, text=, limit=), or a last dict(text=).
    Pi runs each tool. While the file claude-limit exists every request is refused; limit=True creates it during that tool.
    """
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
class Interrupted(Exception): pass
def receive():
    line=sys.stdin.readline()
    if not line: sys.exit()
    req=json.loads(line)
    if req['type']=='control_request':
        send('control_response',response=dict(subtype='success',request_id=req['request_id'],response={}))
        if req['request']['subtype']=='interrupt': raise Interrupted
    return req
limit=Path.home()/'claude-limit'
usage=dict(input_tokens=1,output_tokens=10,cache_creation_input_tokens=0,cache_read_input_tokens=0)
def reply():
    return dict(id='msg_'+uuid.uuid4().hex,type='message',role='assistant',model=model,content=[],stop_reason=None,usage=usage)
def refuse():
    send('rate_limit_event',rate_limit_info=dict(status='rejected',rateLimitType='five_hour'))
def request():
    with Path.home().joinpath('claude-requests').open('a') as out: out.write(json.dumps(rows)+'\n')
    refused=limit.exists()
    if refused: refuse()
    return not refused
def user(req):
    keep('user',req['uuid'],req['message'])
    send('user',req['uuid'],message=req['message'],parent_tool_use_id=None,isReplay=True)
def call(step):
    """One reply that calls a tool, and the result that Pi returns for it."""
    msg=reply()
    tool=dict(type='tool_use',id='toolu_'+uuid.uuid4().hex,name='mcp__custom-tools__'+step['tool'],input=step['input'])
    blocks=[*([dict(type='text',text=step['text'])] if 'text' in step else []),tool]
    def event(**kwargs): send('stream_event',event=kwargs,parent_tool_use_id=None)
    event(type='message_start',message=msg)
    for i,block in enumerate(blocks):
        event(type='content_block_start',index=i,content_block=dict(block,**(dict(input={}) if block is tool else dict(text=''))))
        event(type='content_block_delta',index=i,delta=dict(type='input_json_delta',partial_json=json.dumps(tool['input']))
              if block is tool else dict(type='text_delta',text=block['text']))
        ident=str(uuid.uuid4())
        keep('assistant',ident,dict(msg,content=[block]))
        send('assistant',ident,message=dict(msg,content=[block]),parent_tool_use_id=None)
        event(type='content_block_stop',index=i)
    event(type='message_delta',delta=dict(stop_reason='tool_use'),usage=usage)
    event(type='message_stop')
    asked=str(uuid.uuid4())
    print(json.dumps(dict(type='control_request',request_id=asked,request=dict(subtype='mcp_message',server_name='custom-tools',
        message=dict(jsonrpc='2.0',id=1,method='tools/call',params=dict(name=step['tool'],arguments=step['input'],
            _meta={'claudecode/toolUseId':tool['id']}))))),flush=True)
    if step.get('limit'):
        limit.touch()
        refuse()
    def result(content,failed,*more):
        req=dict(uuid=str(uuid.uuid4()),message=dict(role='user',content=[
            dict(type='tool_result',tool_use_id=tool['id'],content=content,is_error=failed),*more]))
        keep('user',req['uuid'],req['message'])
        send('user',req['uuid'],message=req['message'],parent_tool_use_id=None)
    steers=[]
    try:
        while (req:=receive())['type']!='control_response' or req['response']['request_id']!=asked:
            if req['type']=='user': steers.append(req)
    except Interrupted:
        result('Interrupted',True,dict(type='text',text='[Request interrupted by user for tool use]'))
        raise
    answer=req['response']['response']['mcp_response']['result']
    result(answer['content'],bool(answer.get('isError')))
    for req in steers: user(req)
def steps_for(said):
    """Runs the scripted tools. The text of the last reply, or None if a limit ended the turn."""
    script=Path.home()/'claude-script.json'
    script=json.loads(script.read_text()) if script.exists() else {}
    for step in next((steps for word,steps in script.items() if word in said),[]):
        if not request(): return
        if 'tool' not in step: return step['text']
        call(step)
    if request(): return 'REPLY_%d'%len(rows)
def next_prompt():
    while True:
        try:
            req=receive()
            if req['type']!='user': continue
            send('system',subtype='init',tools=[],mcp_servers=[],model=model)
            user(req)
            text=steps_for(json.dumps(req['message']))
            if text: return req,text
        except Interrupted: pass
while True:
    req,text=next_prompt()
    msg=reply()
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
        rows = path.read_text()
        self.f.restrict()
        # A worker's record keeps the rules it was started with, and so does another folder's.
        for old, new in [('"child":false', '"child":true'), (f'"cwd":"{self.f.work}"', '"cwd":"/other"')]:
            self.assertIn(old, rows)
            other = self.f.home / 'other.jsonl'
            other.write_text(rows.replace(old, new))
            self.assertFalse(self.run_pi('--session', str(other))[0])
            self.assertEqual(other.read_text(), rows.replace(old, new))
        # The owner's session continues in its role under the current rules, and says so once.
        kept = valid(path)
        [request], error = self.run_pi('--session', str(path))
        self.assertIn('continues as reviewer under the current rules', error)
        self.assertIn(FIRST, str(request['messages']))
        self.assertEqual(request['model'], 'gpt-6.2-sol')
        self.assertEqual(valid(path)[:len(kept)], kept)
        [request], error = self.run_pi('--session', str(path))
        self.assertNotIn('Permission rules changed', error)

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
        # Permissions changed as well: still one command, and no silent change of model.
        self.f.restrict()
        save({'model': 'openai/gpt-0-gone', 'effort': 'high'})
        before = copy.read_text()
        for args in ([], ['--thinking', 'high'], ['--model', 'openai/gpt-0-gone']):
            with self.subTest(args=args):
                requests, error = self.run_pi('--session', str(copy), *args)
                self.assertFalse(requests)
                self.assertIn('openai/gpt-0-gone', error)
                self.assertNotIn('/role recover', error)
                self.assertEqual(copy.read_text(), before)  # Nothing accepted or switched yet.
        self.assertEqual(self.recover(copy, blocked=True)['model'], 'gpt-6.2-sol')
        # A usable model on the command line is all it needs.
        save({'model': 'openai/gpt-0-gone', 'effort': 'high'})
        [request], error = self.run_pi('--session', str(copy), '--model', 'openai/gpt-6.3-astra')
        self.assertEqual(request['model'], 'gpt-6.3-astra')
        self.assertIn('continues as reviewer', error)
        # A mistyped flag does not blame a saved model that works.
        requests, error = self.run_pi('--session', str(copy), '--model', 'openai/gpt-0-gone')
        self.assertFalse(requests)
        self.assertNotIn('Saved model', error)
        # The documented form without a model still leads to the same command.
        save({'model': 'openai/gpt-0-gone', 'effort': 'high'})
        _, error = self.run_pi('--session', str(copy), '--role', 'reviewer', '--adopt-role-for', rows[0]['id'])
        command = shlex.split(re.search(r'run `(pi [^`]+)`', error)[1])
        requests, error = self.run_pi(*command[1:])
        self.assertTrue(requests, error)

    def compact(self, path, summary='Earlier work.', keep=None):
        """Append a compaction. Pi does not know the context size until the next reply."""
        tail = json.loads(path.read_text().splitlines()[-1])
        with path.open('a') as out:
            out.write(json.dumps(dict(type='compaction', id='cef0343a', firstKeptEntryId=keep or 'cef0343a',
                                      tokensBefore=90000, summary=summary, parentId=tail['id'],
                                      timestamp=tail['timestamp'])) + '\n')

    def test_unusable_model_after_compaction(self):
        path = self.claude()
        rows = list(map(json.loads, path.read_text().splitlines()))
        next(r for r in rows if r.get('customType') == 'pi-harness:selection/v1')['data']['model'] = 'openai/gpt-0-gone'
        copy = self.f.home / 'compacted.jsonl'

        def save(tokens=None):
            if tokens:
                last = next(r['message'] for r in reversed(rows) if r.get('message', {}).get('role') == 'assistant')
                last['usage'].update(input=tokens, totalTokens=tokens)
            copy.write_text(''.join(json.dumps(r) + '\n' for r in rows))
        first = next(r['id'] for r in rows if r.get('message', {}).get('role') == 'user')
        save()
        self.compact(copy, keep=first)
        self.assertEqual(self.recover(copy, blocked=True)['model'], 'gpt-6.2-sol')
        # An estimate is still a limit: a summary too large for the window is refused.
        save()
        self.compact(copy, summary='x' * 600_000, keep=first)
        requests, error = self.run_pi('--session', str(copy), '--model', 'sol')
        self.assertFalse(requests)
        self.assertIn('context too small', error)
        # Too large for the role's default: name an enabled model that can hold it, or say there is none.
        save(300_000)
        requests, error = self.run_pi('--session', str(copy))
        self.assertFalse(requests)
        self.assertIn('--model claude-bridge/claude-opus-5-6', error)
        save(2_000_000)
        requests, error = self.run_pi('--session', str(copy))
        self.assertFalse(requests)
        self.assertIn('too large for every enabled model', error)
        # The same search answers when permissions changed too.
        self.f.restrict()
        requests, error = self.run_pi('--session', str(copy))
        self.assertFalse(requests)
        self.assertIn('too large for every enabled model', error)
        self.assertNotIn('/role recover', error)
        save(300_000)
        requests, error = self.run_pi('--session', str(copy))
        self.assertFalse(requests)
        self.assertIn('--model claude-bridge/claude-opus-5-6', error)

    def test_unsupported_role_record(self):
        path = self.saved()
        rows = list(map(json.loads, path.read_text().splitlines()))
        role = next(r for r in rows if r.get('customType') == 'pi-harness:role/v1')
        original, copy = role['data'], self.f.home / 'newer.jsonl'
        role['customType'] = 'pi-harness:role/v2'

        def save(data):
            role['data'] = data
            copy.write_text(''.join(json.dumps(r) + '\n' for r in rows))
        # The record claims a writer. Recovery must not believe it.
        for data in (dict(original, role='orchestrator'), None):
            with self.subTest(data=data):
                save(data)
                tools = self.recover(copy, blocked=True)['tools']
                self.assertEqual({t['function']['name'] for t in tools}, {'read', 'ls', 'grep', 'find'})
        save(dict(original, child=True))
        requests, error = self.run_pi('--session', str(copy), '--role', 'reviewer', '--adopt-role-for', rows[0]['id'])
        self.assertFalse(requests)
        self.assertIn('Unsupported worker record', error)
        save(dict(original, role='orchestrator'))
        expect = self.tui('--session', str(copy))
        expect('/role recover general')
        expect('Resume as scout', b'/role recover scout\r')
        expect('Recovered scout', b'\r')

    def mixed(self):
        """Claude and OpenAI defaults with Herdr workers, in a terminal that is not Herdr."""
        with patch.dict(os.environ, TEST_FABLE_NATIVE=os.environ['TEST_MIXED']):
            f = self.fixture('test_native_fable')
        claude_cli(f.home / '.local/bin/claude')
        runtime = f.home / 'runtime.json'
        runtime.write_text(json.dumps(dict(json.loads(runtime.read_text()), modelPreset='claude', panes=True,
                                           claudeEnabled=True)))
        self.default_model()
        return f

    def default_model(self):
        settings = self.f.agent / 'settings.json'
        settings.write_text(json.dumps(dict(json.loads(settings.read_text()), defaultProvider='openai',
                                            defaultModel='gpt-6-luna')))

    def test_lead_outside_herdr(self):
        f = self.mixed()
        f.pi('--role', 'engineer', '--model', 'astra', prompt=FIRST)
        path = Path(f.session())
        path.write_text(path.read_text().replace('"engineer"', '"orchestrator"'))  # Saved inside Herdr.
        requests, error = self.run_pi('--session', str(path))
        self.assertTrue(requests, error)
        self.assertIn('Delegation needs Herdr', error)
        self.assertIn(FIRST, str(requests[0]['messages']))
        self.assertIn('Own scope, budget', str(requests[0]['messages']))
        tools = {t['function']['name'] for t in requests[0]['tools']}
        self.assertIn('write', tools)
        self.assertNotIn('subagent', tools)
        expect = self.tui('--session', str(path))
        expect('orchestrator · gpt-6.3-astra')
        expect('Switched from orchestrator to frontend-design', b'/role frontend-design\r')

    def test_mistyped_role_changes_nothing(self):
        self.fixture()
        self.default_model()
        expect = self.tui()
        expect('Role: auto')
        expect('Role unchanged', b'/role enginer\r')
        expect('scout · gpt-6-luna · low', b'/role scout\r')

    def test_provisional_retries_after_failed_classification(self):
        f = self.fixture('test_decisions_provisional')
        f.router()

        async def refused(pi, text):
            count = len(pi.notes)
            await pi.send('prompt', message=text)
            while not any('Auto role blocked' in note for note in pi.notes[count:]):
                await pi.send('get_state')

        async def check():
            f.choices = ['general', 429, 'engineer']
            async with Rpc(f) as pi:
                await pi.prompt('help me')
                await refused(pi, 'build the parser')
                self.assertEqual(len(f.s.requests), 1)
                await pi.prompt('build the parser')
                self.assertIn('write', {t['function']['name'] for t in f.s.requests[-1]['tools']})
            self.assertEqual((len(f.calls), len(f.s.requests)), (3, 2))
            # Without any role there is nothing to fall back to: stay closed, and stop asking.
            f.choices = [429]
            async with Rpc(f) as pi:
                await refused(pi, 'build the parser')
                await refused(pi, 'build the parser')
            self.assertEqual((len(f.calls), len(f.s.requests)), (4, 2))
        asyncio.run(asyncio.wait_for(check(), 40))

    def test_provisional_provider_change_is_confirmed(self):
        f = self.mixed()
        ext = f.agent / 'extensions/pi-harness'
        routed = (Path(os.environ['TEST_DECISIONS']) / 'index.ts').read_text()
        index = (ext / 'index.ts').read_text()
        self.assertIn("const decisions = '';", index)
        (ext / 'index.ts').write_text(index.replace("const decisions = '';", re.search(r"const decisions = '.+';", routed)[0]))
        (ext / 'router').write_text('gemini\n')
        f.router()
        f.choices = ['general', 'frontend-design', 'frontend-design']
        self.run_pi(prompt=FIRST)
        path = f.session()
        # Nobody can confirm here, so the conversation stays with Claude.
        _, error = self.run_pi('--session', path, prompt='design the page')
        self.assertIn('Still general (provisional)', error)
        self.assertEqual((len(self.claude_requests()), f.s.requests), (2, []))
        ask = 'Switch to frontend-design on openai/gpt-6.3-astra?'
        # The reply is on screen before the turn has ended, and commands are refused until then.
        (f.agent / 'extensions/settled.ts').write_text(
            "export default pi => { pi.on('agent_settled', (_, ctx) => ctx.ui.notify('TURN_ENDED', 'info')); };\n")
        expect = self.tui('--session', path)
        expect('general (provisional) · claude-sonnet-5-6')
        expect(ask, b'design it now\r')
        expect('REPLY_5', b'\x1b')
        expect('TURN_ENDED')
        self.assertEqual((len(self.claude_requests()), f.s.requests), (3, []))
        expect('Role unchanged', b'/role enginer\r')
        expect(ask, b'/role frontend-design\r')
        # Another session changes the default while the question is open. The answer covers what it asked.
        defaults = f.agent / 'role-models.json'
        defaults.touch(0o600)
        defaults.write_text(json.dumps({'frontend-design': {'model': 'openai/gpt-6.2-sol', 'effort': 'low'}}))
        expect('frontend-design · gpt-6.3-astra · high', b'\r')
        self.assertEqual(f.s.requests, [])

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
            deadline = time.monotonic() + 40  # Only reached on failure. Other checks can load the machine.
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
        # A record from another version: nothing in it is trusted, so the owner names the role.
        path = self.saved()
        path.write_text(path.read_text().replace('pi-harness:role/v1', 'pi-harness:role/v0'))
        expect = self.tui('--session', str(path))
        expect('/role recover')
        expect('Resume as reviewer', b'/role recover reviewer\r')
        before = path.read_text()
        expect('/role recover', b'\x1b')
        time.sleep(.25)
        self.assertEqual(path.read_text(), before)  # Cancelled.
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

    def compacted(self, *prompts, ask='what is next?'):
        """A session whose saved summary is wrong about what the user decided."""
        f = self.fixture('test_context_baseline')
        f.pi('--role', 'engineer', prompt=prompts[0])
        path = Path(f.session())
        for prompt in prompts[1:]:
            self.run_pi('--session', str(path), prompt=prompt)
        self.compact(path, summary='The database is undecided.')
        requests, error = self.run_pi('--session', str(path), prompt=ask)
        self.assertTrue(requests, error)
        return str(requests[0]['messages'])

    def test_decisions_outlive_a_long_history(self):
        text = self.compacted('OLD_TOPIC ' * 700, 'We use SQLite, not Postgres. Decided.', 'thanks')
        self.assertIn('We use SQLite, not Postgres. Decided.', text)
        self.assertNotIn('OLD_TOPIC', text)
        self.assertIn('Newest 2 of 3 messages', text)
        self.assertIn('search recall first', text)

    def test_replaced_instruction_is_not_replayed(self):
        # The question shares two words with the old instruction and none with its correction.
        ask = 'What is the database choice?'
        text = self.compacted('Database choice: use MySQL', 'x' * 6100, 'Correction: use SQLite instead', ask=ask)
        self.assertNotIn('MySQL', text)
        self.assertIn('Correction: use SQLite instead', text)
        self.assertIn('Newest 1 of 3 messages', text)
        self.assertIn('Use recall to verify', text)
        content = self.f.s.requests[-1]['messages'][-1]['content']
        self.assertEqual(content if isinstance(content, str) else [part['text'] for part in content],
                         ask if isinstance(content, str) else [ask])

    def test_recall_offsets(self):
        # Lowercase İ is two characters long.
        f = self.fixture('test_context_baseline')
        text = 'İ' * 400 + ' NEEDLE_ONE (a.b) ' + 'İ' * 400 + ' NEEDLE_TWO'
        f.pi('--role', 'engineer', '--model', 'astra', prompt=text)
        path = Path(f.session())
        self.compact(path)
        first, second = text.index('NEEDLE_ONE'), text.index('NEEDLE_TWO')
        f.s.jobs = [('recall', {'query': 'needle_'}), ('recall', {'query': 'needle_', 'offset': first + 1}),
                    ('recall', {'query': '(A.B)'}), ('recall', {'query': 'a.b.'})]
        self.run_pi('--session', str(path))
        replies = [r['messages'][-1] for r in f.s.requests[-4:]]
        for reply, at, word in ((replies[0], first, 'NEEDLE_ONE'), (replies[1], second, 'NEEDLE_TWO'),
                                (replies[2], text.index('(a.b)'), 'a.b')):
            self.assertIn(f'@{at}]', str(reply))
            self.assertIn(word, str(reply))
        self.assertIn('No matches', str(replies[3]))  # A literal, not a pattern.

    def test_wrong_summary_prompts_recall(self):
        text = self.compacted('We use SQLite, not Postgres. Decided.')
        self.assertIn('We use SQLite, not Postgres. Decided.', text)
        self.assertIn('search recall first', text)


if __name__ == '__main__':
    unittest.main()
