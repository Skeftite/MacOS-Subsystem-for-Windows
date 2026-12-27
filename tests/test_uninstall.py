import unittest
from unittest import mock

from mswlib import uninstall
from mswlib.config import MswError

EXPORT = r'''Windows Registry Editor Version 5.00

[HKEY_LOCAL_MACHINE\Software\Microsoft\Windows\CurrentVersion\Uninstall]

[HKEY_LOCAL_MACHINE\Software\Microsoft\Windows\CurrentVersion\Uninstall\{8CA6D857-4552-410F-9CC7-3D744EB368DB}]
"DisplayName"="Blender"
"DisplayVersion"="3.6.23"
"InstallLocation"="C:\\Program Files\\Blender Foundation\\Blender 3.6\\"
"WindowsInstaller"=dword:00000001

[HKEY_LOCAL_MACHINE\Software\Microsoft\Windows\CurrentVersion\Uninstall\{E817FF75-88B1-49B4-B960-9FB0627FDCC2}]
"DisplayName"="Blender"
"DisplayVersion"="5.3.0"
"InstallLocation"="C:\\Program Files\\Blender Foundation\\Blender 5.3\\"
"WindowsInstaller"=dword:00000001

[HKEY_LOCAL_MACHINE\Software\Microsoft\Windows\CurrentVersion\Uninstall\Chat]
"DisplayName"="Chat"
"UninstallString"="\"C:\\Apps\\Chat\\Uninstall Chat.exe\" /user"

[HKEY_LOCAL_MACHINE\Software\Microsoft\Windows\CurrentVersion\Uninstall\Part]
"DisplayName"="Hidden part"
"SystemComponent"=dword:00000001
'''


class UninstallTests(unittest.TestCase):
    def setUp(self):
        self.programs = uninstall.parse(EXPORT)

    def test_reads_programs(self):
        self.assertEqual([p["DisplayName"] for p in self.programs],
                         ["Blender", "Blender", "Chat"])

    def test_shortcut_picks_the_right_version(self):
        for version in ("3.6", "5.3"):
            target = "C:\\Program Files\\Blender Foundation\\Blender %s\\b.exe"
            for encoding in ("cp1252", "utf-16-le"):
                link = b"x" + (target % version).encode(encoding)
                found = uninstall.find("Blender", self.programs, link)
                self.assertTrue(found["DisplayVersion"].startswith(version))

    def test_finds_by_name_only_when_clear(self):
        found = uninstall.find("blender 5.3", self.programs)
        self.assertEqual(found["DisplayVersion"], "5.3.0")
        self.assertIsNone(uninstall.find("Blender", self.programs))
        self.assertIsNone(uninstall.find("Chatter", self.programs))

    def test_uses_the_uninstallers_folder(self):
        found = uninstall.find("Talk", self.programs, b"C:\\Apps\\Chat\\c.exe")
        self.assertEqual(found["DisplayName"], "Chat")
        self.assertIsNone(uninstall.folder(
            {"key": "x", "InstallLocation": "C:\\Program Files (x86)\\"}))

    def test_splits_commands(self):
        self.assertEqual(uninstall.split('"C:\\A B\\u.exe" /S /D="x y"'),
                         ["C:\\A B\\u.exe", "/S", "/D=x y"])
        self.assertEqual(uninstall.split("C:\\A B\\u.exe /S"),
                         ["C:\\A B\\u.exe", "/S"])

    def run_uninstall(self, name, answer):
        with mock.patch.object(uninstall, "programs",
                               return_value=self.programs), \
                mock.patch("builtins.input", return_value=answer), \
                mock.patch("builtins.print"), \
                mock.patch.object(uninstall.wine, "tool", return_value="wine"), \
                mock.patch.object(uninstall.subprocess, "call",
                                  return_value=0) as call:
            try:
                uninstall.uninstall(name)
            finally:
                self.calls = [c.args[0] for c in call.call_args_list]

    def test_runs_the_uninstaller_after_a_yes(self):
        self.run_uninstall("Blender 3.6", "y")
        self.assertEqual(self.calls, [[
            "wine", "msiexec", "/x",
            "{8CA6D857-4552-410F-9CC7-3D744EB368DB}", "/qn"]])
        self.run_uninstall("Chat", "y")
        self.assertEqual(self.calls, [[
            "wine", "C:\\Apps\\Chat\\Uninstall Chat.exe", "/user"]])

    def test_does_nothing_without_a_yes_or_a_match(self):
        for name, answer in (("Chat", "n"), ("Blender", "y")):
            with self.assertRaises(MswError):
                self.run_uninstall(name, answer)
            self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()
