"""The evaluation package has no generic prompt, trusted launch or resume path."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


class EvaluationCLI(unittest.TestCase):
    def test_package(self):
        command = Path(os.environ['TEST_BENCH'])
        self.assertEqual([p.name for p in command.parent.iterdir()], ['pi-bench'])
        with tempfile.TemporaryDirectory() as home:
            def run(*args):
                return subprocess.run([command, *args], cwd=home, env={'HOME': home, 'PATH': os.environ['PATH']},
                                      stdin=subprocess.DEVNULL, capture_output=True, timeout=15)

            for args in [(), ('engineer',), ('Fix the parser',), ('project',), ('--trusted', 'lead'),
                         ('compare', 'lead', '--continue'), ('check', '--team'), ('--project', 'review')]:
                self.assertEqual(run(*args).returncode, 2, args)
            plan = json.loads(run('compare', 'engineer', '--add-package', 'ponytail').stdout)
            self.assertEqual(plan['planned_trials'], 4)
            suite = json.loads(run('role-suite').stdout)
            self.assertEqual(suite['requests'], 12)
            self.assertEqual(suite, json.loads(run('role-suite').stdout))
            self.assertNotEqual(run('role-suite', '--execute', suite['digest']).returncode, 0)
            self.assertEqual(json.loads(run('report').stdout), [])
            state = Path(home, '.local/state/pi-harness')
            self.assertTrue((state / 'trials.sqlite').is_file())
            os.mkfifo(state / 'claude-windows.json')
            cached = run('limits', 'claude')
            self.assertEqual(cached.returncode, 0, cached.stderr)
            self.assertEqual(json.loads(cached.stdout)['alert'], 'unknown_or_reset')
            self.assertFalse(Path(home, '.pi').exists())
            self.assertFalse(Path(home, '.local/share/pi-harness').exists())
