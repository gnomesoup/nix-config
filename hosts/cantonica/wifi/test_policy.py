import unittest
from policy import Recovery, classify, dedupe, Network


class SelectionTests(unittest.TestCase):
    def test_security_is_fail_closed(self):
        self.assertEqual(classify(False, set(), set()), 'open')
        self.assertEqual(classify(True, {'psk'}, set()), 'wpa2')
        self.assertEqual(classify(True, {'sae'}, set()), 'wpa3')
        self.assertEqual(classify(True, {'psk', 'sae'}, {'psk'}), 'wpa3')
        for rsn, wpa in [({'eap'}, set()), ({'psk', 'eap'}, set()),
                         ({'owe'}, set()), (set(), {'psk'}), (set(), set())]:
            self.assertEqual(classify(True, rsn, wpa), 'unsupported')

    def test_selection_keeps_security_and_raw_ssid_separate(self):
        a = Network(b'Cafe', 'open', (0, 0, 0), 30, '/a')
        b = Network(b'Cafe', 'wpa2', (1, 256, 0), 80, '/b')
        c = Network(b'Cafe', 'open', (0, 0, 0), 90, '/c')
        d = Network(b'\xff', 'open', (0, 0, 0), 70, '/d')
        hidden = Network(b'', 'open', (0, 0, 0), 100, '/e')
        chosen = dedupe([a, b, c, d, hidden])
        self.assertEqual([n.path for n in chosen], ['/c', '/b', '/d'])
        self.assertNotEqual(d.key, Network(b'\xfe', 'open', (0, 0, 0), 70, '/f').key)


class RecoveryTests(unittest.TestCase):
    def test_grace_boundary_and_no_repeated_popup(self):
        p = Recovery()
        self.assertFalse(p.tick(100, False))
        self.assertFalse(p.tick(144.999, False))
        self.assertTrue(p.tick(145, False))
        self.assertFalse(p.tick(146, False))

    def test_dismissal_manual_and_real_reconnection(self):
        p = Recovery()
        p.tick(0, False)
        p.dismiss()
        self.assertFalse(p.tick(60, False))
        self.assertTrue(p.manual())
        self.assertFalse(p.tick(100, False))
        self.assertFalse(p.tick(101, True))
        self.assertFalse(p.tick(102, False))
        self.assertFalse(p.tick(146.999, False))
        self.assertTrue(p.tick(147, False))

    def test_associated_ignores_internet_outage_and_resets_grace(self):
        p = Recovery()
        self.assertFalse(p.tick(0, False))
        self.assertFalse(p.tick(44, True))
        self.assertFalse(p.tick(10000, True))
        self.assertFalse(p.tick(10001, False))
        self.assertFalse(p.tick(10045, False))
        self.assertTrue(p.tick(10046, False))


if __name__ == '__main__':
    unittest.main()
