"""Real GTK widgets, isolated session bus/display, no real NM client."""
import unittest
from app import Chooser, Gtk, GLib
from policy import Network


class OfflineBackend:
    scanning = False
    def __init__(self, changed):
        self.changed = changed
        self.completed = False
        self.items = [Network(b'Touch test', 'wpa2', (1, 256, 0), 80, '/ap')]
    def status(self): return 'Not connected. Choose Wi-Fi, or continue offline.'
    def networks(self): return self.items
    def associated(self): return False
    def enable_available(self): return False
    def enable_wifi(self): pass
    def scan(self): pass
    def saved(self, n): return None
    def cancel(self): self.completed = False
    def request_succeeded(self): return self.completed
    def connect_network(self, n, password): pass


def drain():
    while Gtk.events_pending():
        Gtk.main_iteration_do(False)


class GuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = Chooser(OfflineBackend)
        cls.app.set_application_id('com.mmjo.cantonica.wifi.GuiTest')
        cls.app.register(None)

    def tearDown(self):
        self.app.dismiss()
        drain()

    def test_successful_user_request_closes_but_manual_connected_open_stays(self):
        from unittest.mock import patch
        a = self.app
        with patch.object(a.backend, 'associated', return_value=True):
            a.open_window()
            a.changed()
            self.assertIsNotNone(a.window)  # an existing association is not a request
            a.backend.completed = True
            a.changed()
            self.assertIsNone(a.window)
            a.changed()  # late notification must not touch destroyed widgets
            a.policy.manual()
            a.open_window()
            a.changed()
            self.assertIsNotNone(a.window)

    def test_enable_wifi_is_a_touch_action(self):
        a = self.app
        a.open_window()
        drain()
        self.assertEqual(a.enable_button.get_label(), 'Enable Wi-Fi')
        self.assertGreaterEqual(a.enable_button.get_allocated_height(), 44)
        self.assertFalse(a.enable_button.get_sensitive())

    def test_keyboard_uses_authoritative_toggle_not_private_visibility(self):
        from unittest.mock import patch
        with patch('app.keyboard') as control:
            self.app.toggle_keyboard()
            self.app.toggle_keyboard()
        self.assertEqual([call.args for call in control.call_args_list],
                         [('toggle',), ('toggle',)])

    def test_small_touch_viewport_and_secret_default(self):
        a = self.app
        a.open_window()
        a.window.resize(900, 500)
        a.listbox.select_row(next(iter(a.rows)))
        drain()
        minimum, natural = a.window.get_preferred_size()
        self.assertLessEqual(minimum.height, 500)
        self.assertLessEqual(minimum.width, 900)
        self.assertFalse(a.password.get_visibility())
        self.assertTrue(a.password.get_visible())
        self.assertGreaterEqual(a.connect_button.get_allocated_height(), 44)
        self.assertGreaterEqual(a.refresh_button.get_allocated_height(), 44)

    def test_single_window_dismiss_and_callback_safety(self):
        a = self.app
        a.open_window()
        old = a.window
        a.open_window()
        self.assertIs(a.window, old)
        a.dismiss()
        a.changed()
        self.assertIsNone(a.window)
        a.policy.manual()
        a.open_window()
        self.assertIsNot(a.window, old)

    def test_selection_is_stable_on_signal_refresh(self):
        a = self.app
        a.open_window()
        a.listbox.select_row(next(iter(a.rows)))
        a.password.set_text('test-only-passphrase')
        a.backend.items = [Network(b'Touch test', 'wpa2', (1, 256, 0), 75, '/ap')]
        a.changed()
        self.assertEqual(a.password.get_text(), 'test-only-passphrase')
        self.assertIsNotNone(a.selected)
