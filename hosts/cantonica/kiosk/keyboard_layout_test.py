"""Validate installed layout/config headers through upstream keyboard.h."""
import json
import os
from pathlib import Path
import shlex
import string
import subprocess
import tempfile
import unittest


DUMP = r'''
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <linux/input-event-codes.h>
#define LAYOUT "layout.mobintl.h"
#include "keyboard.h"
#include "config.mobintl.h"
static void dump(const char *orientation, enum layout_id *sequence) {
    for (unsigned page = 0; sequence[page] != NumLayouts; ++page) {
        struct layout *l = &layouts[sequence[page]];
        printf("L\t%s\t%u\t%d\t%s\t%d\n", orientation, page, sequence[page], l->name, l->abc);
        unsigned row = 0;
        for (struct key *k = l->keys; k->type != Last; ++k) {
            if (k->type == EndRow) { ++row; continue; }
            printf("K\t%s\t%u\t%u\t%.2f\t%d\t%u\t%u\t%d\t%s\t%s\n",
                   orientation, page, row, k->width, k->type, k->code, k->code_mod,
                   k->layout ? (int)(k->layout - layouts) : -1, k->label, k->shift_label);
        }
    }
}
int main(void) {
#ifdef SHIFT_SPACE_IS_TAB
    puts("SHIFT_SPACE_IS_TAB\t1");
#else
    puts("SHIFT_SPACE_IS_TAB\t0");
#endif
    dump("portrait", layers);
    dump("landscape", landscape_layers);
    return 0;
}
'''


class KeyboardLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = Path(os.environ['WVKBD_DIRECTORY'])
        flags = shlex.split(subprocess.check_output(
            ['pkg-config', '--cflags', 'wayland-client', 'xkbcommon', 'pangocairo'],
            text=True))
        with tempfile.TemporaryDirectory(dir=os.environ['TMPDIR']) as tmp:
            root = Path(tmp)
            fixture = root / 'layout.c'
            fixture.write_text(DUMP)
            subprocess.run([*shlex.split(os.environ.get('CC', 'cc')), '-std=c99',
                            '-I', str(source), *flags, str(fixture), '-o', str(root / 'layout')],
                           check=True, capture_output=True, text=True)
            output = subprocess.check_output([str(root / 'layout')], text=True)
        cls.pages = {'portrait': [], 'landscape': []}
        for line in output.splitlines():
            fields = line.split('\t')
            if fields[0] == 'SHIFT_SPACE_IS_TAB':
                cls.shift_space_is_tab = bool(int(fields[1]))
            elif fields[0] == 'L':
                _, orientation, page, layout_id, name, abc = fields
                cls.pages[orientation].append({'id': int(layout_id), 'name': name,
                                               'abc': bool(int(abc)), 'rows': []})
            elif fields[0] == 'K':
                _, orientation, page, row, width, kind, code, modifier, target, label, shifted = fields
                rows = cls.pages[orientation][int(page)]['rows']
                while len(rows) <= int(row):
                    rows.append([])
                rows[int(row)].append({'width': float(width), 'kind': int(kind),
                                       'code': int(code), 'modifier': int(modifier),
                                       'target': int(target), 'label': label, 'shifted': shifted})
        if output_path := os.environ.get('WVKBD_LAYOUT_JSON'):
            Path(output_path).write_text(json.dumps(cls.pages, ensure_ascii=False) + '\n')

    def test_three_four_row_pages_in_both_orientations(self):
        for orientation, pages in self.pages.items():
            with self.subTest(orientation=orientation):
                self.assertEqual(len(pages), 3)
                self.assertEqual([p['abc'] for p in pages], [True, False, False])
                for page in pages:
                    self.assertEqual(len(page['rows']), 4)
                    for row in page['rows']:
                        self.assertAlmostEqual(sum(k['width'] for k in row), 10.0)

    def test_familiar_letters_and_no_desktop_control_keys(self):
        rows = self.pages['portrait'][0]['rows']
        self.assertEqual([''.join(k['label'] for k in row if k['kind'] != 0)
                          for row in rows[:2]], ['qwertyuiop', 'asdfghjkl'])
        labels = {k['label'] for pages in self.pages.values() for page in pages
                  for row in page['rows'] for k in row}
        self.assertTrue({'⇧', '⌫', '123', 'ABC', '#+=', 'space', 'return'} <= labels)
        self.assertFalse(labels & {'Esc', 'Ctr', 'Ctrl', 'Cmp', 'Tab', '↑', '↓', '←', '→'})
        self.assertFalse(self.shift_space_is_tab)

    def test_explicit_navigation_and_password_character_coverage(self):
        pages = self.pages['portrait']
        self.assertEqual(len(pages), 3)
        def keys(page):
            return [k for row in page['rows'] for k in row]
        def target(page, label):
            return next(k['target'] for k in keys(page) if k['label'] == label)
        self.assertEqual(target(pages[0], '123'), pages[1]['id'])
        self.assertEqual(target(pages[1], '#+='), pages[2]['id'])
        self.assertEqual(target(pages[2], '123'), pages[1]['id'])
        self.assertEqual(target(pages[1], 'ABC'), pages[0]['id'])
        self.assertEqual(target(pages[2], 'ABC'), pages[0]['id'])
        available = {' '}
        for page in pages:
            for key in keys(page):
                available.update(label for label in (key['label'], key['shifted']) if len(label) == 1)
                if key['kind'] == 3:
                    self.assertEqual(key['code'], ord(key['label']))
                    self.assertEqual(key['modifier'], ord(key['shifted']))
        self.assertFalse(set(string.ascii_letters + string.digits + string.punctuation + ' ') - available)


if __name__ == '__main__':
    unittest.main()
