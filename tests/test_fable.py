import json
import os
import sys
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import bench
import cc_guard
import fable
import task
from profiles import resolve


class Fable(unittest.TestCase):
    def test_account(self):
        status = dict(loggedIn=True, authMethod='claude.ai', apiProvider='firstParty', subscriptionType='max')
        fable.account(status)
        for override in (dict(loggedIn=False), dict(apiKeySource='env'), dict(subscriptionType='pro'),
                         dict(authMethod='console'), dict(apiProvider='other')):
            with self.assertRaises(ValueError):
                fable.account({**status, **override})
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

    def test_real_bridge_fake_cli(self):
        # No credentials or real Claude process: SDK initialization and one scripted streaming turn.
        with TemporaryDirectory() as tmp:
            binary = Path(tmp, 'fixture')
            binary.write_text('#!' + sys.executable + ''' -I
import json,sys,uuid
args=sys.argv
assert '--permission-mode' not in args and '--safe-mode' in args and '--no-session-persistence' in args
assert args[args.index('--tools')+1] == args[args.index('--setting-sources')+1] == ''
sid=args[args.index('--session-id')+1]
model='claude-fable-5-2'
def send(kind,**kwargs):
    print(json.dumps(dict(type=kind,session_id=sid,uuid=str(uuid.uuid4()),**kwargs)),flush=True)
for line in sys.stdin:
    req=json.loads(line)
    if req['type']=='control_request':
        send('control_response',response=dict(subtype='success',request_id=req['request_id'],response={}))
    if req['type']!='user':
        continue
    send('system',subtype='init',tools=[],mcp_servers=[],model=model)
    usage=dict(input_tokens=1,output_tokens=10,cache_creation_input_tokens=0,cache_read_input_tokens=0)
    msg=dict(id='msg_probe',type='message',role='assistant',model=model,content=[],stop_reason=None,usage=usage)
    for step in [dict(type='message_start',message=msg),
                 dict(type='content_block_start',index=0,content_block=dict(type='text',text='')),
                 dict(type='content_block_delta',index=0,delta=dict(type='text_delta',text='fixture')),
                 dict(type='content_block_stop',index=0),
                 dict(type='message_delta',delta=dict(stop_reason='end_turn'),usage=usage),dict(type='message_stop')]:
        send('stream_event',event=step,parent_tool_use_id=None)
    msg.update(content=[dict(type='text',text='fixture')],stop_reason='end_turn')
    send('assistant',message=msg,parent_tool_use_id=None)
    send('result',subtype='success',result='fixture',is_error=False,num_turns=1,usage=usage,modelUsage={model:{}},
         duration_ms=100,duration_api_ms=100,total_cost_usd=0,permission_denials=[])
    break
''')
            binary.chmod(0o700)
            with patch('task.prompt', return_value='offline fixture'), patch.dict(os.environ, HOME=tmp):
                answer, receipt = fable.bridge(binary, resolve('lead', 'fable'), '24366-manager-0')
            self.assertEqual(answer, b'fixture')
            self.assertEqual(receipt['usage'], receipt['pi_usage'])
            self.assertEqual(receipt['usage']['totalTokens'], 11)
            self.assertNotIn('fixture', json.dumps(receipt))
