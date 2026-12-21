"""Exercise Gtk.Application D-Bus forwarding across real processes."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest


def serve(path, args):
    from app import Chooser, GLib
    from test_gui import OfflineBackend

    class RecordingChooser(Chooser):
        def record(self, event):
            with open(path, 'a', encoding='utf-8') as stream:
                stream.write(event + '\n')

        def do_startup(self):
            super().do_startup()
            self.record('ready')
            GLib.timeout_add_seconds(10, lambda: (self.quit(), False)[1])

        def open_window(self):
            super().open_window()
            self.record('window:' + str(id(self.window)))

    return RecordingChooser(OfflineBackend).run([sys.argv[0]] + args)


class IpcTests(unittest.TestCase):
    def test_watcher_stays_hidden_and_manual_uses_single_remote_window(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get('TMPDIR')) as directory:
            path = str(Path(directory) / 'events')
            command = [sys.executable, __file__, '--serve', path]
            primary = subprocess.Popen(command + ['--watch'], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                deadline = time.monotonic() + 5
                while not Path(path).exists() and time.monotonic() < deadline:
                    time.sleep(.02)
                self.assertTrue(Path(path).exists(), 'primary did not start')
                self.assertEqual(Path(path).read_text().splitlines(), ['ready'])
                for _ in range(2):
                    result = subprocess.run(command, capture_output=True, timeout=5)
                    self.assertEqual(result.returncode, 0, result.stderr.decode())
                lines = Path(path).read_text().splitlines()
                self.assertEqual(len(lines), 3)
                self.assertEqual(lines[1], lines[2])
                self.assertTrue(lines[1].startswith('window:'))
            finally:
                primary.terminate()
                primary.communicate(timeout=5)


if __name__ == '__main__' and sys.argv[1:2] == ['--serve']:
    raise SystemExit(serve(sys.argv[2], sys.argv[3:]))
