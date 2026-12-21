"""Exercise the installed wrapper and real application with NM deliberately absent."""
import os
import subprocess
import sys
import time

binary = sys.argv[1]
for option in ('--self-test', '--help'):
    result = subprocess.run([binary, option], capture_output=True, timeout=5)
    assert result.returncode == 0, result.stderr.decode()
    assert result.stdout
invalid = subprocess.run([binary, '--invalid'], capture_output=True, timeout=5)
assert invalid.returncode == 2
# The enclosing test provides an isolated session bus and unreachable system bus.
assert 'absent-system-bus' in os.environ['DBUS_SYSTEM_BUS_ADDRESS']
primary = subprocess.Popen([binary, '--watch'], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
try:
    time.sleep(.8)
    assert primary.poll() is None, 'watcher exited during startup'
    for _ in range(2):
        result = subprocess.run([binary], capture_output=True, timeout=5)
        assert result.returncode == 0, result.stderr.decode()
    assert primary.poll() is None, 'primary exited after a manual open'
finally:
    primary.terminate()
    stdout, stderr = primary.communicate(timeout=5)
assert b'Traceback' not in stderr, stderr.decode()
assert b'CRITICAL' not in stderr, stderr.decode()
print('Installed CLI: imports, help, invalid option, watcher startup, async NM absence, two D-Bus manual opens: OK')
