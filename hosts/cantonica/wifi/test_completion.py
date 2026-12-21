"""A callback accepting activation is NOT the completed user connection."""
import unittest
from unittest.mock import patch
from app import Backend, GLib, NM, make_connection
from policy import Network
from test_async import Client


class Active:
    def __init__(self, path='/active/request'):
        self.path = path
        self.state = NM.ActiveConnectionState.ACTIVATING
        self.callbacks = {}
    def get_path(self): return self.path
    def get_state(self): return self.state
    def connect(self, signal, callback):
        self.callbacks[1] = callback
        return 1
    def disconnect(self, handler): self.callbacks.pop(handler, None)


class Device:
    def __init__(self, active):
        self.active = active
        self.state = NM.DeviceState.ACTIVATED
        self.ap = object()
    def get_state(self): return self.state
    def get_active_access_point(self): return self.ap
    def get_active_connection(self): return self.active


class CompletionTests(unittest.TestCase):
    def setUp(self):
        self.b = Backend.__new__(Backend)
        self.b.changed = lambda: None
        self.b.pending = None
        self.b.radio_pending = None
        self.b.activation = None
        self.b.activation_handler = None
        self.b.operation = 0
        self.b.message = ''
        self.b.client = Client()
        self.active = Active()
        self.b.client.activate_connection_finish = lambda result: self.active
        self.b.client.add_and_activate_connection_finish = lambda result: self.active
        self.d = Device(Active('/active/old'))
        self.ap = Active('/ap')
        self.n = Network(b'Requested', 'wpa2', (1, 256, 0), 80, '/ap')
        self.current = Network(b'Old network', 'wpa2', (1, 256, 0), 80, '/old')
        self.b.locate = lambda n: (self.d, self.ap)
        self.b.saved = lambda n: None
        self.patcher = patch('app.ap_network', side_effect=lambda ap: self.current)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    def request(self): self.b.connect_network(self.n, 'test-only-passphrase')
    def finish(self):
        args = self.b.client.calls[-1][1]
        args[-2](self.b.client, object(), args[-1])
    def activate_target(self):
        self.d.active = self.active
        self.current = self.n
        self.active.state = NM.ActiveConnectionState.ACTIVATED

    def test_manual_already_connected_is_not_a_successful_user_request(self):
        self.activate_target()
        self.assertFalse(self.b.request_succeeded())

    def test_requires_callback_success_exact_activation_and_selected_security(self):
        self.request()
        self.activate_target()
        self.assertFalse(self.b.request_succeeded())  # state arrived before callback
        self.finish()
        self.assertTrue(self.b.request_succeeded())
        self.active.state = NM.ActiveConnectionState.ACTIVATING
        self.assertFalse(self.b.request_succeeded())
        self.active.state = NM.ActiveConnectionState.ACTIVATED
        self.d.active = Active('/active/unrelated')
        self.assertFalse(self.b.request_succeeded())
        self.d.active = self.active
        self.current = Network(b'Requested', 'open', (0, 0, 0), 80, '/evil')
        self.assertFalse(self.b.request_succeeded())
        self.current = self.n
        self.d.state = NM.DeviceState.IP_CONFIG
        self.assertFalse(self.b.request_succeeded())
        self.d.state = NM.DeviceState.ACTIVATED
        self.assertTrue(self.b.request_succeeded())

    def test_accepted_request_while_old_ap_stays_activated_does_not_close(self):
        self.request()
        self.finish()
        self.assertFalse(self.b.request_succeeded())
        self.active.state = NM.ActiveConnectionState.ACTIVATED
        self.assertFalse(self.b.request_succeeded())
        self.activate_target()
        self.assertTrue(self.b.request_succeeded())

    def test_cancel_drops_accepted_request_and_stale_callback(self):
        self.request()
        self.finish()
        self.b.cancel()
        self.activate_target()
        self.assertFalse(self.b.request_succeeded())
        self.assertEqual(self.active.callbacks, {})
        self.request()
        self.b.cancel()
        self.finish()
        self.assertFalse(self.b.request_succeeded())

    def test_failed_request_cannot_complete_from_old_association(self):
        self.request()
        def failed(result): raise GLib.Error('DO-NOT-DISPLAY private error')
        self.b.client.add_and_activate_connection_finish = failed
        self.activate_target()
        self.finish()
        self.assertFalse(self.b.request_succeeded())
        self.assertIn('Retry', self.b.message)
        self.assertNotIn('DO-NOT-DISPLAY', self.b.message)

    def test_failed_saved_password_update_never_arms_completion(self):
        class Remote:
            def update2(self, *args): self.args = args
            def update2_finish(self, result): raise GLib.Error('DO-NOT-DISPLAY update error')
        remote = Remote()
        self.b.saved = lambda n: remote
        with patch.object(NM.SimpleConnection, 'new_clone',
                          return_value=make_connection(self.n, 'old-test-password', 'kiosk')):
            self.request()
        self.activate_target()
        remote.args[-2](remote, object(), None)
        self.assertFalse(self.b.request_succeeded())
        self.assertEqual(self.b.client.calls, [])
        self.assertIn('Could not save', self.b.message)
