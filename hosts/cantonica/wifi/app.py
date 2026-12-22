"""NetworkManager access is async; secrets stay in GI settings, never subprocesses."""
import os
import subprocess
import sys
import time
import uuid

import gi

gi.require_version('Gtk', '3.0')
gi.require_version('NM', '1.0')
from gi.repository import Gio, GLib, Gtk, Gdk, NM
from policy import Network, Recovery, classify, dedupe

AP_FLAGS = getattr(NM, '80211ApFlags')
SEC_FLAGS = getattr(NM, '80211ApSecurityFlags')


def key_flags(flags):
    result = set()
    known = 0
    for flag, name in [('KEY_MGMT_PSK', 'psk'), ('KEY_MGMT_SAE', 'sae'),
                       ('KEY_MGMT_802_1X', 'eap'), ('KEY_MGMT_OWE', 'owe'),
                       ('KEY_MGMT_OWE_TM', 'owe'), ('KEY_MGMT_EAP_SUITE_B_192', 'eap')]:
        value = int(getattr(SEC_FLAGS, flag, 0))
        known |= value
        if int(flags) & value:
            result.add(name)
    # Cipher flags are deliberately not treated as key-management flags.
    for name in dir(SEC_FLAGS):
        if name.startswith(('PAIR_', 'GROUP_')):
            known |= int(getattr(SEC_FLAGS, name))
    if int(flags) & ~known:
        result.add('unknown')
    return result


def ap_network(ap):
    ssid = ap.get_ssid()
    privacy = int(ap.get_flags()) & int(AP_FLAGS.PRIVACY)
    rsn, wpa = ap.get_rsn_flags(), ap.get_wpa_flags()
    return Network(bytes(ssid.get_data()) if ssid else b'',
                   classify(bool(privacy), key_flags(rsn), key_flags(wpa)),
                   (int(privacy), int(rsn), int(wpa)), int(ap.get_strength()), ap.get_path())


def has_association(device):
    return (device.get_state() == NM.DeviceState.ACTIVATED and
            device.get_active_access_point() is not None)


def saved_for(ap, connections):
    return next((c for c in connections if ap.connection_valid(c)), None)


def valid_password(mode, password):
    if mode == 'open':
        return True
    if mode == 'wpa2' and len(password) == 64:
        return all(c in '0123456789abcdefABCDEF' for c in password)
    minimum = 1 if mode == 'wpa3' else 8
    return minimum <= len(password.encode('utf-8')) <= 63


def make_connection(network, password, user):
    if network.security not in ('open', 'wpa2', 'wpa3'):
        raise ValueError('Unsupported Wi-Fi security')
    connection = NM.SimpleConnection.new()
    general = NM.SettingConnection.new()
    general.props.id = network.label
    general.props.uuid = str(uuid.uuid4())
    general.props.type = '802-11-wireless'
    general.props.autoconnect = True
    general.add_permission('user', user, None)
    connection.add_setting(general)
    wireless = NM.SettingWireless.new()
    wireless.props.ssid = GLib.Bytes.new(network.ssid)
    wireless.props.mode = 'infrastructure'
    connection.add_setting(wireless)
    if network.security != 'open':
        security = NM.SettingWirelessSecurity.new()
        security.props.key_mgmt = 'sae' if network.security == 'wpa3' else 'wpa-psk'
        security.props.psk = password
        security.props.proto = ['rsn']
        if network.security == 'wpa3':
            security.props.pmf = NM.SettingWirelessSecurityPmf.REQUIRED
        connection.add_setting(security)
    for kind in (NM.SettingIP4Config, NM.SettingIP6Config):
        setting = kind.new()
        setting.props.method = 'auto'
        connection.add_setting(setting)
    return connection


def keyboard(visible):
    executable = os.environ.get('CANTONICA_PKILL')
    if executable:
        signal = '-SIGRTMIN' if visible == 'toggle' else ('-SIGUSR2' if visible else '-SIGUSR1')
        subprocess.run([executable, signal,
                        '-x', 'wvkbd-mobintl'], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, check=False)


