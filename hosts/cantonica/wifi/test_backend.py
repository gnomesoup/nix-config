"""Offline libnm tests: no NM client is constructed, no network is changed."""
import unittest
from app import NM, GLib, AP_FLAGS, SEC_FLAGS, make_connection, has_association, ap_network, saved_for
from policy import Network


class BackendTests(unittest.TestCase):
    def test_personal_profile_secrets_are_only_in_nm_settings(self):
        for mode, key in [('wpa2', 'wpa-psk'), ('wpa3', 'sae')]:
            n = Network(b'Example', mode, (1, 256, 0), 50, '/ap')
            c = make_connection(n, 'test-only-passphrase', 'kiosk')
            self.assertEqual(c.get_setting_wireless_security().get_key_mgmt(), key)
            self.assertEqual(c.get_setting_wireless_security().get_psk(), 'test-only-passphrase')
            self.assertTrue(c.get_setting_connection().get_autoconnect())
            self.assertEqual(c.get_setting_connection().get_num_permissions(), 1)
            self.assertTrue(c.verify())

    def test_open_has_no_security_setting(self):
        n = Network(b'Cafe', 'open', (0, 0, 0), 50, '/ap')
        c = make_connection(n, '', 'kiosk')
        self.assertIsNone(c.get_setting_wireless_security())
        self.assertTrue(c.verify())

    def test_future_key_management_is_not_accidentally_personal(self):
        from unittest.mock import patch
        from app import key_flags
        from policy import classify
        class Flags:
            KEY_MGMT_PSK = 256
            KEY_MGMT_FUTURE_ENTERPRISE = 16384
        with patch('app.SEC_FLAGS', Flags):
            self.assertEqual(classify(True, key_flags(256 | 16384), set()), 'unsupported')

    def test_security_unknown_bits_fail_closed(self):
        from app import key_flags
        from policy import classify
        self.assertEqual(classify(True, key_flags(256 | (1 << 30)), set()), 'unsupported')

    def test_invalid_password_is_a_fixed_user_error(self):
        from app import valid_password
        self.assertFalse(valid_password('wpa2', 'short'))
        self.assertFalse(valid_password('wpa2', 'z' * 64))
        self.assertTrue(valid_password('wpa2', 'a' * 64))
        self.assertTrue(valid_password('wpa2', 'test-only-passphrase'))
        self.assertTrue(valid_password('wpa3', 'x'))
        self.assertFalse(valid_password('wpa3', ''))
        self.assertFalse(valid_password('wpa3', 'a' * 64))

    def test_unsupported_cannot_create_profile(self):
        with self.assertRaises(ValueError):
            make_connection(Network(b'Enterprise', 'unsupported', (1, 0, 512), 50, '/ap'), '', 'kiosk')

    def test_association_requires_completed_wifi_activation_not_internet(self):
        class Device:
            def get_state(self): return self.state
            def get_active_access_point(self): return self.ap
        d = Device()
        for state in [NM.DeviceState.DISCONNECTED, NM.DeviceState.FAILED,
                      NM.DeviceState.NEED_AUTH, NM.DeviceState.IP_CONFIG]:
            d.state, d.ap = state, object()
            self.assertFalse(has_association(d))
        d.state = NM.DeviceState.ACTIVATED
        self.assertTrue(has_association(d))
        d.ap = None
        self.assertFalse(has_association(d))

    def test_saved_matching_uses_nm_compatibility_not_ssid_alone(self):
        class AP:
            def connection_valid(self, c): return c == 'correct-security'
        self.assertEqual(saved_for(AP(), ['wrong-security', 'correct-security']), 'correct-security')
        self.assertIsNone(saved_for(AP(), ['wrong-security']))

    def test_ap_enterprise_is_never_personal(self):
        class AP:
            def get_ssid(self): return GLib.Bytes.new(b'Enterprise')
            def get_flags(self): return AP_FLAGS.PRIVACY
            def get_rsn_flags(self): return SEC_FLAGS.KEY_MGMT_802_1X
            def get_wpa_flags(self): return SEC_FLAGS.NONE
            def get_strength(self): return 90
            def get_path(self): return '/ap'
        self.assertEqual(ap_network(AP()).security, 'unsupported')
