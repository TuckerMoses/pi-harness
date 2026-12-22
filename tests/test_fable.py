import json
import os
import sys
import sqlite3
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import access
import bench
import cc_guard
import fable
import task
from profiles import resolve


class Fable(unittest.TestCase):
    def test_account(self):
        status = dict(loggedIn=True, authMethod='claude.ai', apiProvider='firstParty', subscriptionType='max')
        access.account(status)
        for override in (dict(loggedIn=False), dict(apiKeySource='env'), dict(subscriptionType='pro'),
                         dict(authMethod='console'), dict(apiProvider='other')):
            with self.assertRaises(ValueError):
                access.account({**status, **override})
        with patch.dict(os.environ, ANTHROPIC_API_KEY='not-a-key', CLAUDE_CODE_OAUTH_TOKEN='placeholder',
                        ANTHROPIC_BASE_URL='http://example.invalid', CLAUDE_CONFIG_DIR='/untrusted'):
            self.assertFalse(set(fable.environment()) & {'ANTHROPIC_API_KEY', 'CLAUDE_CODE_OAUTH_TOKEN',
                                                         'ANTHROPIC_BASE_URL', 'CLAUDE_CONFIG_DIR'})

    def test_receipt(self):
        for event in [dict(type='rate_limit_event', rate_limit_info={'isUsingOverage': True}),
                      dict(type='rate_limit_event', rate_limit_info={'status': 'rejected'}),
                      dict(type='system', subtype='init', tools=['Read'], model=cc_guard.MODEL),
                      dict(type='assistant', message={'model': 'other'}),
                      dict(type='result', subtype='success', is_error=False, num_turns=2)]:
            with self.assertRaises(RuntimeError):
                cc_guard.inspect(event, {'windows': {}})
        self.assertEqual(cc_guard.rates({'rateLimitType': 'seven_day', 'utilization': 0.42, 'resetsAt': 1000,
                                         'unrelated': 'ignored'}), {'seven_day': {'percent': 42, 'reset': 1000}})

    def test_resume_grade_no_second_fable_request(self):
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.execute('CREATE TABLE trials(id TEXT PRIMARY KEY,spec TEXT,status TEXT,started INTEGER,metrics TEXT,program BLOB)')
        args = (db, resolve('engineer', 'fable', effort='high'), task.CHANGELOG, 'stock')
        with (patch('task.controls', return_value='fixture'), patch('fable.preflight', return_value=('fake', '2.1.353')),
              patch('fable.stock', return_value=(b'echo test', {})) as stock, patch('task.grade', return_value=True),
              patch('task.compute', side_effect=[RuntimeError('judge down'), b'fixture'])):
            with self.assertRaisesRegex(RuntimeError, 'judge down'):
                fable.calibration(*args)
            fable.calibration(*args)
            with self.assertRaisesRegex(ValueError, 'already attempted'):
                fable.calibration(*args)
            stock.assert_called_once()
        self.assertEqual(db.execute('SELECT status FROM trials').fetchall(), [('pass',)])
        self.assertEqual(bench.submission('```bash\necho test\n```', True), b'echo test')

    def test_one_process_deadlines(self):
        # Deterministic clock boundaries, no sleeps or real process signals.
        partial = {'type': 'stream_event', 'event': {'type': 'content_block_delta',
                                                     'delta': {'text': 'private content'}}}
        line = json.dumps(partial).encode() + b'\n'
        for bridge in (True, False):
            for counts, reason in [([1, 2], None), ([1, 1], 'no_progress'), ([0, 0], 'no_progress'),
                                   ([1, 2], 'finalization'), (list(range(1, 8)), 'hard_limit')]:
                with (TemporaryDirectory() as tmp, patch('fable.subprocess.Popen') as popen,
                      patch('fable.os.killpg') as kill):
                    path = Path(tmp) / 'receipt.json' if bridge else None
                    proc = popen.return_value.__enter__.return_value
                    proc.returncode = 0
                    stream = iter(enumerate(counts))

                    def wait(data, timeout):
                        i, n = next(stream, (None, None))
                        if n is None:
                            return b'complete', b''
                        events = line * n + b'{"type":"keepalive"}\n' * i
                        if i and reason == 'finalization':
                            events += b'{"type":"stream_event","event":{"type":"message_stop"}}\n'
                        if path:
                            cc_guard.checkpoint(Path(tmp), fable.progress(None, events))
                        raise subprocess.TimeoutExpired('private prompt', timeout,
                                                        output=b'' if path else events + b'{"incomplete')

                    proc.communicate.side_effect = wait
                    if reason:
                        with self.assertRaises(subprocess.TimeoutExpired) as caught:
                            fable.invoke(['fixture'], tmp, {}, b'prompt', path)
                        error = caught.exception
                        self.assertEqual(error.timeout, 300 if reason == 'hard_limit' else 150)
                        self.assertEqual(error.receipt['timeout_reason'], reason)
                        self.assertNotIn('private', str(error) + json.dumps(error.receipt))
                        kill.assert_called_once()
                    else:
                        self.assertEqual(fable.invoke(['fixture'], tmp, {}, b'prompt', path), b'complete')
                        kill.assert_not_called()
                    popen.assert_called_once()
                    self.assertEqual([c.args[0] for c in proc.communicate.call_args_list if c.args[0]], [b'prompt'])

    def test_tester_timeout_blocks_both_routes(self):
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.execute('CREATE TABLE trials(id TEXT PRIMARY KEY,spec TEXT,status TEXT,started INTEGER,metrics TEXT,program BLOB)')
        args = (db, resolve('tester', 'fable', effort='high'), task.TESTER)
        error = subprocess.TimeoutExpired('fixture', 150)
        error.receipt = {'initialized': True, 'deltas': 2, 'timeout_reason': 'no_progress'}
        with (patch('task.controls', return_value='fixture'), patch('fable.preflight', return_value=('fake', '2.1.353')),
              patch('fable.bridge', side_effect=error) as bridge, patch('fable.stock') as stock):
            with self.assertRaises(subprocess.TimeoutExpired):
                fable.calibration(*args, 'bridge')
            with self.assertRaisesRegex(ValueError, 'already attempted'):
                fable.calibration(*args, 'bridge')
            with self.assertRaisesRegex(RuntimeError, 'blocked by'):
                fable.calibration(*args, 'stock')
            bridge.assert_called_once()
            stock.assert_not_called()
        status, raw = db.execute('SELECT status,metrics FROM trials').fetchone()
        self.assertEqual(status, 'interrupted')
        self.assertEqual(json.loads(raw)['deltas'], 2)
        self.assertNotIn('usage', json.loads(raw))

    def test_explicit_legacy_timeout_requalification_once(self):
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.execute('CREATE TABLE trials(id TEXT PRIMARY KEY,spec TEXT,status TEXT,started INTEGER,metrics TEXT,program BLOB)')
        profile = resolve('tester', 'fable', effort='high')
        args = (db, profile, task.TESTER, 'bridge')
        _, legacy = next(bench.plan([profile], 1, task.TESTER))
        legacy.update(protocol='pi-bridge-changelog', profile=dict(profile, tools=[], children=[]))
        db.execute("INSERT INTO trials VALUES ('old',?,'interrupted',0,?,NULL)",
                   (json.dumps(legacy), json.dumps({'failure': 'TimeoutExpired'})))
        with (patch('task.controls', return_value='fixture'), patch('fable.preflight', return_value=('fake', '2.1.353')),
              patch('fable.bridge', return_value=(b'fixture', {})) as bridge, patch('task.grade', return_value=True)):
            with self.assertRaisesRegex(ValueError, 'reviewed'):
                fable.calibration(*args, requalify='old')
            bench.acknowledge(db, 'old')
            with self.assertRaisesRegex(ValueError, 'already attempted'):
                fable.calibration(*args)
            fable.calibration(*args, requalify='old')
            with self.assertRaisesRegex(ValueError, 'already attempted'):
                fable.calibration(*args, requalify='old')
            bridge.assert_called_once()
        self.assertEqual(db.execute('SELECT status FROM trials ORDER BY started').fetchall(), [('reviewed',), ('pass',)])

    def test_role_suite_bridge(self):
        for alias, effort in [('opus', 'high'), ('sonnet', 'medium')]:
            with self.subTest(alias=alias), TemporaryDirectory() as tmp, patch.dict(os.environ, HOME=tmp):
                binary = Path(tmp, 'fixture')
                fixture_cli(binary)
                profile = resolve('tester', alias, effort=effort)
                answer, receipt = fable.bridge(binary, profile, task.TESTER)
                self.assertEqual((answer, receipt['usage']['totalTokens']), (b'fixture', 11))
                Path(tmp, 'substitute').touch()
                with self.assertRaises(RuntimeError):
                    fable.bridge(binary, profile, task.TESTER)

    def test_stopped_request_says_why(self):
        import re
        import test_native
        from profiles import RUNTIME
        fixture = test_native.Native('test_native_fable')
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        fixture_cli(fixture.home / '.local/bin/claude', native=True)
        reset = 1798000000  # 2026-12-23 04:26:40 UTC
        private = {'model': '<synthetic>', 'content': [{'type': 'text', 'text': 'PRIVATE owner@example.com'}]}

        def limit(**info):
            return dict(type='rate_limit_event', rate_limit_info=dict(info, accountEmail='PRIVATE'))
        retryable = re.compile('overloaded|rate.?limit|server.?error|internal.?error|timed? out|timeout|terminated', re.I)
        for event, expected in [
            (limit(status='rejected', rateLimitType='five_hour', resetsAt=reset),
             r'usage limit reached \(five hour, resets Dec 23, 2026, 4:26.AM\)'),
            (limit(status='rejected'), r'usage limit reached \(no reason given\)'),
            (limit(status='allowed', isUsingOverage=True, rateLimitType='seven_day'), r'using paid overage \(seven day\)'),
            (limit(status='allowed', overageInUse=True), r'using paid overage \(no reason given\)'),
            (dict(type='assistant', message=private, error='authentication_failed'), r'reported an error .* \(authentication failed\)'),
            (dict(type='assistant', message=private, error='overloaded'), r'reported an error .* \(service busy\)'),
            (dict(type='assistant', message=private), r'reported an error .* \(no reason given\)'),
            (dict(type='assistant', message=dict(private, model='claude-opus-5-5')),
             'wrong model. Requested claude-fable-5-2, got claude-opus-5-5'),
        ]:
            with self.subTest(expected=expected):
                (fixture.home / 'stop').write_text(json.dumps(event))
                proc = subprocess.run([RUNTIME['pi'], '--mode', 'json', '--role', 'reviewer', '--model', 'fable', '--', 'continue'],
                                      env=dict(HOME=str(fixture.home), TMPDIR=str(fixture.home), PATH=os.environ['PATH'],
                                               PI_OFFLINE='1', TZ='UTC'),
                                      cwd=fixture.work, capture_output=True, stdin=subprocess.DEVNULL, timeout=30)
                errors = {m['errorMessage'] for m in (json.loads(line).get('message') for line in proc.stdout.splitlines())
                          if m and m.get('errorMessage')}
                self.assertEqual(len(errors), 1, (proc.stderr[-600:], proc.stdout[-600:]))
                self.assertRegex(*errors, 'Claude stopped: .*' + expected)
                self.assertNotRegex(*errors, retryable)
                self.assertNotIn(b'PRIVATE', proc.stdout + proc.stderr)
        self.assertFalse(fixture.s.requests)

    def test_stopped_request_during_tool(self):
        import asyncio
        import test_native
        from test_recovery import Rpc
        fixture = test_native.Native('test_native_fable')
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        home = fixture.home
        fixture_cli(home / '.local/bin/claude', native=True)
        # Holds each tool until Claude has sent its stop and the bridge has closed that process.
        (fixture.agent / 'extensions/hold.ts').write_text('''
import { existsSync, readFileSync, writeFileSync } from 'node:fs';
const home = process.env.HOME + '/';
const gone = (pid) => { try { process.kill(pid, 0); return false; } catch { return true; } };
async function hold(id) {
  writeFileSync(home + 'running-' + id, '');
  while (!existsSync(home + 'sent-' + id) || !gone(Number(readFileSync(home + 'sent-' + id, 'utf8'))))
    await new Promise(done => setTimeout(done, 20));
  while (existsSync(home + 'keep')) await new Promise(done => setTimeout(done, 20));
}
export default function (pi) {
  pi.on('tool_call', async event => {
    if (!existsSync(home + 'terminate')) return;
    await hold(event.toolCallId);
    return { block: true, reason: 'held', terminate: true };
  });
  pi.on('tool_result', async event => { if (!existsSync(home + 'terminate')) await hold(event.toolCallId); });
}
''')
        log = home / 'fixture-steps'
        private = {'model': '<synthetic>', 'content': [{'type': 'text', 'text': 'PRIVATE owner@example.com'}]}
        rejected = dict(type='rate_limit_event', rate_limit_info=dict(status='rejected', rateLimitType='five_hour'))
        stops = [
            (rejected, 'Claude stopped: subscription usage limit reached (five hour)'),
            (dict(type='rate_limit_event', rate_limit_info=dict(status='allowed', overageInUse=True)),
             'Claude stopped: Claude is using paid overage (no reason given)'),
            (dict(type='assistant', message=private, error='authentication_failed'),
             'Claude stopped: Claude Code reported an error instead of a reply (authentication failed)'),
            (dict(type='assistant', message=dict(private, model='claude-opus-5-5')),
             'Claude stopped: wrong model. Requested claude-fable-5-2, got claude-opus-5-5'),
        ]

        async def turn(rpc, during=None):
            """One owner prompt: assistant messages, tool results, and what Claude Code was started for."""
            log.write_text('')
            rpc.proc.stdin.write(b'{"type":"prompt","message":"continue"}\n')
            replies, results = [], 0
            while line := await rpc.proc.stdout.readline():
                self.assertNotIn(b'PRIVATE', line)
                event = json.loads(line)
                if event['type'] == 'tool_execution_start' and during:
                    await during(rpc)
                if event['type'] == 'message_end' and event['message']['role'] == 'assistant':
                    replies.append((event['message']['stopReason'], event['message'].get('errorMessage')))
                results += event['type'] == 'message_end' and event['message']['role'] == 'toolResult'
                if event['type'] == 'agent_settled':
                    return replies, results, log.read_text().split()
            self.fail('Pi exited')

        async def abort(rpc):
            # Only once the stop has reached the bridge, while the tool still runs.
            while not (sent := list(home.glob('sent-*'))):
                await asyncio.sleep(0.02)
            while Path('/proc', sent[0].read_text()).exists():
                await asyncio.sleep(0.02)
            rpc.proc.stdin.write(b'{"type":"abort"}\n')
            await rpc.proc.stdin.drain()
            await asyncio.sleep(0.3)
            (home / 'keep').unlink()

        def arm(event, tools=1):
            for old in [*home.glob('sent-*'), *home.glob('running-*')]:
                old.unlink()
            (home / 'hold-tools').write_text(json.dumps(dict(tools=tools, stop=event)))

        async def check():
            once, normal = ['launch', 'request'], ([('stop', None)], 0, ['launch', 'request'])
            async with Rpc(fixture, '--role', 'reviewer', '--model', 'fable') as rpc:
                for tools, (event, message) in [*((1, stop) for stop in stops), (2, stops[0])]:
                    with self.subTest(message=message, tools=tools):
                        arm(event, tools)
                        self.assertEqual(await turn(rpc), ([('toolUse', None), ('error', message)], tools, once))
                        self.assertEqual(await turn(rpc), normal)
                with self.subTest('the next prompt is checked again'):
                    (home / 'stop').write_text(json.dumps(rejected))
                    self.assertEqual(await turn(rpc), ([('error', stops[0][1])], 0, once))
                    (home / 'stop').unlink()
                with self.subTest('no result comes back'):
                    (home / 'terminate').touch()
                    arm(rejected)
                    self.assertEqual(await turn(rpc), ([('toolUse', None)], 1, once))
                    (home / 'terminate').unlink()
                    self.assertEqual(await turn(rpc), normal)
                with self.subTest('owner aborts'):
                    (home / 'keep').touch()
                    arm(rejected)
                    self.assertEqual(await turn(rpc, abort),
                                     ([('toolUse', None), ('aborted', 'This operation was aborted')], 1, once))
                    self.assertEqual(await turn(rpc), normal)
        asyncio.run(asyncio.wait_for(check(), 90))
        self.assertFalse(fixture.s.requests)

    def test_real_bridge_fake_cli(self):
        # No credentials or real Claude process: SDK initialization and one scripted streaming turn.
        with TemporaryDirectory() as tmp:
            binary = Path(tmp, 'fixture')
            fixture_cli(binary)
            with patch.dict(os.environ, HOME=tmp):
                answer, receipt = fable.bridge(binary, resolve('tester', 'fable', effort='high'), task.TESTER)
            self.assertTrue(receipt['initialized'] and receipt['started_response'] and receipt['ended_response'])
            self.assertEqual(receipt['deltas'], 1)
            self.assertEqual(answer, b'fixture')
            self.assertEqual(receipt['usage'], receipt['pi_usage'])
            self.assertEqual(receipt['usage']['totalTokens'], 11)
            self.assertNotIn('fixture', json.dumps(receipt))


