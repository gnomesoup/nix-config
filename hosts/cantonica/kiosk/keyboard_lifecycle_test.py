"""Compile actual keyboard lifecycle functions against reentrant Wayland stubs."""
import itertools
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
import unittest


STUBS = r'''
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
struct wl_output;
static void *compositor, *layer_shell, *layer_surface;
static void *wfs_mgr, *viewporter, *wfs_draw_surf, *draw_surf_viewport;
static int surface_listener, wp_fractional_scale_listener, layer_surface_listener;
static int layer, anchor, dock_mode, height = 300;
static const char *namespace = "wvkbd";
static struct { void *surf, *frame_cb; bool attached; } draw_surf, popup_draw_surf;
static void *popup_xdg_popup, *popup_xdg_surface;
static struct { int w, last_press_offset; bool exclusive; } keyboard = {1368, 0, true};
static bool hidden = true, showing, hide_pending, restart_pending;
static bool layer_surface_configured;
static unsigned created, destroyed;
static const char *pending_requests = "SS";
#define DOCK_LEFT 1
#define DOCK_RIGHT 2
#define ZWLR_LAYER_SURFACE_V1_ANCHOR_BOTTOM 1
#define ZWLR_LAYER_SURFACE_V1_ANCHOR_LEFT 2
#define ZWLR_LAYER_SURFACE_V1_ANCHOR_RIGHT 4
#define wl_compositor_create_surface(...) ((void *)(uintptr_t)(++created))
#define wl_surface_add_listener(...) ((void)0)
#define wp_fractional_scale_manager_v1_get_fractional_scale(...) ((void *)0)
#define wp_fractional_scale_v1_add_listener(...) ((void)0)
#define wp_viewporter_get_viewport(...) ((void *)0)
#define zwlr_layer_shell_v1_get_layer_surface(...) draw_surf.surf
#define zwlr_layer_surface_v1_set_size(...) ((void)0)
#define zwlr_layer_surface_v1_set_anchor(...) ((void)0)
#define zwlr_layer_surface_v1_set_exclusive_zone(...) ((void)0)
#define zwlr_layer_surface_v1_set_keyboard_interactivity(...) ((void)0)
#define zwlr_layer_surface_v1_add_listener(...) ((void)0)
#define wl_surface_commit(...) ((void)0)
#define wp_fractional_scale_v1_destroy(...) ((void)0)
#define wp_viewport_destroy(...) ((void)0)
#define xdg_popup_destroy(...) ((void)0)
#define xdg_surface_destroy(...) ((void)0)
#define wl_surface_destroy(...) ((void)0)
#define wl_callback_destroy(...) ((void)0)
#define zwlr_layer_surface_v1_destroy(...) (++destroyed)
#define kbd_unpress_key(...) ((void)0)
#define monotime() 0
static void show(void);
static void hide(void);
static void redimension_keyboard(void) {}
static void refresh_available_dimension(void) {
    /* Dispatch ordered visibility requests once, including during a restart. */
    const char *requests = pending_requests;
    pending_requests = "";
    for (; *requests; ++requests) {
        if (*requests == 'S') show();
        if (*requests == 'H') hide();
        /* Inject only the flag: this does not exercise the configure callback. */
        if (*requests == 'R') restart_pending = true;
    }
}
'''

EXERCISE = r'''
int main(void) {
    for (unsigned cycle = 0; cycle < 20; ++cycle) {
        hidden = true;
        pending_requests = "SS";
        unsigned before = created;
        show();
        for (unsigned repeat = 0; repeat < 10; ++repeat) show();
        if (created != before + 1) {
            fprintf(stderr, "activation created %u keyboards; expected exactly one\n",
                    created - before);
            return 1;
        }
        hide();
        if (layer_surface || destroyed != created) return 2;
    }
    return 0;
}
'''


DEFERRED_HIDE = r'''
int main(void) {
    pending_requests = "H";
    show();
    if (layer_surface || created != 1 || destroyed != 1) {
        fprintf(stderr, "deactivation during construction was lost\n");
        return 1;
    }
    return 0;
}
'''


class KeyboardLifecycleTests(unittest.TestCase):
    def test_deactivate_then_activate_during_construction_keeps_one_keyboard(self):
        self.run_visibility_requests('HS', created=1, live=1)

    def test_activate_then_deactivate_during_construction_leaves_hidden(self):
        self.run_visibility_requests('SH', created=1, live=0)

    def test_multiple_visibility_requests_obey_last_request(self):
        for length in range(1, 6):
            for events in itertools.product('SH', repeat=length):
                requests = ''.join(events)
                with self.subTest(requests=requests):
                    self.run_visibility_requests(
                        requests, created=1, live=int(requests[-1] == 'S'))

    def test_pending_restart_recreates_exactly_once(self):
        # R injects restart_pending; the configure callback itself is not tested.
        for requests in ('R', 'RR', 'RS', 'SR', 'RHS', 'HRS', 'HSR', 'RHSHS'):
            with self.subTest(requests=requests):
                self.run_visibility_requests(requests, created=2, live=1)

    def test_latest_hide_takes_priority_over_pending_restart(self):
        for requests in ('RH', 'HR', 'RSH', 'SHR', 'RHRH', 'RHSRH'):
            with self.subTest(requests=requests):
                self.run_visibility_requests(requests, created=1, live=0)

    def run_visibility_requests(self, requests, *, created, live):
        self.run_fixture(r'''
int main(void) {
    pending_requests = "REQUESTS";
    show();
    if (created != CREATED || created - destroyed != LIVE ||
        !!layer_surface != LIVE || showing || hide_pending || restart_pending) {
        fprintf(stderr, "requests REQUESTS: created=%u destroyed=%u live=%u "
                "surface=%d showing=%d hide_pending=%d restart_pending=%d\n",
                created, destroyed, created - destroyed, !!layer_surface,
                showing, hide_pending, restart_pending);
        return 1;
    }
    hide();
    if (layer_surface || created != destroyed || !hidden) return 2;
    return 0;
}
'''.replace('REQUESTS', requests).replace('CREATED', str(created))
            .replace('LIVE', str(live)))

    def test_reentrant_activation_creates_exactly_one_keyboard(self):
        self.run_fixture(EXERCISE)

    def test_deactivation_during_construction_hides_the_keyboard(self):
        self.run_fixture(DEFERRED_HIDE)

    def run_fixture(self, exercise):
        source = Path(os.environ['WVKBD_SOURCE']).read_text()
        functions = []
        for name in ('show', 'hide'):
            match = re.search(r'^void\s+' + name + r'\(\)\s*\{.*?^\}', source, re.M | re.S)
            if match is None:
                self.fail('Could not locate actual upstream ' + name + '()')
            functions.append(match.group())
        with tempfile.TemporaryDirectory(dir=os.environ['TMPDIR']) as tmp:
            root = Path(tmp)
            fixture = root / 'show.c'
            fixture.write_text(STUBS + '\n' + '\n'.join(functions) + '\n' + exercise)
            subprocess.run([*shlex.split(os.environ.get('CC', 'cc')), '-std=c99',
                            str(fixture), '-o', str(root / 'show')], check=True,
                           capture_output=True, text=True)
            result = subprocess.run([str(root / 'show')], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()
