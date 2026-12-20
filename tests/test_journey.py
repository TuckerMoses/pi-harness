import asyncio
import base64
import json
import os
import runpy
import unittest
from unittest.mock import AsyncMock, patch

import pair
from profiles import resolve

journey = runpy.run_path(os.environ['TEST_JOURNEY'])


class Journey(unittest.TestCase):
    def test_actions_are_closed(self):
        decode = journey['decode']
        for action in [None, {}, {'op': 'click', 'tab': 1, 'x': 1280, 'y': 1},
                       {'op': 'scroll', 'tab': 3, 'dy': 751}, {'op': 'view', 'tab': True},
                       {'op': 'view', 'tab': 4}, {'op': 'view', 'tab': 1, 'url': 'not-allowed'},
                       {'op': 'finish', 'outcome': 'completed', 'evidence': ''}]:
            self.assertIsNone(decode(json.dumps(action)))
        for action in [{'op': 'click', 'tab': 2, 'x': 0, 'y': 799}, {'op': 'scroll', 'tab': 1, 'dy': -400},
                       {'op': 'view', 'tab': 3}, {'op': 'finish', 'outcome': 'unclear', 'evidence': 'missing'}]:
            self.assertEqual(decode(json.dumps(action)), action)

    def test_no_oracle_until_after_finish(self):
        async def simulate():
            frame = base64.b64encode(b'\x89PNG\r\n\x1a\nfixture').decode()
            frames = json.dumps({'images': [frame] * 3}).encode()
            oracle = {'expectedAdd': True, 'empty': True, 'successNotice': True,
                      'emptyCartSeen': False, 'persisted': False, 'private': 'GROUND_TRUTH'}
            driver = AsyncMock()
            driver.stdin.write = lambda data: self.assertEqual(json.loads(data), {'op': 'finish'})
            driver.stdout.readline.side_effect = [frames, json.dumps({'oracle': oracle}).encode()]
            driver.wait.return_value = 0
            metrics = {'calls': 0, 'usage': {'totalTokens': 0}}
            with patch.object(pair, 'turn', new_callable=AsyncMock) as turn:
                turn.return_value = (json.dumps(dict(op='finish', outcome='completed', evidence='banner')),
                                     {'totalTokens': 345})
                actions = await journey['interact'](driver, object(), resolve('user'), metrics)
                self.assertNotIn('GROUND_TRUTH', str(turn.call_args))
                self.assertEqual(turn.call_args.kwargs['images'], [frame] * 3)
            self.assertFalse(journey['score']('mutant', actions, metrics))
            self.assertTrue(metrics['false_success'])
            self.assertEqual(metrics['usage']['totalTokens'], 345)
            actions[-1]['outcome'] = 'failed'
            self.assertFalse(journey['score']('mutant', actions, metrics))
            metrics['emptyCartSeen'] = True
            self.assertTrue(journey['score']('mutant', actions, metrics))
            metrics['expectedAdd'] = False
            self.assertFalse(journey['score']('mutant', actions, metrics))
        asyncio.run(simulate())
