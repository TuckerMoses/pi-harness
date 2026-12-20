import json
import unittest

import limits


class TestUsage(unittest.TestCase):
    def test_claude(self):
        thresholds = dict(notify=70, review=75, pause=78, ceiling=80)
        for pct, code in [(69.5, 'below_notification_threshold'), (70, 'notify'),
                          (75, 'review'), (78, 'pause'), (80, 'ceiling')]:
            raw = {'five_hour': {'used_percentage': pct, 'resets_at': 2000, 'other': 'CANARY'},
                   'seven_day': {'used_percentage': 60, 'resets_at': 3000}, 'other': 'CANARY'}
            record = dict(received=1000, windows=limits.claude_windows(raw))
            self.assertNotIn('CANARY', json.dumps(record))
            self.assertEqual(limits.assess(record, thresholds, 1010), code)
            self.assertEqual(limits.assess(record, thresholds, 1301), 'stale')
            self.assertEqual(limits.assess(record, thresholds, 2000), 'unknown_or_reset')
        for pct in (None, '60', True, 101, -1, float('nan')):
            raw['seven_day']['used_percentage'] = pct
            record['windows'] = limits.claude_windows(raw)
            self.assertEqual(limits.assess(record, thresholds, 1010), 'unknown_or_reset')

    def test_codex(self):
        data = {'rateLimits': {'primary': {'usedPercent': 37, 'windowDurationMins': 300,
                                           'resetsAt': 1234, 'extra': 'CANARY'},
                               'secondary': None}, 'account': 'CANARY'}
        result = limits.codex_windows(data)
        self.assertNotIn('CANARY', json.dumps(result))
        self.assertEqual(result['windows'], [dict(used_percent=37, minutes=300, resets_at=1234)])
        with self.assertRaises(RuntimeError):
            limits.codex_windows({})
