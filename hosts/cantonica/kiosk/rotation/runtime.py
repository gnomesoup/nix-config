"""Gio SensorProxy integration; dependencies injected for bus-free tests."""

import fcntl
import signal
import sys

from rotation import Controller

SENSOR = "net.hadess.SensorProxy"
PATH = "/net/hadess/SensorProxy"


class Sensor:
    def __init__(self, gio, connection, controller):
        self.gio, self.connection, self.controller = gio, connection, controller
        self.proxy = self.owner = None

    def appeared(self, connection, name, owner):
        if self.owner == owner:
            return
        self.owner = owner
        self.proxy = self.gio.DBusProxy.new_sync(
            self.connection, self.gio.DBusProxyFlags.DO_NOT_AUTO_START, None,
            owner, PATH, SENSOR, None)
        self.proxy.call_sync("ClaimAccelerometer", None, self.gio.DBusCallFlags.NONE, 3000, None)
        self.proxy.connect("g-properties-changed", self.changed)
        self.changed(self.proxy, None, [])

    def changed(self, proxy, changed, invalidated):
        if proxy is not self.proxy:
            return
        has = proxy.get_cached_property("HasAccelerometer")
        orientation = proxy.get_cached_property("AccelerometerOrientation")
        if has and has.unpack() and orientation:
            self.controller.reading(orientation.unpack())
        else:
            self.controller.unavailable()

    def vanished(self, *args):
        self.proxy = self.owner = None
        self.controller.unavailable()

    def close(self):
        if self.proxy:
            self.proxy.call_sync("ReleaseAccelerometer", None, self.gio.DBusCallFlags.NONE, 3000, None)
        self.proxy = self.owner = None


def run(sway, state, gio=None, glib=None):
    if gio is None:
        import gi
        gi.require_version("Gio", "2.0")
        from gi.repository import Gio, GLib
        gio, glib = Gio, GLib
    loop = glib.MainLoop()
    failed = False

    def stop(*args):
        loop.quit()
        return False

    def disconnected(*args):
        raise OSError("system bus closed")

    def guarded(callback):
        def invoke(*args):
            nonlocal failed
            try:
                return callback(*args)
            except (glib.Error, OSError, ValueError):
                failed = True
                print("Rotation service unavailable; supervisor will retry.", file=sys.stderr)
                return stop()
        return invoke

    with open(state.path.parent / "daemon.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        controller = Controller(sway, lambda cb: glib.timeout_add(400, guarded(cb)),
                                lambda: state.write(controller),
                                locked=state.read().get("locked") is True)
        try:
            connection = gio.bus_get_sync(gio.BusType.SYSTEM, None)
        except glib.Error:
            print("Rotation system bus unavailable; supervisor will retry.", file=sys.stderr)
            state.write(controller, running=False)
            return 1
        connection.connect("closed", guarded(disconnected))
        sensor = Sensor(gio, connection, controller)
        watch = gio.bus_watch_name_on_connection(connection, SENSOR, gio.BusNameWatcherFlags.NONE,
                                                 guarded(sensor.appeared), guarded(sensor.vanished))
        glib.unix_signal_add(glib.PRIORITY_DEFAULT, signal.SIGUSR1, guarded(controller.toggle))
        glib.unix_signal_add(glib.PRIORITY_DEFAULT, signal.SIGTERM, stop)
        glib.unix_signal_add(glib.PRIORITY_DEFAULT, signal.SIGINT, stop)
        timer = glib.timeout_add(2000, guarded(controller.reconcile))
        try:
            state.write(controller)
            loop.run()
        finally:
            gio.bus_unwatch_name(watch)
            glib.source_remove(timer)
            try:
                sensor.close()
            except glib.Error:
                pass
            state.write(controller, running=False)
        return int(failed)
