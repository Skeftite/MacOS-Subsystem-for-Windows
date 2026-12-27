import json
import plistlib
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


@unittest.skipUnless(shutil.which("swiftc"), "needs the Xcode tools")
class AppTests(unittest.TestCase):
    def check(self, source, test):
        with tempfile.TemporaryDirectory() as tmp:
            program = Path(tmp) / "test"
            subprocess.run(["swiftc", "-parse-as-library",
                            str(ROOT / "app" / source),
                            str(ROOT / "tests" / test),
                            "-o", str(program)], check=True)
            done = subprocess.run([str(program)], stdout=subprocess.PIPE,
                                  universal_newlines=True)
            self.assertEqual(done.returncode, 0, done.stdout)

    def test_screen(self):
        self.check("Screen.swift", "screen_test.swift")

    def test_files(self):
        self.check("WindowsFiles.swift", "files_test.swift")

    def test_icons(self):
        self.check("WindowsIcon.swift", "icon_test.swift")

    def test_everything_is_translated(self):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["swiftc", "-parse-as-library", "-emit-module",
                            "-emit-module-path", tmp + "/MSW.swiftmodule",
                            "-module-name", "MSW", "-emit-localized-strings",
                            "-emit-localized-strings-path", tmp] +
                           [str(p) for p in (ROOT / "app").glob("*.swift")],
                           check=True)
            used = {string["key"] for data in Path(tmp).glob("*.stringsdata")
                    for table in json.loads(data.read_text())["tables"].values()
                    for string in table}
        # Only names, punctuation and values: the same in every language.
        used -= {"", "MSW", "Bottle", "Terminal", "File Explorer", "…",
                 "%@…", "%@: %@"}
        done = subprocess.run(
            ["plutil", "-convert", "xml1", "-o", "-",
             str(ROOT / "app" / "vi.lproj" / "Localizable.strings")],
            stdout=subprocess.PIPE, check=True)
        self.assertIn("Cancel", used)
        self.assertEqual(used, set(plistlib.loads(done.stdout)))
