import json
import os
import tempfile
import unittest
from unittest.mock import patch

import bench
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
        with patch.dict(os.environ, XDG_STATE_HOME=home.name):
            self.db = bench.ledger()
        self.addCleanup(self.db.close)
        self.profiles = [resolve('code'), resolve('code', packages=['ponytail'])]
        self.queue = list(bench.plan(self.profiles, 2))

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
