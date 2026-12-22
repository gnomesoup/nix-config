"""Exercise the installed Gio daemon on an isolated, synthetic SensorProxy bus."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time

from gi.repository import Gio, GLib

SENSOR = "net.hadess.SensorProxy"
PATH = "/net/hadess/SensorProxy"
XML = f'''<node><interface name="{SENSOR}">
<method name="ClaimAccelerometer"/><method name="ReleaseAccelerometer"/>
<property name="HasAccelerometer" type="b" access="read"/>
<property name="AccelerometerOrientation" type="s" access="read"/>
</interface></node>'''


def main(executable):
    # dbus-run-session is mandatory: never fall back to the real system bus.
    address = os.environ["DBUS_SESSION_BUS_ADDRESS"]
    connection = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    methods = []
    values = {"HasAccelerometer": GLib.Variant("b", True),
              "AccelerometerOrientation": GLib.Variant("s", "normal")}

    def method(conn, sender, path, interface, name, parameters, invocation):
        methods.append(name)
        invocation.return_value(None)

    registration = connection.register_object(
        PATH, Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0], method,
        lambda conn, sender, path, interface, name: values[name], None)
    owner = Gio.bus_own_name_on_connection(connection, SENSOR, Gio.BusNameOwnerFlags.NONE, None, None)
    context = GLib.MainContext.default()

    def wait(predicate):
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline:
            while context.pending():
                context.iteration(False)
            if predicate():
                return
            time.sleep(.01)
        raise AssertionError("synthetic SensorProxy condition timed out")

    with tempfile.TemporaryDirectory() as runtime:
        state = Path(runtime) / "inigo-rotation/state.json"
        def read():
            return json.loads(state.read_text()) if state.exists() else {}
        env = dict(os.environ, XDG_RUNTIME_DIR=runtime, DBUS_SYSTEM_BUS_ADDRESS=address)
        # Deliberately unavailable IPC: this test only exercises the real Gio boundary.
        process = subprocess.Popen([executable, "daemon", "--swaymsg", "/no/swaymsg"],
                                   env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            wait(lambda: methods.count("ClaimAccelerometer") == 1 and read().get("latest") == "normal")
            process.send_signal(signal.SIGUSR1)
            wait(lambda: read().get("locked") is True)
            values["AccelerometerOrientation"] = GLib.Variant("s", "left-up")
            connection.emit_signal(None, PATH, "org.freedesktop.DBus.Properties", "PropertiesChanged",
                                   GLib.Variant("(sa{sv}as)", (SENSOR, values, [])))
            wait(lambda: read().get("latest") == "left-up")
            assert read()["applied"] is None
            process.send_signal(signal.SIGUSR1)
            wait(lambda: read().get("locked") is False)
            Gio.bus_unown_name(owner)
            wait(lambda: read().get("latest") is None)
            owner = Gio.bus_own_name_on_connection(connection, SENSOR, Gio.BusNameOwnerFlags.NONE, None, None)
            wait(lambda: methods.count("ClaimAccelerometer") == 2 and read().get("latest") == "left-up")
            assert process.poll() is None
            process.terminate()
            wait(lambda: process.poll() is not None)
            stdout, stderr = process.communicate(timeout=2)
            assert process.returncode == 0, stderr
            assert not stdout and not stderr, (stdout, stderr)
            assert methods.count("ReleaseAccelerometer") == 1, methods
            assert read()["running"] is False
            print("Installed Gio daemon: claim, properties, SIGUSR1, owner loss/recovery, release: PASS")
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate(timeout=2)
            Gio.bus_unown_name(owner)
            connection.unregister_object(registration)


if __name__ == "__main__":
    main(sys.argv[1])