class Backend:
    def __init__(self, changed):
        self.changed = changed
        self.client = None
        self.pending = None
        self.radio_pending = None
        self.activation = None
        self.activation_handler = None
        self.request_device = None
        self.request_network = None
        self.message = 'Starting Wi-Fi…'
        self.scan_message = ''
        self.scanning = False
        self.scan_count = 0
        self.operation = 0
        self.signals = []
        NM.Client.new_async(None, self.ready, None)

    def ready(self, source, result, _data):
        try:
            self.client = NM.Client.new_finish(result)
        except GLib.Error:
            self.message = 'NetworkManager is unavailable. You can continue offline.'
            self.changed()
            return
        self.client.connect('notify', self.on_notify)
        self.sync_devices()
        self.message = ''
        self.changed()

    def on_notify(self, *_args):
        self.sync_devices()
        self.changed()

    def devices(self):
        return [d for d in self.client.get_devices() if isinstance(d, NM.DeviceWifi)] if self.client else []

    def sync_devices(self):
        for device in self.devices():
            if device.get_path() not in self.signals:
                self.signals.append(device.get_path())
                device.connect('notify', self.device_changed)
                device.connect('access-point-added', lambda *_: self.changed())
                device.connect('access-point-removed', lambda *_: self.changed())

    def device_changed(self, device, _property):
        if device.get_state() == NM.DeviceState.FAILED:
            self.message = 'Connection failed. Check the password, then Retry.'
        elif device.get_state() == NM.DeviceState.NEED_AUTH:
            self.message = 'Wi-Fi needs a password. Enter it below, then Retry.'
        elif device.get_state() == NM.DeviceState.ACTIVATED:
            self.message = ''
        elif (device.get_state() == NM.DeviceState.DISCONNECTED and
              getattr(self, 'request_device', None) is not device):
            self.message = ''
        self.changed()

    def associated(self):
        return any(has_association(d) for d in self.devices())

    def request_succeeded(self):
        active = getattr(self, 'activation', None)
        device = getattr(self, 'request_device', None)
        network = getattr(self, 'request_network', None)
        if active is None or device is None or network is None:
            return False
        if active.get_state() != NM.ActiveConnectionState.ACTIVATED or not has_association(device):
            return False
        current = device.get_active_connection()
        return (current is not None and current.get_path() == active.get_path() and
                ap_network(device.get_active_access_point()).key == network.key)

    def wifi_disabled(self):
        return bool(self.client and self.client.get_nm_running() and
                    not self.client.wireless_get_enabled())

    def enable_available(self):
        return bool(self.wifi_disabled() and self.client.wireless_hardware_get_enabled()
                    and self.radio_pending is None)

    def enable_wifi(self):
        if self.radio_pending is not None:
            return
        if not self.client or not self.client.get_nm_running():
            self.message = 'NetworkManager is unavailable. You can continue offline.'
        elif not self.client.wireless_hardware_get_enabled():
            self.message = 'Wi-Fi is disabled by the hardware radio switch. Turn it on and try again.'
        elif self.client.wireless_get_enabled():
            self.message = ''
        else:
            cancellable = Gio.Cancellable.new()
            self.radio_pending = cancellable
            self.message = 'Enabling Wi-Fi…'
            self.changed()

            def enabled(client, result, _data):
                try:
                    success = client.dbus_set_property_finish(result)
                except GLib.Error:
                    success = False
                if self.radio_pending is not cancellable:
                    return
                self.radio_pending = None
                self.message = ('' if success else
                                'Could not enable Wi-Fi. Check local permissions and try again.')
                # Read back the NM cache; do not announce success before WirelessEnabled changes.
                self.changed()

            self.client.dbus_set_property('/org/freedesktop/NetworkManager',
                                          'org.freedesktop.NetworkManager', 'WirelessEnabled',
                                          GLib.Variant('b', True), -1, cancellable, enabled, None)
            return
        self.changed()

    def status(self):
        if not self.client or not self.client.get_nm_running():
            return 'NetworkManager is unavailable. You can continue offline.'
        if self.message:
            return self.message
        for d in self.devices():
            if has_association(d):
                return 'Connected to ' + ap_network(d.get_active_access_point()).label
        if not self.client.wireless_hardware_get_enabled():
            return 'Wi-Fi is disabled by the hardware radio switch. Turn it on and try again.'
        if not self.client.wireless_get_enabled():
            return 'Wi-Fi is off. Tap Enable Wi-Fi, then Refresh.'
        if not self.devices():
            return 'No Wi-Fi adapter found. You can continue offline.'
        if any(NM.DeviceState.PREPARE <= d.get_state() <= NM.DeviceState.SECONDARIES for d in self.devices()):
            return 'Connecting…'
        if getattr(self, 'scan_message', ''):
            return self.scan_message
        return 'Not connected. Choose a network to get started.'

    def networks(self):
        return dedupe(ap_network(ap) for d in self.devices() for ap in d.get_access_points())

    def locate(self, network):
        for d in self.devices():
            for ap in d.get_access_points():
                if ap.get_path() == network.path and ap_network(ap).key == network.key:
                    return d, ap
        return None, None

    def saved(self, network):
        _, ap = self.locate(network)
        return saved_for(ap, self.client.get_connections()) if ap else None

    def scan(self):
        if self.scanning:
            return
        devices = self.devices()
        if not devices:
            self.changed()
            return
        self.scanning = True
        self.scan_count = len(devices)
        self.scan_message = 'Looking for nearby networks…'
        self.changed()
        for device in devices:
            device.request_scan_async(None, self.scan_finished, None)

    def scan_finished(self, device, result, _data):
        try:
            device.request_scan_finish(result)
            self.scan_message = ''
        except GLib.Error:
            self.scan_message = 'Refresh is not available yet. Wait a moment and try again.'
        self.scan_count -= 1
        self.scanning = self.scan_count > 0
        self.changed()

    def cancel(self):
        # Cancels only an outstanding request. Never deletes or deactivates a profile.
        self.operation += 1
        self.message = ''
        self.scan_message = ''
        active = getattr(self, 'activation', None)
        handler = getattr(self, 'activation_handler', None)
        if active is not None and handler is not None:
            active.disconnect(handler)
        self.activation = None
        self.activation_handler = None
        self.request_device = None
        self.request_network = None
        if self.radio_pending:
            self.radio_pending.cancel()
            self.radio_pending = None
        if self.pending:
            self.pending.cancel()
            self.pending = None

    def connect_network(self, network, password):
        if network.security == 'unsupported':
            self.message = 'This network needs enterprise or unsupported security. Choose another network.'
            self.changed()
            return
        device, ap = self.locate(network)
        if not device:
            self.message = 'That network is no longer nearby. Refresh and choose again.'
            self.changed()
            return
        saved = self.saved(network)
        if network.security != 'open' and not saved and not password:
            self.message = 'Enter the Wi-Fi password first.'
            self.changed()
            return
        if (password or not saved) and not valid_password(network.security, password):
            self.message = ('Use 8–63 bytes or 64 hexadecimal characters for WPA2.'
                            if network.security == 'wpa2' else 'Enter a WPA3 password of 1–63 bytes.')
            self.changed()
            return
        self.cancel()
        token = self.operation
        cancellable = Gio.Cancellable.new()
        self.pending = cancellable
        self.request_device = device
        self.request_network = network
        self.message = 'Connecting…'
        self.changed()

        def finished(client, result, is_new):
            active = None
            try:
                if is_new:
                    active = client.add_and_activate_connection_finish(result)
                else:
                    active = client.activate_connection_finish(result)
                message = ''
            except GLib.Error:
                message = 'Could not connect. Check the password or local permissions, then Retry.'
            if token == self.operation:
                self.pending = None
                self.message = message
                if active is not None:
                    self.activation = active

                    def state_changed(source, _property):
                        if token != self.operation or self.activation is not source:
                            return
                        if source.get_state() == NM.ActiveConnectionState.DEACTIVATED:
                            self.message = 'Connection failed. Check the password, then Retry.'
                        self.changed()

                    self.activation_handler = active.connect('notify::state', state_changed)
                self.changed()

        def activate():
            if token == self.operation:
                self.client.activate_connection_async(saved, device, ap.get_path(), cancellable,
                                                      finished, False)

        if saved:
            if password and network.security != 'open':
                # Change only the supplied secret; keep identity and all existing profile settings.
                clone = NM.SimpleConnection.new_clone(saved)
                clone.get_setting_wireless_security().props.psk = password

                def updated(remote, result, _data):
                    try:
                        remote.update2_finish(result)
                    except GLib.Error:
                        if token == self.operation:
                            self.pending = None
                            self.message = 'Could not save the password. Check local permissions and Retry.'
                            self.changed()
                        return
                    activate()

                saved.update2(clone.to_dbus(NM.ConnectionSerializationFlags.ALL),
                              NM.SettingsUpdate2Flags.TO_DISK, None, cancellable, updated, None)
            else:
                activate()
        else:
            connection = make_connection(network, password, 'kiosk')
            self.client.add_and_activate_connection_async(connection, device, ap.get_path(),
                                                         cancellable, finished, True)


