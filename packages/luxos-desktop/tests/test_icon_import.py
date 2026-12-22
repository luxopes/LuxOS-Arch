#!/usr/bin/env python3
"""luxos-icon-import: icon and pointer sets from downloaded archives, also from hostile ones."""
import io
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest
import zipfile

TOOL = Path(__file__).resolve().parents[1] / "files/icon-import/luxos-icon-import"
INDEX = "[Icon Theme]\nName=Snow\nDirectories=48x48/apps\n"
POINTER_INDEX = "[Icon Theme]\nName=Arrow\n"


class IconImport(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.icons = self.tmp / "icons"
        self.archive = self.tmp / "set.tar.gz"

    def pack(self, files, links=()):
        with tarfile.open(self.archive, "w:gz") as tar:
            for name, content in files.items():
                info = tarfile.TarInfo(name)
                info.size = len(content)
                info.mode = 0o4755
                tar.addfile(info, io.BytesIO(content.encode()))
            for name, target, kind in links:
                info = tarfile.TarInfo(name)
                info.type = kind
                info.linkname = target
                tar.addfile(info)

    def run_tool(self, path=None):
        env = dict(os.environ, LUXOS_ICON_IMPORT_DIR=str(self.icons))
        result = subprocess.run([TOOL, path or self.archive], env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual([p.name for p in self.icons.glob(".import-*")], [], "no temporary folder stays")
        return result.returncode, result.stdout

    def installed(self):
        return sorted(str(p.relative_to(self.icons)) for p in self.icons.rglob("*") if not p.is_dir())

    def test_icons_and_pointer_in_one_archive(self):
        self.pack({"pack/Snow/index.theme": INDEX, "pack/Snow/48x48/apps/a.svg": "<svg/>",
                   "pack/Arrow/index.theme": POINTER_INDEX, "pack/Arrow/cursors/left_ptr": "x"})
        code, out = self.run_tool()
        self.assertEqual((code, sorted(out.splitlines())), (0, ["icons Snow", "pointer Arrow"]))
        self.assertEqual(self.installed(), ["Arrow/cursors/left_ptr", "Arrow/index.theme", "Snow/48x48/apps/a.svg", "Snow/index.theme"])

    def test_zip(self):
        path = self.tmp / "set.zip"
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("Snow/index.theme", INDEX)
            z.writestr("Snow/48x48/apps/a.png", "x")
        self.assertEqual(self.run_tool(path), (0, "icons Snow\n"))

    def test_only_pictures_stay_and_nothing_is_executable(self):
        self.pack({"Snow/index.theme": INDEX, "Snow/48x48/apps/a.svg": "<svg/>", "Snow/install.sh": "x",
                   "Snow/icon-theme.cache": "x", "Snow/x.desktop": "x"})
        self.assertEqual(self.run_tool()[0], 0)
        self.assertEqual(self.installed(), ["Snow/48x48/apps/a.svg", "Snow/index.theme"])
        self.assertEqual((self.icons / "Snow/48x48/apps/a.svg").stat().st_mode & 0o7777, 0o644)

    def test_links_stay_only_inside(self):
        secret = self.tmp / "secret"
        secret.write_text("secret")
        self.pack({"Snow/index.theme": INDEX, "Snow/48x48/apps/a.svg": "<svg/>"},
                  [("Snow/48x48/apps/b.svg", "a.svg", tarfile.SYMTYPE),
                   ("Snow/48x48/apps/up.svg", "../../../../../secret", tarfile.SYMTYPE),
                   ("Snow/48x48/apps/abs.svg", str(secret), tarfile.SYMTYPE)])
        self.assertEqual(self.run_tool()[0], 0)
        self.assertEqual(self.installed(), ["Snow/48x48/apps/a.svg", "Snow/48x48/apps/b.svg", "Snow/index.theme"])

    def test_files_cannot_be_written_outside(self):
        self.pack({"../evil.svg": "x", "/tmp/luxos-evil.svg": "x", "Snow/index.theme": INDEX})
        self.run_tool()
        self.assertFalse((self.icons / "evil.svg").exists() or (self.tmp / "evil.svg").exists())
        self.assertFalse(Path("/tmp/luxos-evil.svg").exists())

    def test_write_through_a_link_is_refused(self):
        target = self.tmp / "target"
        target.mkdir()
        with tarfile.open(self.archive, "w:gz") as tar:
            link = tarfile.TarInfo("Snow/out")
            link.type = tarfile.SYMTYPE
            link.linkname = str(target)
            tar.addfile(link)
            info = tarfile.TarInfo("Snow/out/evil.svg")
            info.size = 1
            tar.addfile(info, io.BytesIO(b"x"))
        self.run_tool()
        self.assertEqual(list(target.iterdir()), [])

    def test_existing_and_reserved_names(self):
        (self.icons / "Snow").mkdir(parents=True)
        self.pack({"Snow/index.theme": INDEX, "hicolor/index.theme": INDEX})
        self.assertEqual(self.run_tool()[0], 4)
        self.assertEqual(self.installed(), [])

    def test_no_set_and_broken_archive(self):
        self.pack({"readme/a.txt": "x"})
        self.assertEqual(self.run_tool()[0], 3)
        self.archive.write_text("not an archive")
        self.assertEqual(self.run_tool()[0], 1)

    def test_too_large(self):
        with open(self.archive, "wb") as f:
            info = tarfile.TarInfo("Snow/big.svg")
            info.size = 2 * 1024 ** 3
            f.write(info.tobuf())
            f.truncate(512 + info.size + 1024)   # sparse, takes no space
        self.assertEqual(self.run_tool()[0], 5)


if __name__ == "__main__":
    unittest.main()
