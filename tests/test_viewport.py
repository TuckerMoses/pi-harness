import json
import unittest

import viewport


class Viewport(unittest.TestCase):
    def test_role_separation(self):
        ordinary = viewport.observer('observe')
        deliberate = viewport.observer('verify')
        designer = viewport.observer('inspect-ui')
        self.assertIn('astra', ordinary['model'])
        self.assertEqual(ordinary['effort'], 'high')
        self.assertIn('sol', deliberate['model'])
        self.assertIn('astra', designer['model'])
        self.assertNotIn('independently inspect', ordinary['prompt'])
        self.assertIn('independently inspect', deliberate['prompt'])
        for role in (ordinary, deliberate, designer):
            self.assertEqual(role['tools'], [])
            self.assertEqual(role['packages'], [])
            self.assertEqual(role['children'], [])

    def test_action_filter(self):
        for bad in ([], {'op': 'view', 'url': 'about:blank'}, {'op': 'ref', 'ref': '#send'},
                    {'op': 'click', 'x': 800, 'y': 0}, {'op': 'click', 'x': True, 'y': 1},
                    {'op': 'click', 'x': 0, 'y': -1}, {'op': 'finish', 'outcome': 'completed'},
                    {'op': 'finish', 'outcome': 'completed', 'evidence': '', 'friction': []}):
            with self.assertRaises(ValueError):
                viewport.action(json.dumps(bad), True)
        ref = {'op': 'ref', 'ref': 'e3'}
        with self.assertRaises(ValueError):
            viewport.action(json.dumps(ref), False)
        self.assertEqual(viewport.action(json.dumps(ref), True), ref)
        for good in ({'op': 'click', 'x': 799, 'y': 479}, {'op': 'view'},
                     {'op': 'finish', 'outcome': 'unclear', 'friction': [], 'evidence': 'Nothing changed'}):
            self.assertEqual(viewport.action(json.dumps(good), False), good)