CSS = b'''
window { background: #f5f1e7; color: #272b2a; }
label { color: #272b2a; font-size: 19px; }
.title { font-size: 34px; font-weight: 600; }
.subtitle { color: #626962; font-size: 17px; }
.status { background: #e5e9df; border-radius: 12px; padding: 16px; }
button { min-height: 48px; min-width: 64px; padding: 8px 16px;
         background: #fffdf7; color: #272b2a; border-radius: 10px;
         border: 1px solid #c7cbbf; font-size: 18px; }
button.suggested-action { background: #3d6254; color: #ffffff; }
button.close-control { min-width: 48px; padding: 8px; }
button.close-control label { font-size: 28px; }
button:disabled { color: #8b8d86; }
entry { min-height: 48px; padding: 4px 12px; font-size: 21px;
        background: #fffdf7; color: #272b2a; border-radius: 8px; }
checkbutton { min-height: 48px; font-size: 17px; }
row { padding: 4px; }
row:selected { background: #d8e1d5; }
'''


class Chooser(Gtk.Application):
    def __init__(self, backend_factory=Backend):
        super().__init__(application_id='com.mmjo.cantonica.wifi',
                         flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.backend_factory = backend_factory
        self.backend = None
        self.window = None
        self.policy = Recovery()
        self.watching = False
        self.selected = None
        self.rows = {}
        self.render_key = None

    def do_startup(self):
        Gtk.Application.do_startup(self)
        self.hold()
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), provider,
                                                Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.backend = self.backend_factory(self.changed)
        GLib.timeout_add_seconds(1, self.tick)

    def do_command_line(self, command):
        args = command.get_arguments()[1:]
        if '--watch' in args:
            self.watching = True
            self.tick()
        else:
            self.policy.manual()
            self.open_window()
        return 0

    def do_activate(self):
        self.policy.manual()
        self.open_window()

    def tick(self):
        if self.watching and self.policy.tick(time.monotonic(), self.backend.associated()):
            self.open_window()
        return GLib.SOURCE_CONTINUE

    def changed(self):
        if self.backend is None:
            return
        self.tick()
        if self.window and self.backend.request_succeeded():
            self.dismiss()
            return
        if self.window:
            self.render()

    def button(self, label, callback):
        button = Gtk.Button(label=label)
        button.connect('clicked', callback)
        return button

    def open_window(self):
        if self.window:
            self.window.present()
            return
        self.selected = None
        self.render_key = None
        self.window = Gtk.ApplicationWindow(application=self, title='Wi-Fi · Cantonica')
        self.window.set_default_size(900, 560)
        self.window.connect('delete-event', self.dismiss)
        self.window.connect('destroy', self.destroyed)
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=16)
        self.window.add(outer)
        header = Gtk.Box(spacing=12)
        title = Gtk.Label(label='Wi-Fi', xalign=0)
        title.get_style_context().add_class('title')
        header.pack_start(title, True, True, 0)
        self.enable_button = self.button('Enable Wi-Fi', lambda *_: self.backend.enable_wifi())
        header.pack_start(self.enable_button, False, False, 0)
        self.refresh_button = self.button('Refresh', lambda *_: self.backend.scan())
        header.pack_start(self.refresh_button, False, False, 0)
        header.pack_start(self.button('Keyboard', self.toggle_keyboard), False, False, 0)
        self.close_button = self.button('×', self.dismiss)
        self.close_button.get_style_context().add_class('close-control')
        self.close_button.set_tooltip_text('Close Wi-Fi dialog')
        self.close_button.get_accessible().set_name('Close Wi-Fi dialog')
        header.pack_end(self.close_button, False, False, 0)
        outer.pack_start(header, False, False, 0)
        body = Gtk.Box(spacing=16, homogeneous=True)
        outer.pack_start(body, True, True, 0)
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.listbox.connect('row-selected', self.row_selected)
        scroll.add(self.listbox)
        body.pack_start(scroll, True, True, 0)
        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        body.pack_start(right, True, True, 0)
        # Both lists/forms scroll independently; action buttons stay above the OSK.
        form_scroll = Gtk.ScrolledWindow()
        form_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        form = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        form_scroll.add(form)
        right.pack_start(form_scroll, True, True, 0)
        self.status_label = Gtk.Label(xalign=0)
        self.status_label.set_line_wrap(True)
        self.status_label.set_max_width_chars(28)
        self.status_label.get_style_context().add_class('status')
        form.pack_start(self.status_label, False, False, 0)
        self.selection_label = Gtk.Label(label='Select a network', xalign=0)
        self.selection_label.set_line_wrap(True)
        self.selection_label.set_max_width_chars(28)
        form.pack_start(self.selection_label, False, False, 0)
        self.password = Gtk.Entry(visibility=False, placeholder_text='Wi-Fi password')
        self.password.set_input_purpose(Gtk.InputPurpose.PASSWORD)
        self.password.set_input_hints(Gtk.InputHints.NO_SPELLCHECK)
        self.password.connect('activate', self.connect_selected)
        form.pack_start(self.password, False, False, 0)
        self.show_password = Gtk.CheckButton(label='Show password')
        self.show_password.connect('toggled', lambda b: self.password.set_visibility(b.get_active()))
        form.pack_start(self.show_password, False, False, 0)
        actions = Gtk.Box(spacing=10, homogeneous=True)
        self.connect_button = self.button('Connect / Retry', self.connect_selected)
        self.connect_button.get_style_context().add_class('suggested-action')
        actions.pack_start(self.connect_button, True, True, 0)
        self.offline_button = self.button('Continue offline', self.dismiss)
        actions.pack_start(self.offline_button, True, True, 0)
        right.pack_start(actions, False, False, 0)
        self.window.show_all()
        self.render()
        self.backend.scan()
        self.window.present()

    def render(self):
        self.status_label.set_text(self.backend.status())
        self.refresh_button.set_sensitive(not self.backend.scanning)
        self.enable_button.set_sensitive(self.backend.enable_available())
        self.offline_button.set_visible(self.backend is not None and not self.backend.associated())
        networks = self.backend.networks()
        key = tuple((n.key, n.path, n.strength) for n in networks)
        if key != self.render_key:
            old_key = self.selected.key if self.selected else None
            self.render_key = key
            self.rebuilding = True
            for row in self.listbox.get_children():
                self.listbox.remove(row)
            self.rows = {}
            for n in networks:
                label = f'{n.label}    ·    {n.strength}%    ·    {self.security_label(n)}'
                row = Gtk.ListBoxRow()
                button_label = Gtk.Label(label=label, xalign=0, margin=14)
                button_label.set_line_wrap(True)
                button_label.set_max_width_chars(46)
                row.add(button_label)
                row.set_size_request(-1, 64)
                self.rows[row] = n
                self.listbox.add(row)
                row.show_all()
                if old_key == n.key:
                    self.selected = n
                    self.listbox.select_row(row)
            self.rebuilding = False
            if not any(n.key == old_key for n in networks):
                self.selected = None
                self.password.set_text('')
                self.show_password.set_active(False)
            if not networks:
                row = Gtk.ListBoxRow(selectable=False, activatable=False)
                label = Gtk.Label(label='No nearby networks yet. Try Refresh.', margin=18)
                label.set_line_wrap(True)
                row.add(label)
                self.listbox.add(row)
                row.show_all()
        self.update_selection()

    @staticmethod
    def security_label(network):
        return {'open': 'Open · not encrypted', 'wpa2': 'WPA2 Personal',
                'wpa3': 'WPA3 Personal', 'unsupported': 'Unsupported / enterprise'}[network.security]

    def row_selected(self, _list, row):
        if getattr(self, 'rebuilding', False):
            return
        previous = self.selected.key if self.selected else None
        self.selected = self.rows.get(row)
        if self.selected is None or self.selected.key != previous:
            self.password.set_text('')
            self.show_password.set_active(False)
        self.update_selection()

    def update_selection(self):
        n = self.selected
        personal = bool(n and n.security in ('wpa2', 'wpa3'))
        self.password.set_visible(personal)
        self.show_password.set_visible(personal)
        self.connect_button.set_sensitive(bool(n and n.security != 'unsupported'))
        if not n:
            self.selection_label.set_text('Select a network above')
        elif n.security == 'unsupported':
            self.selection_label.set_text('Enterprise and other unsupported networks need an administrator.')
        elif self.backend.saved(n):
            self.selection_label.set_text(n.label + ' · Saved. Leave password empty to reuse it.')
        else:
            self.selection_label.set_text(n.label + ' · ' + self.security_label(n))

    def connect_selected(self, *_args):
        if self.selected:
            secret = self.password.get_text()
            self.password.set_text('')
            self.show_password.set_active(False)
            keyboard(False)
            self.backend.connect_network(self.selected, secret)
            secret = None

    def toggle_keyboard(self, *_args):
        keyboard('toggle')

    def dismiss(self, *_args):
        self.policy.dismiss()
        self.backend.cancel()
        keyboard(False)
        if self.window:
            self.password.set_text('')
            self.window.destroy()
        return True

    def destroyed(self, *_args):
        self.window = None
        self.selected = None
        self.rows = {}
        self.render_key = None


def main():
    if '--self-test' in sys.argv:
        print('GTK ' + str(Gtk.get_major_version()) + '; libnm ' + NM.MAJOR_VERSION.__str__())
        return 0
    if '--help' in sys.argv or '-h' in sys.argv:
        print('Usage: cantonica-wifi [--watch]\n'
              'Open the single-instance Wi-Fi chooser. --watch waits 45 seconds without Wi-Fi.\n'
              'No internet probes are performed. --self-test checks packaged GI imports.')
        return 0
    if any(arg != '--watch' for arg in sys.argv[1:]):
        print('Unknown option. Use --help.', file=sys.stderr)
        return 2
    # GTK3 derives the native Wayland app_id from the program name, not the
    # Gtk.Application D-Bus ID. Keep Sway's floating-window rule effective.
    GLib.set_prgname('com.mmjo.cantonica.wifi')
    return Chooser().run(sys.argv)


if __name__ == '__main__':
    raise SystemExit(main())
