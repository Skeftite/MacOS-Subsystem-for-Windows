import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


@unittest.skipUnless(shutil.which("swiftc"), "needs the Xcode tools")
class TerminalTests(unittest.TestCase):
    def test_screen(self):
        with tempfile.TemporaryDirectory() as tmp:
            program = Path(tmp) / "screen_test"
            subprocess.run(["swiftc", "-parse-as-library",
                            str(ROOT / "app" / "Screen.swift"),
                            str(ROOT / "tests" / "screen_test.swift"),
                            "-o", str(program)], check=True)
            done = subprocess.run([str(program)], stdout=subprocess.PIPE,
                                  universal_newlines=True)
            self.assertEqual(done.returncode, 0, done.stdout)
