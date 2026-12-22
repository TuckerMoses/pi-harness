import json
import os
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import bench
import cli
import delegation
import task
from profiles import command, resolve, route, subscription, variants


class TestProfiles(unittest.TestCase):
    def test_entry_points(self):
        examples = {
            'Redesign the dashboard': 'frontend',
            'Fix cramped navigation on mobile': 'frontend',
            'Build a button': 'frontend',
            'Build a recipe application with accounts and shared lists': 'orchestrator',
            'Add a frontend and backend with migrations': 'orchestrator',
            'How does authentication work?': 'scout',
            'Fix the failing Nix build': 'engineer',
            'Review this layout': 'reviewer',
            'Write tests for the queue': 'tester',
            'What are the trade-offs of PostgreSQL?': 'architect',
            'Research two libraries': 'researcher',
            'What is a closure?': 'general',
        }
        for text, role in examples.items():
            with self.subTest(text=text):
                self.assertEqual(route(text), role)

    def test_roles(self):
        self.assertEqual(resolve('front')['children'], ['user'])
        self.assertNotIn('user', resolve('lead')['children'])
        for model in ('luna', 'sol', 'astra'):
            self.assertIn('--no-tools', command(resolve('user', model)))
        for role in ('reviewer', 'scout', 'architect', 'user'):
            self.assertFalse({'write', 'bash', 'edit'}.intersection(resolve(role)['tools']))
        with self.assertRaises(ValueError):
            resolve('front', packages=['nicobailon'])
        with self.assertRaises(ValueError):
            resolve('lead', packages=['nicobailon', 'tintinweb'])
        with self.assertRaises(ValueError):
            resolve('lead', packages=['herdr'])
        with self.assertRaises(ValueError):
            resolve('user', packages=['ponytail'])
        self.assertEqual(resolve('code', 'example/model-x')['model'], 'example/model-x')

    def test_comparison_axes(self):
        base = resolve('lead', packages=['nicobailon'])
        alt = variants(base, replace='nicobailon=tintinweb')[1]
        self.assertEqual(alt['packages'], ['tintinweb'])
        self.assertNotIn('subagent', alt['tools'])
        self.assertIn('Agent', alt['tools'])
        self.assertEqual(variants(base, remove='nicobailon')[1], resolve('lead'))
        self.assertEqual(variants(base, effort='medium')[1], dict(base, effort='medium'))
        self.assertEqual(variants(base, model='fable')[1]['effort'], base['effort'])
        self.assertEqual(base['packages'], ['nicobailon'])
        for invalid in [dict(model='astra'), dict(model='sol', effort='low'), dict(add='tintinweb'),
                        dict(remove='nosuch'), dict(replace='nicobailon=lsp')]:
            with self.assertRaises(ValueError):
                variants(base, **invalid)

    def test_no_paid_fallback(self):
        with self.assertRaises(ValueError):
            subscription(resolve('lead', 'fable'), '.', {})
        with tempfile.TemporaryDirectory() as tmp, patch('profiles.subprocess.run') as query:
            query.return_value.stdout = '{"status":"ready","authType":"api_key"}'
            with self.assertRaises(ValueError):
                subscription(resolve('code'), tmp, {'HOME':tmp})


