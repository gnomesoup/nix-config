#!/usr/bin/env python3
"""Smoke-test built kiosk clients in isolated headless Wayland, never the host seat.

Run inside a private dbus-run-session. The JSON argument contains built paths
from the host's evaluated config. The sole session alteration omits the real
systemd startup hook and adds a headless output; clients are otherwise unmodified.
The system bus is deliberately absent, so no host Wi-Fi settings are changed.
"""
import argparse
import json
import os
from pathlib import Path
import re
import shlex
import signal
import subprocess
import tempfile
import time


def nodes(tree):
    yield tree
    for child in tree.get('nodes', []) + tree.get('floating_nodes', []):
        yield from nodes(child)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('paths', type=Path)
    args = parser.parse_args()
    paths = json.loads(args.paths.read_text())
    root = Path(tempfile.mkdtemp(prefix='cantonica-wayland-', dir=os.environ['TMPDIR']))
    runtime = root / 'runtime'
    runtime.mkdir(mode=0o700)
    env = os.environ | {
        'HOME': str(root / 'home'),
        'XDG_CONFIG_HOME': str(root / 'config'),
        'XDG_DATA_HOME': str(root / 'data'),
        'XDG_CACHE_HOME': str(root / 'cache'),
        'XDG_RUNTIME_DIR': str(runtime),
        'DBUS_SYSTEM_BUS_ADDRESS': f'unix:path={root}/absent-system-bus',
        'WLR_BACKENDS': 'headless',
        'WLR_RENDERER': 'pixman',
        'WLR_HEADLESS_OUTPUTS': '1',
        'XDG_CURRENT_DESKTOP': 'sway',
        'GDK_BACKEND': 'wayland',
        'GTK_THEME': 'Adwaita',
    }
    for key in ('HOME', 'XDG_CONFIG_HOME', 'XDG_DATA_HOME', 'XDG_CACHE_HOME'):
        Path(env[key]).mkdir(mode=0o700)
    config = root / 'sway.conf'
    config.write_text('\n'.join(
        line for line in Path(paths['swayConfig']).read_text().splitlines()
        if not line.lstrip().startswith('exec ')
    ) + '\noutput HEADLESS-1 mode 1368x912 scale 1\n')
    processes = []
    streams = []

    def launch(name, command, extra_env=None):
        stream = (root / f'{name}.log').open('w')
        streams.append(stream)
        proc = subprocess.Popen(command, env=env | (extra_env or {}), stdout=stream,
                                stderr=subprocess.STDOUT, start_new_session=True)
        processes.append(proc)
        return proc

    def ipc(*command):
        return json.loads(subprocess.check_output(
            [paths['sway'] + '/bin/swaymsg', *command], env=env))

    def tree():
        return ipc('-t', 'get_tree')

    def wait_for(predicate, description, timeout=15):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return
            time.sleep(.2)
        raise AssertionError(description)

    def capture(name):
        subprocess.run([paths['grim'] + '/bin/grim', str(root / name)], env=env, check=True)

    def keyboard_state():
        active_keyboards = set()
        maximum_keyboards = 0
        pressed_keys = set()
        for line in (root / 'keyboard.log').read_text().splitlines():
            reserve = re.search(r'zwlr_layer_surface_v1[#@](\d+)\.set_exclusive_zone\((\d+)\)', line)
            destroy = re.search(r'zwlr_layer_surface_v1[#@](\d+)\.destroy\(', line)
            key_event = re.search(r'zwp_virtual_keyboard_v1[#@]\d+\.key\(\d+, (\d+), ([01])\)', line)
            if key_event:
                if key_event.group(2) == '1':
                    pressed_keys.add(key_event.group(1))
                else:
                    pressed_keys.discard(key_event.group(1))
            if reserve and int(reserve.group(2)) > 0:
                active_keyboards.add(reserve.group(1))
            if destroy:
                active_keyboards.discard(destroy.group(1))
            maximum_keyboards = max(maximum_keyboards, len(active_keyboards))
        return active_keyboards, maximum_keyboards, pressed_keys

    try:
        sway = launch('sway', [paths['sway'] + '/bin/sway', '-c', str(config)])
        wait_for(lambda: list(runtime.glob('sway-ipc.*.sock')) or sway.poll() is not None,
                 'Sway did not start')
        if sway.poll() is not None:
            raise RuntimeError('Sway exited: ' + (root / 'sway.log').read_text())
        env['SWAYSOCK'] = str(next(runtime.glob('sway-ipc.*.sock')))
        env['WAYLAND_DISPLAY'] = next(p.name for p in runtime.glob('wayland-*')
                                       if not p.name.endswith('.lock'))
        # wlrctl's short-lived devices otherwise add/remove the seat capability
        # before an on-screen keyboard can subscribe to pointer events.
        pointer = launch('pointer-holder', [paths['pointerHolder']])
        wait_for(lambda: 'ready' in (root / 'pointer-holder.log').read_text(),
                 'Headless test pointer did not become ready')
        subprocess.run([paths['dbus'] + '/bin/dbus-update-activation-environment',
                        'XDG_RUNTIME_DIR', 'WAYLAND_DISPLAY', 'XDG_CURRENT_DESKTOP',
                        'XDG_DATA_HOME', 'XDG_CONFIG_HOME', 'XDG_CACHE_HOME'], env=env, check=True)
        browser = launch('browser', [paths['browser']])
        bar = launch('bar', shlex.split(paths['bar']))
        keyboard = launch('keyboard', shlex.split(paths['keyboard']),
                          {'WAYLAND_DEBUG': 'client'})
        wifi = launch('wifi', shlex.split(paths['wifi']))
        wait_for(lambda: any('wardrobe' in n.get('marks', []) for n in nodes(tree())),
                 'Chromium did not receive the wardrobe mark')
        time.sleep(2)
        for name, proc in [('browser', browser), ('bar', bar), ('keyboard', keyboard),
                           ('wifi', wifi), ('pointer-holder', pointer)]:
            if proc.poll() is not None:
                raise RuntimeError(name + ' exited: ' + (root / f'{name}.log').read_text())
        wardrobe = next(n for n in nodes(tree()) if 'wardrobe' in n.get('marks', []))
        other_page = root / 'other.html'
        other_page.write_text('''<!doctype html><title>Unrelated kiosk test</title>
<input id="first" autofocus><input id="second">
<script>
let count = 0;
const timer = setInterval(() => {
  document.getElementById(count++ % 2 ? 'first' : 'second').focus();
  if (count >= 50) {
    clearInterval(timer);
    document.getElementById('first').focus();
  }
}, 50);
document.getElementById('first').addEventListener('input', event => {
  document.title = 'Keyboard input: ' + JSON.stringify(event.target.value);
});
document.getElementById('first').addEventListener('keydown', event => {
  if (event.key === 'Enter') document.title = 'Keyboard return: ' + JSON.stringify(event.target.value);
});
</script>''')
        other = launch('other-browser', [paths['chromium'] + '/bin/chromium',
                       '--ozone-platform=wayland', '--enable-wayland-ime', '--no-first-run',
                       '--no-default-browser-check',
                       '--user-data-dir=' + str(root / 'other-browser-profile'),
                       '--app=' + other_page.as_uri()])
        wait_for(lambda: any(n.get('name') == 'Unrelated kiosk test' for n in nodes(tree())),
                 'Second browser app did not open')
        assert next(n for n in nodes(tree()) if 'wardrobe' in n.get('marks', []))['id'] == wardrobe['id'], (
            'Unrelated Chromium app stole the Home destination')
        time.sleep(4)
        protocol = (root / 'keyboard.log').read_text()
        self_activations = len(re.findall(r'zwp_input_method_v2[#@]\d+\.activate\(', protocol))
        assert self_activations >= 10, ('Focus test did not exercise automatic activation', self_activations)
        assert all(n['rect']['height'] >= 912 - 64 - 300
                   for n in nodes(tree()) if (n.get('app_id') or '').startswith('chrome-')), (
            'Keyboard surfaces consumed more than one reserved keyboard height')
        layout = json.loads(Path(paths['keyboardData']).read_text())['landscape']
        other_id = next(n['id'] for n in nodes(tree()) if n.get('name') == 'Unrelated kiosk test')
        assert next(n['rect']['height'] for n in nodes(tree()) if n.get('id') == other_id) == 912 - 64 - 300, (
            'Keyboard did not remain visible for the final focused input')

        def click_key(page, label):
            rows = layout[page]['rows']
            for row_number, row in enumerate(rows):
                offset = 0.0
                for key in row:
                    if key['label'] == label:
                        x = round((offset + key['width'] / 2) * 1368 / 10)
                        y = round(912 - 300 + (row_number + .5) * 300 / 4)
                        assert ipc('seat', 'seat0', 'cursor', 'set', str(x - 3), str(y))[0]['success']
                        # Native motion inside the key settles wvkbd's enter coordinates.
                        subprocess.run([paths['wlrctl'] + '/bin/wlrctl', 'pointer', 'move', '2', '0'],
                                       env=env, check=True)
                        time.sleep(.05)
                        subprocess.run([paths['wlrctl'] + '/bin/wlrctl', 'pointer', 'move', '1', '0'],
                                       env=env, check=True)
                        subprocess.run([paths['wlrctl'] + '/bin/wlrctl', 'pointer', 'click'],
                                       env=env, check=True)
                        time.sleep(.1)
                        return
                    offset += key['width']
            raise AssertionError(('Missing keyboard key', page, label))

        def other_title():
            return next(n['name'] for n in nodes(tree()) if n.get('id') == other_id)

        capture('keyboard-letters.png')
        expected_text = ''
        for page, label, emitted in [
                (0, '⇧', ''), (0, 'a', 'A'), (0, '⇧', ''), (0, '123', ''),
                (1, '1', '1'), (1, '@', '@'), (1, '#+=', ''),
                (2, '#', '#'), (2, '\\', '\\'), (2, '`', '`'), (2, '€', '€'),
                (2, 'ABC', ''), (0, '⇧', ''), (0, 'space', ' '), (0, 'b', 'b')]:
            click_key(page, label)
            if emitted:
                expected_text += emitted
                wait_for(lambda: other_title() == 'Keyboard input: ' + json.dumps(expected_text, ensure_ascii=False),
                         'Keyboard key did not emit expected text: ' + label)
            if label == '123':
                capture('keyboard-numbers.png')
            if label == '#+=':
                capture('keyboard-symbols.png')
        click_key(0, '⌫')
        expected_text = expected_text[:-1]
        wait_for(lambda: other_title() == 'Keyboard input: ' + json.dumps(expected_text, ensure_ascii=False),
                 'Backspace did not remove the last character')
        click_key(0, 'a')
        expected_text += 'a'
        wait_for(lambda: other_title() == 'Keyboard input: ' + json.dumps(expected_text, ensure_ascii=False),
                 'Letter entry after returning from symbols failed')
        click_key(0, 'return')
        wait_for(lambda: other_title() == 'Keyboard return: ' + json.dumps(expected_text, ensure_ascii=False),
                 'Return key did not reach the focused input')
        verified_character_keys = 0
        for page in range(3):
            if page == 1:
                click_key(0, '123')
            elif page == 2:
                click_key(1, '#+=')
            for row in layout[page]['rows']:
                for key in row:
                    label = key['label']
                    if key['kind'] == 1 and len(label) == 1 and (label.isascii() or label in '€£'):
                        click_key(page, label)
                        expected_text += label
                        wait_for(lambda: other_title() == 'Keyboard input: ' + json.dumps(expected_text, ensure_ascii=False),
                                 'Printed key differs from entered character: ' + label)
                        verified_character_keys += 1
        os.killpg(other.pid, signal.SIGTERM)
        other.wait(timeout=5)
        capture('kiosk.png')
        subprocess.run([shlex.split(paths['wifi'])[0]], env=env, check=True, timeout=10)
        wait_for(lambda: any(n.get('app_id') == 'com.mmjo.cantonica.wifi' for n in nodes(tree())),
                 'Native Wayland Wi-Fi window missing')
        chooser = next(n for n in nodes(tree()) if n.get('app_id') == 'com.mmjo.cantonica.wifi')
        assert chooser.get('type') == 'floating_con', chooser
        capture('wifi.png')
        keyboard.send_signal(signal.SIGUSR2)
        time.sleep(2)
        keyboard_args = shlex.split(paths['keyboard'])
        keyboard_height = max(int(keyboard_args[keyboard_args.index(flag) + 1])
                              for flag in ('-H', '-L'))
        current_chooser = next(n for n in nodes(tree())
                               if n.get('app_id') == 'com.mmjo.cantonica.wifi')
        rect = current_chooser['rect']
        assert rect['y'] + rect['height'] <= 912 - keyboard_height, (
            'Wi-Fi actions are covered by the on-screen keyboard', rect)
        capture('wifi-keyboard.png')
        keyboard.send_signal(signal.SIGUSR1)
        wait_for(lambda: not keyboard_state()[0], 'Keyboard surfaces remained after explicit hide')
        active_keyboards, maximum_keyboards, pressed_keys = keyboard_state()
        assert not active_keyboards
        assert maximum_keyboards == 1, ('Stacked keyboard surfaces', maximum_keyboards)
        assert not pressed_keys, ('Virtual keys left pressed after typing', pressed_keys)
        # A second manual invocation must present the same GTK window.
        subprocess.run([shlex.split(paths['wifi'])[0]], env=env, check=True, timeout=10)
        time.sleep(.5)
        choosers = [n for n in nodes(tree()) if n.get('app_id') == 'com.mmjo.cantonica.wifi']
        assert len(choosers) == 1 and choosers[0]['id'] == chooser['id'], 'Duplicate Wi-Fi window'
        rotation_cases = [('left-up', '270', 912, 1368),
                          ('bottom-up', '180', 1368, 912),
                          ('right-up', '90', 912, 1368),
                          ('normal', 'normal', 1368, 912)]
        for orientation, transform, width, height in rotation_cases:
            subprocess.run([paths['rotation'], 'apply', orientation, '--output', 'HEADLESS-1'],
                           env=env, check=True, timeout=15)
            wait_for(lambda: any(o['name'] == 'HEADLESS-1' and o['transform'] == transform
                                 and o['rect']['width'] == width and o['rect']['height'] == height
                                 for o in ipc('-t', 'get_outputs')),
                     'Output did not adopt rotation: ' + orientation)
            keyboard.send_signal(signal.SIGUSR2)
            time.sleep(.5)
            current = next(n for n in nodes(tree()) if n.get('id') == chooser['id'])['rect']
            assert current['x'] >= 0 and current['y'] >= 64, current
            assert current['x'] + current['width'] <= width, current
            assert current['y'] + current['height'] <= height - 300, current
            browser_rect = next(n for n in nodes(tree()) if 'wardrobe' in n.get('marks', []))['rect']
            assert browser_rect['height'] == height - 64 - 300, browser_rect
            assert keyboard.poll() is None and browser.poll() is None
            capture('rotation-' + orientation + '.png')
            keyboard.send_signal(signal.SIGUSR1)
            wait_for(lambda: not keyboard_state()[0], 'Rotation left an orphaned keyboard')
        assert keyboard_state()[1] == 1, 'Rotation stacked keyboard surfaces'
        assert ipc('[con_mark="wardrobe"] focus')[0]['success']
        print(json.dumps({
            'verified': ['native Wayland browser and wardrobe mark', 'device bar',
                         'automatic keyboard plus explicit show/hide', 'repeated automatic keyboard activation without stacking',
                         'iPhone-style letter/number/symbol keys, Shift, space, Backspace and Return',
                         'native floating Wi-Fi chooser',
                         'four display rotations with keyboard and Wi-Fi geometry',
                         'D-Bus single-window reopen', 'home focus'],
            'automatic_keyboard_activations': self_activations,
            'maximum_simultaneous_keyboard_surfaces': maximum_keyboards,
            'verified_printed_character_keys': verified_character_keys,
            'screenshots': [str(root / name) for name in
                            ('kiosk.png', 'wifi.png', 'wifi-keyboard.png', 'keyboard-letters.png',
                             'keyboard-numbers.png', 'keyboard-symbols.png')],
            'logs': str(root),
        }, indent=2))
    except Exception:
        if 'SWAYSOCK' in env:
            (root / 'failure-tree.json').write_text(json.dumps(tree(), indent=2))
            capture('failure.png')
        print('Failure diagnostics: ' + str(root), flush=True)
        raise
    finally:
        for proc in reversed(processes):
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGTERM)
        for proc in reversed(processes):
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
        for stream in streams:
            stream.close()


if __name__ == '__main__':
    main()
