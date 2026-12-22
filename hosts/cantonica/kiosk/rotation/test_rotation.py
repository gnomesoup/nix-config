import unittest
from unittest.mock import Mock


class PolicyTests(unittest.TestCase):
    def test_readings_debounce_and_fixed_mapping(self):
        from rotation import Controller, TRANSFORMS
        self.assertEqual(TRANSFORMS, {
            "normal": "normal", "bottom-up": "180", "left-up": "270", "right-up": "90"})
        callbacks = []
        sway = Mock()
        sway.apply.return_value = True
        controller = Controller(sway, lambda cb: callbacks.append(cb), Mock())
        controller.reading("normal")
        controller.reading("left-up")
        callbacks[0]()
        sway.apply.assert_not_called()
        callbacks[1]()
        sway.apply.assert_called_once_with("left-up")
        controller.reading("undefined")
        self.assertEqual(controller.latest, "left-up")

    def test_lock_preserves_transform_and_unlock_applies_latest_immediately(self):
        from rotation import Controller
        pending, published = [], []
        sway = Mock()
        sway.apply.side_effect = [False, True, True]
        c = Controller(sway, pending.append, lambda: published.append(c.locked))
        c.reading("normal")
        pending.pop()()
        self.assertIsNone(c.last_applied)
        c.reconcile()
        self.assertEqual(c.last_applied, "normal")
        c.toggle()
        c.reading("left-up")
        pending.pop()()
        c.reconcile()
        self.assertEqual(sway.apply.call_count, 2)
        c.toggle()
        self.assertEqual(c.last_applied, "left-up")
        self.assertEqual(published[-2:], [True, False])

    def test_failure_does_not_advance_or_erase_last_success(self):
        from rotation import Controller
        pending = []
        sway = Mock()
        sway.apply.side_effect = [True, False]
        c = Controller(sway, pending.append, Mock())
        c.reading("normal")
        pending.pop()()
        c.reading("left-up")
        pending.pop()()
        self.assertEqual(c.last_applied, "normal")

    def test_sensor_loss_cancels_pending_and_reconnect_accepts_fresh_reading(self):
        from rotation import Controller
        pending = []
        sway = Mock()
        c = Controller(sway, pending.append, Mock())
        c.reading("normal")
        c.unavailable()
        pending.pop()()
        c.reconcile()
        sway.apply.assert_not_called()
        c.reading("right-up")
        pending.pop()()
        sway.apply.assert_called_once_with("right-up")

    def test_watchdog_does_not_bypass_debounce(self):
        from rotation import Controller
        pending = []
        sway = Mock()
        c = Controller(sway, pending.append, Mock())
        c.reading("left-up")
        c.reconcile()
        sway.apply.assert_not_called()
        pending.pop()()
        c.reconcile()
        self.assertEqual(sway.apply.call_count, 2)