def fixture_cli(binary, native=False):
    binary.parent.mkdir(parents=True, exist_ok=True)
    binary.write_text('#!' + sys.executable + ' -I\nnative=' + str(native) + '''
import json,os,re,sys,time,uuid
from pathlib import Path
args=sys.argv
def log(what):
    with Path.home().joinpath('fixture-steps').open('a') as out: out.write(what+'\\n')
if native:
    if args[1:] == ['--version']:
        print('2.1.354')
        sys.exit()
    if args[1:] == ['auth','status','--json']:
        print(json.dumps(dict(loggedIn=not Path.home().joinpath('signed-out').exists(),
                              authMethod='claude.ai',apiProvider='firstParty',subscriptionType='max')))
        sys.exit()
    args=[part for arg in args for part in (arg.split('=',1) if arg.startswith('--') else [arg])]
    assert os.environ['CLAUDE_CODE_MAX_RETRIES']=='0' and not os.getenv('ANTHROPIC_API_KEY')
    assert 'CLAUDE_CODE_SKIP_PROMPT_HISTORY' not in os.environ  # the bridge needs the transcript
    assert '--no-chrome' in args and '--disable-slash-commands' in args and '--strict-mcp-config' in args
    assert args[args.index('--model')+1] in ('claude-fable-5-2','claude-opus-5-6','claude-sonnet-5-6')
    Path.home().joinpath('fixture-model').write_text(args[args.index('--model')+1])
    Path.home().joinpath('fixture-launch').write_text(args[args.index('--effort')+1])
    log('launch')
else:
    assert '--permission-mode' not in args and '--safe-mode' in args and '--no-session-persistence' in args
assert args[args.index('--tools')+1] == args[args.index('--setting-sources')+1] == ''
sid=args[args.index('--session-id' if '--session-id' in args else '--resume')+1]
model=args[args.index('--model')+1]
if Path.home().joinpath('substitute').exists(): model='claude-opus-5-5'
# Like the real CLI, keep the transcript that the bridge continues from in a later prompt.
rows,kept=[],None
if native:
    kept=Path.home()/'.claude/projects'/re.sub('[^a-zA-Z0-9]','-',os.getcwd())/(sid+'.jsonl')
    kept.parent.mkdir(parents=True,exist_ok=True)
    old=kept.with_name(args[args.index('--resume')+1]+'.jsonl') if '--resume' in args else kept
    rows=[json.loads(line) for line in old.read_text().splitlines()] if old.exists() else []
    if '--fork-session' in args:
        cut=[row.get('uuid') for row in rows].index(args[args.index('--resume-session-at')+1])
        rows=[dict(row,sessionId=sid) for row in rows[:cut+1]]
        kept.write_text(''.join(json.dumps(row)+'\\n' for row in rows))
def keep(kind,ident,message):
    if not native: return
    parent=next((row['uuid'] for row in reversed(rows) if row.get('uuid')),None)
    rows.append(dict(type=kind,uuid=ident,parentUuid=parent,sessionId=sid,cwd=os.getcwd(),message=message))
    with kept.open('a') as out: out.write(json.dumps(rows[-1])+'\\n')
def send(kind,**kwargs):
    ident=str(uuid.uuid4())
    if kind=='assistant' and kwargs['message']['model']==model: keep(kind,ident,kwargs['message'])
    print(json.dumps(dict(type=kind,session_id=sid,uuid=ident,**kwargs)),flush=True)
for line in sys.stdin:
    req=json.loads(line)
    if req['type']=='control_request':
        send('control_response',response=dict(subtype='success',request_id=req['request_id'],response={}))
    if req['type']!='user':
        continue
    if native:
        log('request')
        keep('user',req['uuid'],req['message'])
        with Path.home().joinpath('fixture-log').open('a') as out:
            out.write(json.dumps(dict(args=args[1:],sid=sid,prompt=str(req['message']['content'])))+'\\n')
        if Path.home().joinpath('overage').exists():
            send('rate_limit_event',rate_limit_info=dict(status='allowed',isUsingOverage=True))
    send('system',subtype='init',tools=[],mcp_servers=[],model=model)
    if native and Path.home().joinpath('hold-tools').exists():
        # Call harmless tools, wait until Pi runs them all, then send the stop. Once only.
        hold=json.loads(Path.home().joinpath('hold-tools').read_text())
        Path.home().joinpath('hold-tools').unlink()
        calls=[dict(type='tool_use',id='toolu_'+uuid.uuid4().hex,name='mcp__custom-tools__ls',input={}) for _ in range(hold['tools'])]
        usage=dict(input_tokens=1,output_tokens=10,cache_creation_input_tokens=0,cache_read_input_tokens=0)
        msg=dict(id='msg_'+uuid.uuid4().hex,type='message',role='assistant',model=model,content=[],stop_reason=None,usage=usage)
        def step(**event): send('stream_event',event=event,parent_tool_use_id=None)
        step(type='message_start',message=msg)
        for i,call in enumerate(calls):
            step(type='content_block_start',index=i,content_block=call)
            send('assistant',message=dict(msg,content=[call]),parent_tool_use_id=None)
            step(type='content_block_stop',index=i)
        step(type='message_delta',delta=dict(stop_reason='tool_use'),usage=usage)
        step(type='message_stop')
        while not all(Path.home().joinpath('running-'+call['id']).exists() for call in calls): time.sleep(0.02)
        send(hold['stop'].pop('type'),**hold['stop'])
        for call in calls:
            part=Path.home().joinpath('part-'+call['id'])
            part.write_text(str(os.getpid()))
            part.rename(Path.home().joinpath('sent-'+call['id']))
        continue
    if native and Path.home().joinpath('stop').exists():
        event=json.loads(Path.home().joinpath('stop').read_text())
        send(event.pop('type'),**event)
        continue
    usage=dict(input_tokens=1,output_tokens=10,cache_creation_input_tokens=0,cache_read_input_tokens=0)
    msg=dict(id='msg_probe',type='message',role='assistant',model=model,content=[],stop_reason=None,usage=usage)
    for step in [dict(type='message_start',message=msg),
                 dict(type='content_block_start',index=0,content_block=dict(type='text',text='')),
                 dict(type='content_block_delta',index=0,delta=dict(type='text_delta',text='fixture')),
                 dict(type='content_block_stop',index=0),
                 dict(type='message_delta',delta=dict(stop_reason='end_turn'),usage=usage),dict(type='message_stop')]:
        while step['type']=='content_block_stop' and 'MAIN_HOLD' in line and Path.home().joinpath('hold').exists():
            time.sleep(.02)
        send('stream_event',event=step,parent_tool_use_id=None)
    msg.update(content=[dict(type='text',text='fixture')],stop_reason='end_turn')
    send('assistant',message=msg,parent_tool_use_id=None)
    send('result',subtype='success',result='fixture',is_error=False,num_turns=1,usage=usage,modelUsage={model:{}},
         duration_ms=100,duration_api_ms=100,total_cost_usd=0,permission_denials=[])
    break
''')
    binary.chmod(0o700)
