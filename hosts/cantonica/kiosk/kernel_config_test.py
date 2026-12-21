"""Check the generated Surface kernel config, not just requested Nix options."""
import os
from pathlib import Path
import unittest


class KernelConfigTests(unittest.TestCase):
    def test_touch_driver_and_userspace_interfaces_are_enabled(self):
        config = set(Path(os.environ['KERNEL_CONFIG']).read_text().splitlines())
        for symbol in ('HID_IPTS', 'HIDRAW', 'INPUT_UINPUT', 'INTEL_MEI', 'INTEL_MEI_ME'):
            with self.subTest(symbol=symbol):
                self.assertTrue(any(f'CONFIG_{symbol}={value}' in config
                                    for value in ('y', 'm')), symbol)

    def test_boot_storage_and_existing_wifi_driver_are_retained(self):
        config = set(Path(os.environ['KERNEL_CONFIG']).read_text().splitlines())
        for symbol in ('BLK_DEV_NVME', 'EXT4_FS', 'MWIFIEX_PCIE'):
            with self.subTest(symbol=symbol):
                self.assertTrue(any(f'CONFIG_{symbol}={value}' in config
                                    for value in ('y', 'm')), symbol)


if __name__ == '__main__':
    unittest.main()
