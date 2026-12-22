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

    def test_close_is_a_touch_sized_top_right_control(self):
        a = self.app
        a.open_window()
        a.window.resize(900, 500)
        drain()
        self.assertEqual(a.close_button.get_label(), '×')
        self.assertEqual(a.close_button.get_accessible().get_name(), 'Close Wi-Fi dialog')
        self.assertGreaterEqual(a.close_button.get_allocated_width(), 48)
        self.assertGreaterEqual(a.close_button.get_allocated_height(), 48)
        header = a.close_button.get_parent()
        self.assertIs(header.get_children()[-1], a.close_button)
        close_x, close_y = a.close_button.translate_coordinates(a.window, 0, 0)
        _, connect_y = a.connect_button.translate_coordinates(a.window, 0, 0)
        self.assertGreater(close_x, a.window.get_allocated_width() / 2)
        self.assertLess(close_y, connect_y)

    def test_close_clears_password_and_cancels_without_changing_wifi(self):
        from unittest.mock import patch
        a = self.app
        a.open_window()
        a.password.set_text('synthetic-test-secret')
        entry = a.password
        with patch('app.keyboard') as keyboard, \
                patch.object(a.backend, 'cancel', wraps=a.backend.cancel) as cancel, \
                patch.object(a.backend, 'enable_wifi') as enable, \
                patch.object(a.backend, 'connect_network') as connect:
            a.close_button.clicked()
        drain()
        self.assertIsNone(a.window)
        self.assertEqual(entry.get_text(), '')
        self.assertTrue(a.policy.suppressed)
        cancel.assert_called_once_with()
        keyboard.assert_called_once_with(False)
        enable.assert_not_called()
        connect.assert_not_called()

    def test_continue_offline_is_separate_and_only_visible_when_disconnected(self):
        from unittest.mock import patch
        a = self.app
        a.open_window()
        drain()
        self.assertEqual(a.offline_button.get_label(), 'Continue offline')
        self.assertTrue(a.offline_button.get_visible())
        self.assertIsNot(a.offline_button.get_parent(), a.close_button.get_parent())
        with patch.object(a.backend, 'associated', return_value=True):
            a.changed()
            self.assertFalse(a.offline_button.get_visible())
            self.assertTrue(a.close_button.get_visible())
        a.changed()
        self.assertTrue(a.offline_button.get_visible())
        with patch.object(a.backend, 'enable_wifi') as enable, \
                patch.object(a.backend, 'connect_network') as connect:
            a.offline_button.clicked()
        self.assertIsNone(a.window)
        enable.assert_not_called()
        connect.assert_not_called()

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
