"""Validate sudo's parsed policy rather than assuming a textual rule works."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import unittest


def inigo_rules(path):
    policy = json.loads(Path(path).read_text())
    return [rule for rule in policy.get('User_Specs', [])
            if {'username': 'inigo'} in rule['User_List']]


class TemporaryAccessTests(unittest.TestCase):
    def test_full_passwordless_access_is_only_for_cantonica(self):
        rules = inigo_rules('enabled.json')
        self.assertEqual(len(rules), 1)
        rule = rules[0]
        self.assertEqual(rule['User_List'], [{'username': 'inigo'}])
        self.assertEqual(rule['Host_List'], [{'hostname': 'cantonica'}])
        self.assertEqual(len(rule['Cmnd_Specs']), 1)
        command = rule['Cmnd_Specs'][0]
        self.assertEqual(command['Commands'], [{'command': 'ALL'}])
        self.assertEqual(command['runasusers'], [{'username': 'ALL'}])
        self.assertEqual(command['runasgroups'], [{'usergroup': 'ALL'}])
        options = {key: value for item in command['Options']
                   for key, value in item.items()}
        self.assertIs(options['authenticate'], False)
        self.assertEqual(options['notafter'], '20261223045959Z')
        last_second = datetime.strptime(options['notafter'], '%Y%m%d%H%M%SZ')
        first_denied_second = last_second.replace(tzinfo=timezone.utc) + timedelta(seconds=1)
        self.assertEqual(first_denied_second,
                         datetime(2026, 12, 23, 5, tzinfo=timezone.utc))

    def test_disabling_temporary_access_removes_the_entire_grant(self):
        self.assertEqual(inigo_rules('revoked.json'), [])


if __name__ == '__main__':
    unittest.main()
