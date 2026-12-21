"""Radio controls use fake transport only: never change this host's radio."""
import unittest
from app import Backend, GLib


class RadioClient:
    def __init__(self):
        self.enabled = False
        self.hardware = True
        self.running = True
        self.error = False
        self.calls = []
    def get_nm_running(self): return self.running
    def wireless_get_enabled(self): return self.enabled
    def wireless_hardware_get_enabled(self): return self.hardware
    def dbus_set_property(self, *args): self.calls.append(args)
    def dbus_set_property_finish(self, result):
        if self.error:
            raise GLib.Error('DO-NOT-DISPLAY radio authorization detail')
        return True


class RadioTests(unittest.TestCase):
    def setUp(self):
        self.b = Backend.__new__(Backend)
        self.b.client = RadioClient()
        self.b.radio_pending = None
        self.b.pending = None
        self.b.operation = 0
        self.b.message = ''
        self.events = []
        self.b.changed = lambda: self.events.append(self.b.message)
        self.b.devices = lambda: []

    def finish(self):
        args = self.b.client.calls[-1]
        args[-2](self.b.client, object(), args[-1])

    def test_enable_is_async_property_set_not_shell_or_optimistic_success(self):
        self.assertTrue(self.b.wifi_disabled())
        self.b.enable_wifi()
        self.assertEqual(len(self.b.client.calls), 1)
        args = self.b.client.calls[0]
        self.assertEqual(args[:3], ('/org/freedesktop/NetworkManager',
                                   'org.freedesktop.NetworkManager', 'WirelessEnabled'))
        self.assertTrue(args[3].get_boolean())
        self.assertIsNotNone(self.b.radio_pending)
        self.assertFalse(self.b.enable_available())
        self.finish()
        self.assertIsNone(self.b.radio_pending)
        self.assertNotIn('Wi-Fi enabled', self.b.status())  # read-back is still off
        self.b.client.enabled = True
        self.assertFalse(self.b.wifi_disabled())

    def test_missing_daemon_and_hardware_block_do_not_write(self):
        client = self.b.client
        for running, hardware in [(False, True), (True, False)]:
            client.running, client.hardware = running, hardware
            self.b.enable_wifi()
            self.assertEqual(client.calls, [])
            self.assertFalse(self.b.enable_available())
        self.assertIn('hardware', self.b.message)
        self.b.client = None
        self.b.enable_wifi()
        self.assertIn('unavailable', self.b.message)

    def test_permission_failure_is_fixed_and_retryable(self):
        self.b.enable_wifi()
        self.b.client.error = True
        self.finish()
        self.assertNotIn('DO-NOT-DISPLAY', self.b.message)
        self.assertIn('permissions', self.b.message)
        self.assertTrue(self.b.enable_available())

    def test_double_enable_and_cancelled_completion_are_safe(self):
        self.b.enable_wifi()
        cancellable = self.b.radio_pending
        self.b.enable_wifi()
        self.assertEqual(len(self.b.client.calls), 1)
        self.b.cancel()
        self.assertTrue(cancellable.is_cancelled())
        self.b.message = 'newer status'
        self.b.client.error = True
        self.finish()
        self.assertEqual(self.b.message, 'newer status')
