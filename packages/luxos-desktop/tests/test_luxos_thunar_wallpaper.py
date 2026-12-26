#!/usr/bin/env python3
"""LuxOS - "Set as wallpaper" of Thunar (files/src/luxos-thunar-wallpaper.c).

    python3 -m unittest packages/luxos-desktop/tests/test_luxos_thunar_wallpaper.py -v

Loads all plugins of Thunar and ours through libthunarx, without a screen. luxos-appearance is a fake in PATH.
"""
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest

SOURCE = Path(__file__).resolve().parent.parent / "files/src/luxos-thunar-wallpaper.c"
HOST = r'''
#include <string.h>
#include <thunarx/thunarx.h>
/* host PATH MIME [PATH MIME..] - opens the menu of the files like Thunar and chooses the wallpaper entry */
typedef struct { GObject parent; char *path, *mime; } File;
typedef struct { GObjectClass parent; } FileClass;
static GFile *location(ThunarxFileInfo *info) { return g_file_new_for_path(((File *)info)->path); }
static gboolean has_mime(ThunarxFileInfo *info, const char *mime) { return !strcmp(((File *)info)->mime, mime); }
static char *get_mime(ThunarxFileInfo *info) { return g_strdup(((File *)info)->mime); }
static char *scheme(ThunarxFileInfo *info) { return g_strdup("file"); }
static void file_info_init(ThunarxFileInfoIface *iface)
{
    iface->get_location = location;
    iface->has_mime_type = has_mime;
    iface->get_mime_type = get_mime;
    iface->get_uri_scheme = scheme;
}
G_DEFINE_TYPE_WITH_CODE(File, file, G_TYPE_OBJECT, G_IMPLEMENT_INTERFACE(THUNARX_TYPE_FILE_INFO, file_info_init))
static void file_init(File *file) {}
static void file_class_init(FileClass *klass) {}

int main(int argc, char **argv)
{
    GList *files = NULL, *provider, *item;

    for (int i = 1; i < argc; i += 2) {
        File *file = g_object_new(file_get_type(), NULL);
        file->path = argv[i];
        file->mime = argv[i + 1];
        files = g_list_append(files, file);
    }
    provider = thunarx_provider_factory_list_providers(thunarx_provider_factory_get_default(), THUNARX_TYPE_MENU_PROVIDER);
    for (; provider; provider = provider->next) {
        if (strcmp(G_OBJECT_TYPE_NAME(provider->data), "TwpProvider"))
            continue;
        item = THUNARX_MENU_PROVIDER_GET_IFACE(provider->data)->get_file_menu_items(provider->data, NULL, files);
        for (; item; item = item->next) {
            thunarx_menu_item_activate(item->data);
            puts("entry");
        }
    }
    return 0;
}
'''


class ThunarWallpaper(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name)
        self.plugins = self.tmp / "thunarx-3"
        shutil.copytree("/usr/lib/thunarx-3", self.plugins)
        plugin = self.plugins / "luxos-wallpaper.so"
        flags = subprocess.check_output(["pkg-config", "--cflags", "--libs", "thunarx-3"], text=True).split()
        subprocess.run(["gcc", "-shared", "-fPIC", "-o", plugin, SOURCE, *flags], check=True)
        subprocess.run(["gcc", "-w", "-x", "c", "-", "-o", self.tmp / "host", *flags], input=HOST, text=True, check=True)
        self.calls = self.tmp / "calls"
        fake = self.tmp / "luxos-appearance"
        fake.write_text(f'#!/bin/sh\nprintf "%s|" "$@" >"{self.calls}"\n')
        fake.chmod(0o755)

    def menu(self, *files):
        env = {"PATH": f"{self.tmp}:/usr/bin", "HOME": str(self.tmp), "LANG": "C", "XDG_CURRENT_DESKTOP": "LuxOS"}
        folder = ["bwrap", "--dev-bind", "/", "/", "--bind", str(self.plugins), "/usr/lib/thunarx-3"]
        run = subprocess.run([*folder, self.tmp / "host", *files], env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(run.returncode, 0, run.stderr)
        return run.stdout.split()

    def test_picture_is_set_by_luxos(self):
        """The entry of Thunar calls luxos-appearance."""
        self.assertEqual(self.menu("/home/me/Mom's pic.jpg", "image/jpeg"), ["entry"])
        time.sleep(0.5)
        self.assertEqual(self.calls.read_text(), "wallpaper|/home/me/Mom's pic.jpg|")

    def test_video_is_a_wallpaper_too(self):
        self.assertEqual(self.menu("/home/me/snow.mp4", "video/mp4"), ["entry"])

    def test_no_entry_for_other_files(self):
        self.assertEqual(self.menu("/home/me/text.txt", "text/plain"), [])
        self.assertEqual(self.menu("/a.png", "image/png", "/b.png", "image/png"), [])


if __name__ == "__main__":
    unittest.main()
