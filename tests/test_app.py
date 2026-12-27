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
