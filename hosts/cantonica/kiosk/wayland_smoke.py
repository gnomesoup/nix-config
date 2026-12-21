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

    def launch(name, command):
        stream = (root / f'{name}.log').open('w')
        streams.append(stream)
        proc = subprocess.Popen(command, env=env, stdout=stream,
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

    try:
        sway = launch('sway', [paths['sway'] + '/bin/sway', '-c', str(config)])
        wait_for(lambda: list(runtime.glob('sway-ipc.*.sock')) or sway.poll() is not None,
                 'Sway did not start')
        if sway.poll() is not None:
            raise RuntimeError('Sway exited: ' + (root / 'sway.log').read_text())
        env['SWAYSOCK'] = str(next(runtime.glob('sway-ipc.*.sock')))
        env['WAYLAND_DISPLAY'] = next(p.name for p in runtime.glob('wayland-*')
                                       if not p.name.endswith('.lock'))
        subprocess.run([paths['dbus'] + '/bin/dbus-update-activation-environment',
                        'XDG_RUNTIME_DIR', 'WAYLAND_DISPLAY', 'XDG_CURRENT_DESKTOP',
                        'XDG_DATA_HOME', 'XDG_CONFIG_HOME', 'XDG_CACHE_HOME'], env=env, check=True)
        browser = launch('browser', [paths['browser']])
        bar = launch('bar', shlex.split(paths['bar']))
        keyboard = launch('keyboard', shlex.split(paths['keyboard']))
        wifi = launch('wifi', shlex.split(paths['wifi']))
        wait_for(lambda: any('wardrobe' in n.get('marks', []) for n in nodes(tree())),
                 'Chromium did not receive the wardrobe mark')
        time.sleep(2)
        for name, proc in [('browser', browser), ('bar', bar), ('keyboard', keyboard), ('wifi', wifi)]:
            if proc.poll() is not None:
                raise RuntimeError(name + ' exited: ' + (root / f'{name}.log').read_text())
        wardrobe = next(n for n in nodes(tree()) if 'wardrobe' in n.get('marks', []))
        other_page = root / 'other.html'
        other_page.write_text('<!doctype html><title>Unrelated kiosk test</title>Other app')
        other = launch('other-browser', [paths['chromium'] + '/bin/chromium',
                       '--ozone-platform=wayland', '--no-first-run',
                       '--no-default-browser-check',
                       '--user-data-dir=' + str(root / 'other-browser-profile'),
                       '--app=' + other_page.as_uri()])
        wait_for(lambda: any(n.get('name') == 'Unrelated kiosk test' for n in nodes(tree())),
                 'Second browser app did not open')
        assert next(n for n in nodes(tree()) if 'wardrobe' in n.get('marks', []))['id'] == wardrobe['id'], (
            'Unrelated Chromium app stole the Home destination')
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
        # A second manual invocation must present the same GTK window.
        subprocess.run([shlex.split(paths['wifi'])[0]], env=env, check=True, timeout=10)
        time.sleep(.5)
        choosers = [n for n in nodes(tree()) if n.get('app_id') == 'com.mmjo.cantonica.wifi']
        assert len(choosers) == 1 and choosers[0]['id'] == chooser['id'], 'Duplicate Wi-Fi window'
        assert ipc('[con_mark="wardrobe"] focus')[0]['success']
        print(json.dumps({
            'verified': ['native Wayland browser and wardrobe mark', 'device bar',
                         'hidden keyboard plus show/hide', 'native floating Wi-Fi chooser',
                         'D-Bus single-window reopen', 'home focus'],
            'screenshots': [str(root / name) for name in
                            ('kiosk.png', 'wifi.png', 'wifi-keyboard.png')],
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
