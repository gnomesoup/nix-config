"""Check the evaluated appliance browser target and title-independent Home rule."""
import os
from pathlib import Path
import re
import unittest


class BrowserTargetTests(unittest.TestCase):
    def test_browser_uses_local_authenticated_origin(self):
        script = Path(os.environ['BROWSER_SCRIPT']).read_text()
        self.assertIn('--app=https://cantonica.tailbb897.ts.net', script)
        self.assertIn('https://cantonica.tailbb897.ts.net/authelia/api/health', script)
        self.assertNotIn('ksp-d050', script)
        self.assertNotIn('11434', script)

    def test_home_matches_app_identity_even_on_login_page(self):
        config = Path(os.environ['SWAY_CONFIG']).read_text()
        match = re.search(r'for_window \[app_id="([^"]+)"\] mark --add wardrobe', config)
        self.assertIsNotNone(match, 'Home must not depend on Wardrowbe/Authelia page titles')
        assert match is not None
        pattern = match.group(1)
        self.assertRegex('chrome-cantonica.tailbb897.ts.net__-Default', pattern)
        self.assertIsNone(re.search(pattern, 'chrome-file___unrelated_html-Default'))
        self.assertIsNone(re.search(pattern, 'chrome-other.example__-Default'))


if __name__ == '__main__':
    unittest.main()
