"""Exercise the generated Sway startup hook with isolated dependency stubs."""
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest


class SessionTests(unittest.TestCase):
    def run_hook(self, compositor_alive):
        config = Path(os.environ['SWAY_CONFIG']).read_text()
        match = re.search(r'^\s*exec (/nix/store/\S+-cantonica-start-session-services)\s*$',
                          config, re.MULTILINE)
        if match is None:
            raise AssertionError('Declared Sway startup hook missing')
        source = Path(match.group(1)).read_text()
        with tempfile.TemporaryDirectory(dir=os.environ['TMPDIR']) as directory:
            root = Path(directory)
            stub = root / 'dependency'
            stub.write_text('#!' + sys.executable + '\n' + '''
import os
from pathlib import Path
import sys
root = Path(os.environ['FIXTURE_ROOT'])
name = Path(sys.argv[0]).name
with (root / 'events').open('a') as stream:
    stream.write(name + ' ' + ' '.join(sys.argv[1:]) + '\\n')
if name == 'swaymsg':
    raise SystemExit(0 if os.environ['COMPOSITOR_ALIVE'] == 'yes' else 1)
if name == 'dbus-update-activation-environment' or (name == 'systemctl' and 'start' in sys.argv):
    marker = root / (name + '-failed-once')
    if not marker.exists():
        marker.touch()
        raise SystemExit(1)
''')
            stub.chmod(0o700)
            for name in ('dbus-update-activation-environment', 'systemctl', 'swaymsg', 'sleep'):
                target = root / name
                target.symlink_to(stub)
                source = re.sub(r'/nix/store/[^/\s]+/bin/' + re.escape(name) + r'\b',
                                str(target), source)
            hook = root / 'hook'
            hook.write_text(source)
            hook.chmod(0o700)
            result = subprocess.run([str(hook)], capture_output=True, timeout=5,
                                    env=os.environ | {'FIXTURE_ROOT': str(root),
                                                      'COMPOSITOR_ALIVE': compositor_alive})
            events = (root / 'events').read_text().splitlines()
            return result, events

    def test_transient_import_and_target_failure_are_retried(self):
        result, events = self.run_hook('yes')
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        self.assertEqual(sum(e.startswith('dbus-update') for e in events), 3)
        self.assertEqual(sum(e.startswith('systemctl --user start') for e in events), 2)

    def test_dead_compositor_does_not_start_stale_session_services(self):
        result, events = self.run_hook('no')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(events, ['swaymsg -t get_version'])


if __name__ == '__main__':
    unittest.main()