class SwayTests(unittest.TestCase):
    def test_rotation_requeries_logical_geometry_and_only_moves_wifi(self):
        from rotation import Sway
        landscape = {"name": "eDP-1", "active": True, "transform": "normal",
                     "rect": {"x": 100, "y": 20, "width": 1368, "height": 912}}
        portrait = dict(landscape, transform="270", rect={"x": 100, "y": 20, "width": 912, "height": 1368})
        tree = {"nodes": [{"app_id": "com.mmjo.cantonica.wifi", "id": 12},
                          {"app_id": "chromium", "id": 13}]}
        commands = []
        def ipc(*args):
            commands.append(args)
            if args == ("get_outputs",):
                return [portrait if len(commands) > 1 else landscape]
            if args == ("get_tree",):
                return tree
            return [{"success": True}]
        sway = Sway("/store/swaymsg")
        sway.ipc = ipc
        self.assertTrue(sway.apply("left-up"))
        self.assertIn(("command", "output eDP-1 transform 270"), commands)
        geometry = [c[1] for c in commands if c[0] == "command" and "resize" in c[1]]
        self.assertEqual(geometry, ['[con_id=12] resize set width 784 px height 500 px; [con_id=12] move absolute position 164 px 96 px'])
        commands.clear()
        # A new read must recover output disappearance, not trust a cached success.
        sway.ipc = lambda *args: []
        self.assertFalse(sway.apply("left-up"))

    def test_ipc_uses_absolute_argv_timeout_and_validates_results(self):
        import json
        import subprocess
        from unittest.mock import patch
        from rotation import Sway
        with self.assertRaises(ValueError):
            Sway("swaymsg")
        for output in ["eDP-1; exec bad", "*", "--", "bad name"]:
            with self.assertRaises(ValueError):
                Sway("/store/swaymsg", output)
        sway = Sway("/store/swaymsg", "HEADLESS-1")
        with patch("rotation.subprocess.run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, json.dumps([{"success": False}]))
            self.assertFalse(sway.command("output HEADLESS-1 transform 90"))
            args, kw = run.call_args
            self.assertEqual(args[0], ["/store/swaymsg", "-r", "-t", "command", "output HEADLESS-1 transform 90"])
            self.assertEqual(kw["timeout"], 2)
            self.assertNotIn("shell", kw)
            run.side_effect = subprocess.TimeoutExpired([], 2)
            self.assertFalse(sway.apply("normal"))
        for response in [[], {}, [{"success": True}, {"success": False}]]:
            sway.ipc = lambda *args: response
            self.assertFalse(sway.command("ignored"))


class SensorTests(unittest.TestCase):
    def test_claim_once_per_owner_changed_properties_restart_and_release(self):
        from types import SimpleNamespace
        from runtime import Sensor
        c = Mock()
        proxies = []
        def factory(*args):
            proxy = Mock()
            values = {"HasAccelerometer": True, "AccelerometerOrientation": "normal"}
            proxy.get_cached_property.side_effect = lambda k: SimpleNamespace(unpack=lambda: values[k])
            proxies.append(proxy)
            return proxy
        gio = SimpleNamespace(DBusProxy=SimpleNamespace(new_sync=factory),
                              DBusProxyFlags=SimpleNamespace(DO_NOT_AUTO_START=0),
                              DBusCallFlags=SimpleNamespace(NONE=0))
        sensor = Sensor(gio, Mock(), c)
        sensor.appeared(None, None, ":1.40")
        sensor.appeared(None, None, ":1.40")
        proxies[0].call_sync.assert_called_once_with("ClaimAccelerometer", None, 0, 3000, None)
        c.reading.assert_called_with("normal")
        callback = proxies[0].connect.call_args.args[1]
        callback(proxies[0], None, [])
        sensor.vanished()
        c.unavailable.assert_called_once()
        callback(proxies[0], None, [])  # Old-owner callbacks cannot rotate.
        count = c.reading.call_count
        sensor.appeared(None, None, ":1.41")
        self.assertEqual(c.reading.call_count, count + 1)
        self.assertEqual(len(proxies), 2)
        sensor.close()
        self.assertEqual(proxies[1].call_sync.call_args.args[0], "ReleaseAccelerometer")


class StateTests(unittest.TestCase):
    def test_private_atomic_state_status_and_corrupt_recovery(self):
        import json
        import os
        import pathlib
        import tempfile
        from app import State
        with tempfile.TemporaryDirectory() as runtime:
            state = State(runtime)
            self.assertEqual(state.status()["text"], "Offline")
            c = Mock(locked=True, latest="left-up", last_applied="normal")
            state.write(c, running=True)
            self.assertEqual(state.status()["text"], "Locked")
            self.assertEqual(state.path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(state.path.parent.stat().st_mode & 0o777, 0o700)
            c.locked = False
            state.write(c, running=True)
            self.assertEqual(state.status()["text"], "Auto")
            state.write(c, running=False)
            self.assertEqual(state.status()["text"], "Offline")
            state.path.write_text("broken")
            self.assertEqual(state.read(), {})
            self.assertEqual(list(state.path.parent.iterdir()), [state.path])

    def test_status_and_apply_do_not_import_gi_or_access_system_bus(self):
        import os
        import pathlib
        import subprocess
        import sys
        import tempfile
        with tempfile.TemporaryDirectory() as runtime:
            env = dict(os.environ, XDG_RUNTIME_DIR=runtime, CANTONICA_SWAYMSG="/no/swaymsg")
            app = str(pathlib.Path(__file__).with_name("app.py"))
            result = subprocess.run([sys.executable, "-B", app, "status"], env=env,
                                    capture_output=True, text=True, timeout=5)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('"Offline"', result.stdout)
            result = subprocess.run([sys.executable, "-B", app, "apply", "left-up"], env=env,
                                    capture_output=True, text=True, timeout=5)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertNotIn("gi", result.stderr)


class DaemonTests(unittest.TestCase):
    def test_system_bus_startup_failure_is_bounded_and_static(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from runtime import run
        gio, glib = Mock(), Mock()
        glib.Error = RuntimeError
        gio.bus_get_sync.side_effect = RuntimeError("private transport detail")
        with tempfile.TemporaryDirectory() as directory:
            state = Mock(path=Path(directory) / "state.json")
            state.read.return_value = {}
            with patch("sys.stderr") as stderr:
                self.assertEqual(run(Mock(), state, gio, glib), 1)
                self.assertNotIn("private transport", str(stderr.write.call_args_list))

    def test_signal_watchdog_name_watch_cleanup_and_cli(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        import signal
        import tempfile
        from app import State, main
        from runtime import run
        gio, glib = Mock(), Mock()
        glib.Error = RuntimeError
        gio.BusType.SYSTEM = 0
        signals = {}
        glib.unix_signal_add.side_effect = lambda priority, sig, callback: signals.setdefault(sig, callback)
        state_mock = Mock()
        state_mock.read.return_value = {"locked": False}
        with tempfile.TemporaryDirectory() as directory:
            from pathlib import Path
            state_mock.path = Path(directory) / "state.json"
            def dispatch():
                signals[signal.SIGUSR1]()
                signals[signal.SIGTERM]()
            glib.MainLoop.return_value.run.side_effect = dispatch
            self.assertEqual(run(Mock(), state_mock, gio, glib), 0)
            gio.bus_watch_name_on_connection.assert_called_once()
            self.assertEqual(glib.timeout_add.call_args.args[0], 2000)
            gio.bus_unwatch_name.assert_called_once()
            self.assertFalse(state_mock.write.call_args.kwargs["running"])
        with patch("runtime.run", return_value=0) as daemon, patch("app.State"):
            with patch.dict("os.environ", {"XDG_RUNTIME_DIR": "/unused"}):
                self.assertEqual(main(["daemon", "--swaymsg", "/store/swaymsg"]), 0)
                daemon.assert_called_once()


if __name__ == "__main__":
    unittest.main()
