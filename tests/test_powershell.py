import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from mswlib import cli, powershell, wine
from mswlib.config import MswError

PROGRAM = b"MZ" + b"pwsh.dll".ljust(1024, b"\0") + b"end"


class PowerShellTests(unittest.TestCase):
    def test_installs_it_under_both_names(self):
        with tempfile.TemporaryDirectory() as d:
            archive, drive = Path(d) / "ps.zip", Path(d) / "drive_c"
            with zipfile.ZipFile(str(archive), "w") as z:
                z.writestr("pwsh.exe", PROGRAM)
                z.writestr("pwsh.dll", b"code")
                z.writestr("Modules/a/a.psd1", b"module")
            v1 = drive / "windows/system32/WindowsPowerShell/v1.0"
            v1.mkdir(parents=True)
            (v1 / "powershell.exe").write_bytes(b"stand-in")
            powershell.install(archive, drive)
            folder = drive / powershell.FOLDER
            self.assertEqual((folder / "Modules/a/a.psd1").read_bytes(),
                             b"module")
            self.assertEqual((folder / "pwsh.exe").read_bytes(), PROGRAM)
            for path in (v1 / "powershell.exe",
                         drive / "windows/system32/pwsh.exe"):
                data = path.read_bytes()
                self.assertEqual(len(data), len(PROGRAM))
                target = data[2:1026].rstrip(b"\0").decode()
                found = path.parent / target.replace("\\", "/")
                self.assertEqual(found.read_bytes(), b"code")
            self.assertFalse((drive / "windows/syswow64").exists())

    def test_refuses_an_unknown_program(self):
        with self.assertRaises(MswError):
            powershell.launcher(b"MZ", "x")

    def test_declining_downloads_nothing(self):
        with mock.patch("builtins.input", return_value=""), \
                mock.patch("builtins.print"), \
                mock.patch.object(powershell.wine, "tool"), \
                mock.patch.object(powershell.subprocess, "call") as call:
            self.assertEqual(cli.main(["--powershell"]), 1)
            call.assert_not_called()

    def test_recognises_commands_that_start_it(self):
        for command in (["powershell", "-File", "x"], ["cmd", "/c", "pwsh"],
                        ["cmd", "/c", "PowerShell.exe -c 1 | findstr 1"],
                        ["C:\\a\\pwsh.exe"],
                        ["cmd", "/c", '"C:\\a b\\pwsh.exe" -c 1']):
            self.assertTrue(wine.starts_powershell(command), command)
        for command in (["cmd"], ["cmd", "/c", "dir"], ["cmd", "/c"],
                        ["cmd", "/c", "echo powershell"]):
            self.assertFalse(wine.starts_powershell(command), command)

    def test_runs_scripts(self):
        with tempfile.TemporaryDirectory() as d:
            script = Path(d) / "a.ps1"
            script.write_text("1")
            self.assertEqual(wine.windows_command([str(script), "x"]),
                             ["powershell", "-File",
                              wine.windows_path(str(script)), "x"])

    def test_says_when_it_is_missing(self):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(wine, "prefix", return_value=Path(d)), \
                mock.patch.object(wine, "ensure_prefix"), \
                self.assertRaisesRegex(MswError, "msw --powershell"):
            wine.run(["powershell"])

    def test_finds_it_later_in_a_command(self):
        with mock.patch.object(wine, "ensure_prefix"), \
                mock.patch.object(wine, "tool", return_value="wine"), \
                mock.patch.object(wine.subprocess, "call") as plain, \
                mock.patch.object(wine, "run_with_console") as console:
            wine.run(["ver & powershell -File a.ps1"])
            self.assertEqual((plain.call_count, console.call_count), (0, 1))
            wine.run(["dir"])
            self.assertEqual((plain.call_count, console.call_count), (1, 1))

    def test_gives_it_a_console_when_there_is_none(self):
        with mock.patch.object(wine.os, "isatty", return_value=False), \
                mock.patch.object(wine.subprocess, "call",
                                  return_value=3) as call:
            self.assertEqual(wine.run_with_console(["wine", "pwsh"]), 3)
            self.assertIn("stdin", call.call_args[1])
            with self.assertRaises(MswError):
                wine.run_with_console(["wine", "pwsh", "-Command", "-"])


if __name__ == "__main__":
    unittest.main()
