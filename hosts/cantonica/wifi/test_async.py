"""Async boundaries use a fake transport, with real GI connections/cancellables."""
import unittest
from unittest.mock import patch
from app import Backend, GLib, NM, make_connection
from policy import Network


class AP:
    def get_path(self): return '/ap'


class Client:
    def __init__(self):
        self.calls = []
        self.error = False
    def activate_connection_async(self, *args): self.calls.append(('saved', args))
    def add_and_activate_connection_async(self, *args): self.calls.append(('new', args))
    def activate_connection_finish(self, result):
        if self.error: raise GLib.Error('DO-NOT-DISPLAY sensitive error data')
    def add_and_activate_connection_finish(self, result):
        return self.activate_connection_finish(result)


class AsyncTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.b = Backend.__new__(Backend)
        self.b.changed = lambda: self.events.append(self.b.message)
        self.b.client = Client()
        self.b.pending = None
        self.b.radio_pending = None
        self.b.operation = 0
        self.b.message = ''
        self.b.locate = lambda n: ('device', AP())
        self.b.saved = lambda n: None
        self.n = Network(b'Unit test', 'wpa2', (1, 256, 0), 60, '/ap')

    def finish_last(self):
        _, args = self.b.client.calls[-1]
        args[-2](self.b.client, object(), args[-1])

    def test_new_profile_is_user_owned_and_passed_directly_to_libnm(self):
        self.b.connect_network(self.n, 'test-only-passphrase')
        kind, args = self.b.client.calls[-1]
        self.assertEqual(kind, 'new')
        self.assertEqual(args[0].get_setting_connection().get_num_permissions(), 1)
        self.assertEqual(list(args[0].get_setting_connection().props.permissions), ['user:kiosk:'])
        self.assertEqual(args[0].get_setting_wireless_security().get_psk(), 'test-only-passphrase')
        self.finish_last()
        self.assertIsNone(self.b.pending)

    def test_saved_profile_reused_without_deleting_or_replacing(self):
        saved = object()
        self.b.saved = lambda n: saved
        self.b.connect_network(self.n, '')
        kind, args = self.b.client.calls[-1]
        self.assertEqual(kind, 'saved')
        self.assertIs(args[0], saved)

    def test_failure_uses_fixed_message_and_allows_retry(self):
        self.b.connect_network(self.n, 'test-only-passphrase')
        self.b.client.error = True
        self.finish_last()
        self.assertNotIn('DO-NOT-DISPLAY', self.b.message)
        self.assertIn('Retry', self.b.message)
        self.b.connect_network(self.n, 'replacement-test-password')
        self.assertEqual(len(self.b.client.calls), 2)

    def test_cancel_ignores_stale_callback_and_preserves_profile(self):
        self.b.connect_network(self.n, 'test-only-passphrase')
        cancellable = self.b.pending
        self.b.cancel()
        self.assertTrue(cancellable.is_cancelled())
        self.b.message = 'newer status'
        self.b.client.error = True
        self.finish_last()
        self.assertEqual(self.b.message, 'newer status')
        self.assertEqual(len(self.b.client.calls), 1)

    def test_saved_password_update_finishes_before_activation(self):
        class Remote:
            def update2(self, *args): self.update = args
            def update2_finish(self, result): pass
        remote = Remote()
        self.b.saved = lambda n: remote
        clone = make_connection(self.n, 'old-test-password', 'kiosk')
        with patch.object(NM.SimpleConnection, 'new_clone', return_value=clone):
            self.b.connect_network(self.n, 'replacement-test-password')
        self.assertEqual(self.b.client.calls, [])
        self.assertEqual(remote.update[1], NM.SettingsUpdate2Flags.TO_DISK)
        remote.update[-2](remote, object(), None)
        self.assertEqual(self.b.client.calls[-1][0], 'saved')
        self.assertEqual(clone.get_setting_wireless_security().get_psk(), 'replacement-test-password')

    def test_disconnected_and_wrong_password_states_are_fixed_messages(self):
        class Device:
            def get_state(self): return NM.DeviceState.NEED_AUTH
        self.b.device_changed(Device(), None)
        self.assertIn('password', self.b.message)
        self.assertIn('Retry', self.b.message)

    def test_scan_error_never_relays_nm_error(self):
        class Device:
            def request_scan_finish(self, result):
                raise GLib.Error('DO-NOT-DISPLAY sensitive error data')
        self.b.scan_count = 1
        self.b.scanning = True
        self.b.scan_finished(Device(), object(), None)
        self.assertFalse(self.b.scanning)
        self.assertNotIn('DO-NOT-DISPLAY', self.b.message)