class TestBench(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.enterContext(patch.dict(os.environ, XDG_STATE_HOME=home.name))
        self.db = bench.ledger()
        self.addCleanup(self.db.close)
        self.profiles = [resolve('code'), resolve('code', packages=['ponytail'])]
        self.queue = list(bench.plan(self.profiles, 2))

    def test_role_suite(self):
        import role_suite
        from native import RUNTIME
        args = cli.parser().parse_args(['role-suite'])
        calls = []

        def infer(profile, name):
            calls.append((name, profile['model'], profile['effort']))
            self.assertFalse(profile['tools'] or profile['children'])
            return b'PRIVATE_SUBMISSION', {'usage': {'totalTokens': 5}}

        with (patch.dict(RUNTIME, modelPreset='claude', panes=True, claudeEnabled=True),
              patch('role_suite.subscription'), patch('access.preflight', return_value=('fake', '2.1.354')),
              patch('bench.infer', side_effect=infer), patch('fable.bridge', side_effect=lambda _, p, n: infer(p, n)),
              patch('task.controls'), patch('task.compute'), patch('task.grade', return_value=True)):
            preview = role_suite.run(args)
            self.assertEqual(preview['requests'], 12)
            args.execute, args.confirm_no_overage = preview['digest'], True
            with patch.dict(RUNTIME, modelPreset='openai'), self.assertRaisesRegex(ValueError, 'exact current'):
                role_suite.run(args)
            self.assertFalse(calls)
            self.assertEqual(role_suite.run(args)['requests'], 0)
            self.assertEqual([name for name, _, _ in calls], list(role_suite.CASES))
            self.assertEqual(calls[2][1:], ('claude-bridge/claude-sonnet-5-6', 'high'))
            self.assertEqual(calls[6][1:], ('claude-bridge/claude-sonnet-5-6', 'medium'))
            self.assertEqual(calls[-1][1:], ('claude-bridge/claude-opus-5-6', 'high'))
            with self.assertRaisesRegex(ValueError, 'exact current'):
                role_suite.run(args)
            args.execute, args.confirm_no_overage = None, False
            self.assertEqual(role_suite.run(args)['requests'], 0)
            args.again = True
            second = role_suite.run(args)
            self.assertEqual(second['requests'], 12)
            self.assertNotEqual(second['digest'], preview['digest'])
            args.execute, args.confirm_no_overage = second['digest'], True
            with patch('bench.infer', side_effect=RuntimeError('failed')):
                with self.assertRaisesRegex(RuntimeError, 'failed'):
                    role_suite.run(args)
            self.assertEqual(len(calls), 12)
            self.assertEqual(len(bench.report(self.db)), 13)
            root = bench.state() / 'benchmarks'
            self.assertEqual(len(list(root.glob('*.md'))), 3)
            report = (root / 'latest.md').read_text()
            self.assertIn('interrupted', report)
            self.assertNotIn('PRIVATE_SUBMISSION', report)
            self.assertEqual((root / 'latest.md').stat().st_mode & 0o777, 0o600)

    def test_role_suite_regrades_claude_offline(self):
        import role_suite
        import native
        with (patch.dict(native.RUNTIME, modelPreset='claude', panes=True, claudeEnabled=True),
              patch('role_suite.subscription') as subscription, patch('access.preflight') as preflight,
              patch('bench.infer') as infer, patch('fable.bridge') as bridge,
              patch('task.controls'), patch('task.compute'), patch('task.grade', return_value=True)):
            rows = role_suite.plan(self.db, native.defaults(True, True), False)
            with self.db:
                for i, (key, spec, _, _) in enumerate(rows):
                    status = 'submitted' if i == 2 else 'pass'
                    self.db.execute('INSERT INTO trials VALUES (?,?,?,?,?,?)',
                                    (key, json.dumps(spec), status, 0, '{}', b'saved'))
            args = cli.parser().parse_args(['role-suite'])
            preview = role_suite.run(args)
            self.assertEqual((preview['requests'], preview['submitted']), (0, 1))
            args.execute, args.confirm_no_overage = preview['digest'], True
            self.assertIn('12 passed', role_suite.run(args)['summary'])
            for operation in (subscription, preflight, infer, bridge):
                operation.assert_not_called()

    def test_abba_and_resume(self):
        self.assertEqual([p['profile'] for _,p in self.queue], self.profiles + self.profiles[::-1])
        with patch('bench.infer', return_value=(b'x', {})) as infer, patch('task.compute', return_value=b'bad'), patch('task.grade', return_value=False):
            bench.run(self.db, self.queue, 1)
            bench.run(self.db, self.queue, 1)
            self.assertEqual(infer.call_count, 2)
            rows = bench.report(self.db)
            self.assertEqual(len(rows), 2)
            self.assertNotIn('program', rows[0])
            self.assertNotIn('prompt', rows[0])
            self.assertEqual(self.db.execute('select count(*) from trials where status="fail"').fetchone()[0], 2)

    def test_verifier_retry_does_not_repeat_inference(self):
        with patch('bench.infer', return_value=(b'x', {})) as infer, patch('task.compute', side_effect=[RuntimeError(), b'output']), patch('task.grade', return_value=True):
            with self.assertRaises(RuntimeError):
                bench.run(self.db, self.queue[:1], 1)
            bench.run(self.db, self.queue[:1], 1)
            self.assertEqual(infer.call_count, 1)

    def test_blocked_comparator_never_spends_on_baseline(self):
        trials = bench.plan([resolve('code'), resolve('code', 'fable')], 1)
        with patch('bench.infer') as infer, patch('task.controls') as controls:
            with self.assertRaisesRegex(ValueError, 'entire batch paused'):
                bench.run_trials(trials, 1)
            infer.assert_not_called()
            controls.assert_not_called()

    def test_compare_checks_pending_comparator_breaker_before_spending(self):
        profiles = [resolve('code', 'sol'), resolve('code', 'luna')]
        # Different trial ID, same comparator model; baseline is not itself blocked.
        prior, spec = list(bench.plan(profiles, 2))[2]
        self.assertEqual(spec['profile'], profiles[1])
        with self.db:
            self.db.execute('INSERT INTO trials VALUES (?,?,?,?,?,NULL)',
                            (prior, json.dumps(spec), 'interrupted', 0,
                             json.dumps({'failure': 'unsupported_model'})))
        args = cli.parser().parse_args(['compare', 'code', '--model', 'sol', '--against', 'luna',
                                       '--task', task.DEFAULT, '--execute', '1'])
        with (patch('bench.infer', return_value=(b'fixture', {})) as infer, patch('task.controls'),
              patch('task.compute', return_value=b'output'), patch('task.grade', return_value=True)):
            with self.assertRaisesRegex(RuntimeError, prior):
                cli.compare(args)
            infer.assert_not_called()
        self.assertEqual(self.db.execute('SELECT id,status FROM trials').fetchall(), [(prior, 'interrupted')])

    def test_compare_regrades_submitted_answers_during_provider_pause(self):
        profiles = [resolve('code', 'sol'), resolve('code', 'luna')]
        saved = list(bench.plan(profiles, 1))
        with self.db:
            self.db.execute('INSERT INTO trials VALUES (?,?,?,?,NULL,NULL)',
                            ('prior', json.dumps(saved[0][1]), 'interrupted', 0))
            self.db.executemany('INSERT INTO trials VALUES (?,?,?,?,?,?)',
                                [(key, json.dumps(spec), 'submitted', 0, '{}', b'saved') for key, spec in saved])
        args = cli.parser().parse_args(['compare', 'code', '--model', 'sol', '--against', 'luna',
                                       '--task', task.DEFAULT, '--execute', '1'])
        with (patch('bench.infer') as infer, patch('task.controls'),
              patch('task.compute', return_value=b'output') as compute, patch('task.grade', return_value=True)):
            cli.compare(args)
            infer.assert_not_called()
            self.assertEqual(compute.call_count, 2)
        self.assertEqual(dict(self.db.execute('SELECT id,status FROM trials')),
                         {'prior': 'interrupted', **{key: 'pass' for key, _ in saved}})

    def test_paused_comparison_grades_saved_baseline_before_refusing_new_work(self):
        profiles = [resolve('code', 'sol'), resolve('code', 'luna')]
        batch = list(bench.plan(profiles, 1))
        key, spec = batch[0]
        prior, other = list(bench.plan(profiles, 2))[2]
        with self.db:
            self.db.execute('INSERT INTO trials VALUES (?,?,?,?,?,?)',
                            (key, json.dumps(spec), 'submitted', 0, '{}', b'saved'))
            self.db.execute('INSERT INTO trials VALUES (?,?,?,?,?,NULL)',
                            (prior, json.dumps(other), 'interrupted', 0, '{"failure":"unsupported_model"}'))
        with (patch('bench.infer') as infer, patch('task.controls'), patch('task.compute', return_value=b'code'),
              patch('task.grade', return_value=True), self.assertRaisesRegex(RuntimeError, prior)):
            bench.run_trials(batch, 1)
        infer.assert_not_called()
        self.assertEqual(dict(self.db.execute('SELECT id,status FROM trials')), {key: 'pass', prior: 'interrupted'})

    def test_provider_pause(self):
        trials = list(bench.plan([resolve('code','fable'), resolve('code')], 1))
        with patch('bench.infer', side_effect=RuntimeError()) as infer:
            for _ in range(2):
                with self.assertRaises(RuntimeError):
                    bench.run(self.db, trials, 1)
            infer.assert_called_once_with(resolve('code'), 'jsonl-aggregator')

    def test_manager_separation(self):
        self.assertEqual(len(task.MANAGER), 3)
        for name in task.MANAGER:
            task.controls(name)
            text = task.prompt(name)
            self.assertIn('Proposal: 0:', text)
            for private in ('correct_proposal', 'manager_commit', 'fix_commit_hash'):
                self.assertNotIn(private, text)
            self.assertFalse(task.grade(b'{"selected_proposal_id":false}', name))
            self.assertFalse(task.grade(b'{"selected_proposal_id":-1}', name))
            with self.assertRaises(ValueError):
                list(bench.plan([resolve('scout')], 1, name))

    def test_checklist(self):
        metric = task.review_metrics(b'["direct_patch", "transitive"]', 'review-c1')
        self.assertEqual(metric, dict(valid=True, hits=1, missed=0, extra=1, clean=False))
        self.assertTrue(task.grade(b'[]', 'review-c2'))
        self.assertFalse(task.grade(b'[]', 'review-c3'))
        self.assertFalse(task.review_metrics(b'[[1]]', 'review-c1')['valid'])
        self.assertFalse(task.review_metrics(b'["unknown"]', 'review-c1')['valid'])

    def test_exact_controls(self):
        for name, fixture in task.FIXTURES.items():
            task.controls(name)
            self.assertTrue(task.grade(json.dumps(fixture['expected']).encode(), name))
            self.assertFalse(task.grade(b'[true]', name))
            self.assertFalse(task.grade(b'```json\\n[]\\n```', name))
            with self.assertRaises(ValueError):
                list(bench.plan(self.profiles, 1, name))

    def test_crosscheck_requires_qualified_suite_and_matching_task(self):
        tester = list(bench.plan([resolve('tester')], 1, task.TESTER))
        engineer = list(bench.plan([resolve('engineer')], 1, task.CHANGELOG))
        with patch('bench.infer', return_value=(b'pytest', {})), patch('task.compute', return_value=b'candidate'), patch('task.grade', return_value=True) as grade:
            bench.run(self.db, tester + engineer, 2)
            t, e = tester[0][0], engineer[0][0]
            with self.assertRaises(ValueError):
                bench.crosscheck(self.db, e, [t])
            with patch('task.pytest_result', return_value=1) as check, patch('task.marker_probe', side_effect=[False, True]):
                result = bench.crosscheck(self.db, t, [e])
                self.assertFalse(result[0]['subject_only_patch'])
                self.assertTrue(result[0]['body_major'])
                check.assert_called_once_with(b'candidate', task.CHANGELOG, b'pytest')
                self.assertTrue(result[0]['upstream'])
                self.assertFalse(result[0]['independent'])
            grade.return_value = False
            with self.assertRaises(ValueError):
                bench.crosscheck(self.db, t, [e])

    def test_circuit_breaker(self):
        first, second = self.queue[:2]
        with patch('bench.infer', side_effect=RuntimeError('incomplete response (quota_or_limit); review')) as infer:
            with self.assertRaises(RuntimeError):
                bench.run(self.db, [first], 1)
            with self.assertRaisesRegex(RuntimeError, 'blocked by'):
                bench.run(self.db, [second], 1)
            self.assertEqual(infer.call_count, 1)
            bench.acknowledge(self.db, first[0])
            bench.run(self.db, [first], 1)
            self.assertEqual(infer.call_count, 1)
            self.assertEqual(bench.report(self.db)[0]['metrics']['failure'], 'quota_or_limit')
            self.assertEqual(bench.summary(self.db)['missing_usage'], 1)
            with self.assertRaises(ValueError):
                bench.acknowledge(self.db, first[0])
        self.assertEqual(bench.error_category('model not supported by this account'), 'unsupported_model')
        self.assertEqual(bench.error_category('HTTP 429'), 'quota_or_limit')

    def test_transient_and_authentication_errors_are_not_model_specific(self):
        for message in ('HTTP 503: model temporarily not available', 'HTTP 503: model not found',
                        'model is not available', 'user does not have access to this model',
                        '404 model_not_found: account suspended', 'model_not_found: insufficient_permissions',
                        'model_not_found: not authorized', 'model_not_found', 'unsupported_model: account inactive',
                        'HTTP 403 Forbidden: authentication required for access to this model'):
            with self.subTest(message=message):
                self.assertNotEqual(bench.error_category(message), 'unsupported_model')

    def test_ambiguous_model_access_error_pauses_provider(self):
        for reason in (b'The model "luna" does not exist or you do not have access to it',
                       b'not authorized', b'insufficient_permissions', b'account suspended'):
            with self.subTest(reason=reason):
                with self.db:
                    self.db.execute('DELETE FROM trials')
                self.check_provider_pause(b'404 model_not_found: ' + reason)

    def check_provider_pause(self, message):
        trials = list(bench.plan([resolve('code', 'luna'), resolve('code', 'sol')], 1))
        with patch('bench.subscription'), patch('bench.subprocess.run') as process:
            process.return_value.returncode = 1
            process.return_value.stderr = message
            process.return_value.stdout = b''
            with self.assertRaises(RuntimeError):
                bench.run(self.db, trials[:1], 1)
            with self.assertRaisesRegex(RuntimeError, trials[0][0]):
                bench.run(self.db, trials[1:], 1)
            process.assert_called_once()

    def test_zero_placeholder_is_not_a_receipt_on_error(self):
        trial = self.queue[0]
        provider, model = trial[1]['profile']['model'].split('/')
        msg = dict(provider=provider, model=model, role='assistant', stopReason='error',
                   usage=dict.fromkeys(('input', 'output', 'cacheRead', 'cacheWrite', 'totalTokens'), 0))
        with patch('bench.subscription'), patch('bench.subprocess.run') as process:
            process.return_value.returncode = 0
            process.return_value.stdout = json.dumps(dict(type='message_end', message=msg)).encode()
            with self.assertRaises(RuntimeError):
                bench.run(self.db, [trial], 1)
        self.assertEqual(bench.summary(self.db)['missing_usage'], 1)

    def test_interrupted_usage_without_retaining_response(self):
        for reason, exit_code in [('length', 0), ('aborted', 0), ('error', 0), ('stop', 1), ('stop', None)]:
            with self.subTest(reason=reason):
                self.check_interruption(reason, exit_code)

    def check_interruption(self, reason, exit_code):
        trial = self.queue[0]
        with self.db:
            self.db.execute('DELETE FROM trials')
        provider, model = trial[1]['profile']['model'].split('/')
        msg = dict(provider=provider, model=model, role='assistant', stopReason=reason,
                   usage={'input': 8, 'output': 29, 'totalTokens': 37, 'cacheRead': -1,
                          'cacheWrite': True, 'notes': 'PRIVATE_ERROR_CANARY'}, errorMessage='PRIVATE_ERROR_CANARY',
                   content=[{'type': 'text', 'text': 'PRIVATE_RESPONSE_CANARY'}])
        stream = b'\n'.join(json.dumps(event).encode() for event in [
            dict(type='message_end', message=msg), dict(type='agent_end', messages=[msg]),
            dict(type='agent_settled', aborted=reason == 'aborted')])
        with (patch('bench.subscription'), patch('bench.subprocess.run') as process,
              patch('task.compute') as compute):
            process.return_value.returncode = exit_code
            process.return_value.stderr = b'PRIVATE_ERROR_CANARY'
            process.return_value.stdout = stream
            if exit_code is None:
                process.side_effect = subprocess.TimeoutExpired('fixture', 150, output=stream + b'\n{"type":"agent_end",')
            with self.assertRaises(subprocess.TimeoutExpired if exit_code is None else RuntimeError):
                bench.run(self.db, [trial], 1)
            process.assert_called_once()
            compute.assert_not_called()
        status, metrics, program = self.db.execute('SELECT status,metrics,program FROM trials').fetchone()
        self.assertEqual(status, 'interrupted')
        self.assertEqual(json.loads(metrics)['usage'], {'input': 8, 'output': 29, 'totalTokens': 37})
        self.assertEqual(bench.summary(self.db)['reported_tokens'], 37)
        self.assertIsNone(program)
        self.assertNotIn('PRIVATE_ERROR_CANARY', metrics)
        self.assertNotIn('PRIVATE_RESPONSE_CANARY', metrics)

    def test_timeout_requires_one_unambiguous_receipt(self):
        model = 'openai/gpt-6.2-sol'
        msg = dict(role='assistant', provider='openai', model='gpt-6.2-sol', usage={'totalTokens': 127})
        line = json.dumps(dict(type='message_end', message=msg)).encode()
        for suffix in (b'', b'\n', b'\n{"type":"agent_end","messages":['):
            self.assertEqual(bench._failed_turn(line + suffix, model, timed_out=True), msg)
        for stream in (line[:-1], line + b'\n' + line, line + b'\n{\n{}\n', line + b'\n' + line + b'\n{'):
            self.assertEqual(bench._failed_turn(stream, model, timed_out=True), {})
        self.assertEqual(bench._failed_turn(line, 'openai/other', timed_out=True), {})

    def test_event_stream(self):
        profile = resolve('code')
        provider, model = profile['model'].split('/')
        msg = dict(provider=provider, model=model, role='assistant', stopReason='stop',
                   usage={'input': 12, 'output': 3}, content=[{'type':'text','text':'```bash\necho hi\n```'}])
        stream = b'\n'.join(json.dumps(e).encode() for e in [
            dict(type='message_end', message=msg), dict(type='agent_end', messages=[msg]),
            dict(type='agent_settled', aborted=False)])
        script, tokens = bench.extract(stream, profile['model'])
        self.assertEqual(script, b'echo hi')
        self.assertEqual(tokens['input'], 12)
        self.assertIsNone(tokens['cacheRead'])
        with self.assertRaises(RuntimeError):
            bench.extract(stream, 'other/model')
        with self.assertRaises(RuntimeError):
            bench.extract(stream.split(b'\n')[0], profile['model'])


class TestDelegation(unittest.TestCase):
    def test_real_extensions_scripted_provider(self):
        for package in ('nicobailon', 'tintinweb'):
            for nested in (False, True):
                with self.subTest(package=package, nested=nested):
                    print(delegation.run(package, nested))


if __name__ == '__main__':
    unittest.main()
