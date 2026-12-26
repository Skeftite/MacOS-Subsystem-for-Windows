import hashlib
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mswlib import config, wine  # noqa: E402
from mswlib.config import MswError  # noqa: E402


class CommandTests(unittest.TestCase):
    def test_picks_how_to_run_each_kind_of_file(self):
        with tempfile.TemporaryDirectory() as d:
            for name, start in [("a.EXE", []), ("b.msi", ["msiexec", "/i"]),
                                ("c.bat", ["cmd", "/c"])]:
                path = os.path.join(d, name)
                open(path, "w").close()
                self.assertEqual(wine.windows_command([path, "x y"]),
                                 start + [path, "x y"])

    def test_commands_and_missing_files(self):
        self.assertEqual(wine.windows_command([]), ["cmd"])
        self.assertEqual(wine.windows_command(["dir"]), ["cmd", "/c", "dir"])
        self.assertEqual(wine.windows_command(["notepad"], exact=True),
                         ["notepad"])
        with self.assertRaises(MswError):
            wine.windows_command(["./nope.exe"])


class EngineTests(unittest.TestCase):
    def test_installs_only_a_verified_download(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            bin_dir = root / "src" / "Wine.app/Contents/Resources/wine/bin"
            bin_dir.mkdir(parents=True)
            (bin_dir / "wine").write_text("fake")
            archive = root / "wine.tar.xz"
            subprocess.run(["/usr/bin/tar", "-cJf", str(archive), "-C",
                            str(root / "src"), "Wine.app"], check=True)
            home = root / "home"
            home.mkdir()
            with mock.patch.object(config, "HOME", home):
                with self.assertRaises(MswError):
                    wine.unpack(archive, "0" * 64)
                self.assertIsNone(wine.find_tool("wine"))
                wine.unpack(archive, hashlib.sha256(
                    archive.read_bytes()).hexdigest())
                self.assertTrue(wine.find_tool("wine").endswith("bin/wine"))
                self.assertEqual(sorted(os.listdir(str(home))), ["engine"])

    def test_patches_only_the_adapter_check(self):
        check = b"\xff\x50\x48\x85\xc0\x89\xc3\x0f\x88\xcd\x00\x00\x00"
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "d3d10core.dll"
            path.write_bytes(b"ab" + check + b"cd")
            wine.patch_d3d10core(path)
            self.assertEqual(path.read_bytes(),
                             b"ab" + check[:7] + b"\x90" * 6 + b"cd")


if __name__ == "__main__":
    unittest.main()
