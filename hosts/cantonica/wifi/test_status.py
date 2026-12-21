"""Status updates must not overwrite a newer activation error or outlive requests."""
import unittest
from app import Backend, NM


class Client:
    running = True
    def get_nm_running(self): return self.running
    def wireless_hardware_get_enabled(self): return True
    def wireless_get_enabled(self): return True


class StatusTests(unittest.TestCase):
    def setUp(self):
        self.b = Backend.__new__(Backend)
        self.b.client = Client()
        self.b.changed = lambda: None
        self.b.pending = None
        self.b.radio_pending = None
        self.b.operation = 0
        self.b.message = ''
        self.b.devices = lambda: []

    def test_cancel_clears_stale_connecting_message(self):
        self.b.message = 'Connecting…'
        self.b.cancel()
        self.assertEqual(self.b.message, '')
        self.assertNotIn('Connecting', self.b.status())

    def test_daemon_absence_takes_priority_over_old_operation_status(self):
        self.b.message = 'Connecting…'
        self.b.client.running = False
        self.assertIn('unavailable', self.b.status())

    def test_scan_finish_preserves_newer_connection_error(self):
        class Device:
            def request_scan_finish(self, result): pass
        self.b.scan_count = 1
        self.b.scanning = True
        self.b.message = 'Connection failed. Check the password, then Retry.'
        self.b.scan_finished(Device(), object(), None)
        self.assertIn('Retry', self.b.message)

    def test_scan_start_preserves_connection_error(self):
        class Device:
            def request_scan_async(self, *args): pass
        self.b.scanning = False
        self.b.devices = lambda: [Device()]
        self.b.message = 'Connection failed. Check the password, then Retry.'
        self.b.scan()
        self.assertIn('Retry', self.b.message)

    def test_disconnected_without_active_request_drops_old_error(self):
        class Device:
            def get_state(self): return NM.DeviceState.DISCONNECTED
        self.b.message = 'Connection failed. Check the password, then Retry.'
        self.b.device_changed(Device(), None)
        self.assertEqual(self.b.message, '')
