import hashlib
import lzma
import os
import struct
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

    def test_wineserver_patch(self):
        call = bytes.fromhex("bf01000000beffffffffba03000000b901000000e8")
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "wineserver"
            path.write_bytes(b"ab" + call + b"cd")
            with mock.patch.object(wine.subprocess, "run"):
                wine.patch_wineserver(path)
            self.assertEqual(path.read_bytes(),
                             b"ab" + call.replace(b"\x03", b"\x01") + b"cd")
            path.write_bytes(call * 2)  # ambiguous: leave it alone
            wine.patch_wineserver(path)
            self.assertEqual(path.read_bytes(), call * 2)
            self.assertEqual(os.listdir(d), ["wineserver"])

    def test_electron_apps_draw_in_their_own_process(self):
        with tempfile.TemporaryDirectory() as d:
            app = os.path.join(d, "App.exe")
            open(app, "w").close()
            self.assertEqual(wine.windows_command([app, "x"]), [app, "x"])
            open(os.path.join(d, "chrome_100_percent.pak"), "w").close()
            self.assertEqual(wine.windows_command([app, "x"]),
                             [app, "--in-process-gpu", "x"])
            self.assertEqual(wine.windows_command([app, "--type=gpu-process"]),
                             [app, "--type=gpu-process"])

    def test_dll_patch_needs_every_byte_to_match(self):
        patches = [(1, "aabb", "0102"), (4, "cc", "03")]
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "rpcrt4.dll"
            path.write_bytes(b"\0\xaa\xbb\0\xcc")
            wine.patch_dll(path, patches)
            self.assertEqual(path.read_bytes(), b"\0\1\2\0\3")
            path.write_bytes(b"\0\xaa\xbb\0\xdd")
            wine.patch_dll(path, patches)
            self.assertEqual(path.read_bytes(), b"\0\xaa\xbb\0\xdd")
        for table in (wine.RPCRT4_PATCHES, wine.WINHTTP_PATCHES,
                      wine.KERNELBASE_PATCHES, wine.CLIPBOARD_PATCHES,
                      wine.FREEZE_PATCHES, wine.CONSOLE_PATCHES,
                      wine.ARM64_PATCHES):
            for patches in table.values():
                for _, old, new in patches:
                    self.assertEqual(len(old), len(new))
        for _, old, new in wine.MAC_APP_PATCHES:
            self.assertEqual(len(old), len(new))

    def test_patches_of_one_file_do_not_overlap(self):
        # Each table is applied only if all its original bytes are there.
        spans = sorted((offset, offset + len(old) // 2)
                       for patches in (
                           wine.CLIPBOARD_PATCHES["winemac.so"],
                           wine.FREEZE_PATCHES["winemac.so"],
                           wine.MAC_APP_PATCHES)
                       for offset, old, _ in patches)
        for (_, end), (start, _) in zip(spans, spans[1:]):
            self.assertLessEqual(end, start)

    def test_signs_patched_mac_libraries(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "win32u.so"
            path.write_bytes(b"\x01\x02\x03")
            path.chmod(0o755)
            with mock.patch.object(wine.subprocess, "run") as run:
                wine.patch_dll(path, [(1, "02", "09")])
                wine.patch_dll(path, [(1, "02", "09")])  # already done
            self.assertEqual(run.call_count, 1)
            self.assertEqual(run.call_args[0][0][0], "/usr/bin/codesign")
            self.assertEqual(path.read_bytes(), b"\x01\x09\x03")
            self.assertTrue(os.access(str(path), os.X_OK))
            # A library that cannot be signed must not replace the working one.
            with mock.patch.object(
                    wine.subprocess, "run",
                    side_effect=subprocess.CalledProcessError(1, "codesign")):
                with self.assertRaises(subprocess.CalledProcessError):
                    wine.patch_dll(path, [(1, "09", "05")])
            self.assertEqual(path.read_bytes(), b"\x01\x09\x03")
            self.assertEqual(len(list(Path(d).iterdir())), 1)

    def test_mac_app_addon_is_built_once_and_is_optional(self):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(wine, "patch_dll") as patch:
            libs = Path(d)
            wine.patch_mac_app(libs)            # no Mac driver
            self.assertEqual(list(libs.iterdir()), [])
            (libs / "winemac.so").write_bytes(b"")
            with mock.patch.object(wine.subprocess, "run",
                                   side_effect=OSError):
                wine.patch_mac_app(libs)        # no compiler
            patch.assert_not_called()
            self.assertEqual([p.name for p in libs.iterdir()], ["winemac.so"])
            wine.patch_mac_app(libs)
            self.assertTrue((libs / "mswmac.so").exists())
            with mock.patch.object(wine.subprocess, "run") as run:
                wine.patch_mac_app(libs)
                run.assert_not_called()         # already built
                (libs / "mswmac.sha256").write_text("older")
                run.side_effect = OSError
                wine.patch_mac_app(libs)
                run.assert_called_once()
            self.assertEqual(patch.call_count, 2)

    def test_command_key_becomes_ctrl_unless_already_chosen(self):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(wine, "prefix", lambda: Path(d)), \
                mock.patch.object(wine, "tool", lambda name: name), \
                mock.patch.object(wine, "environment", dict), \
                mock.patch.object(wine.subprocess, "call",
                                  return_value=1) as call:
            reg = Path(d) / "user.reg"
            reg.write_bytes(b"")
            wine.fix_command_key()
            self.assertEqual([c[0][0][2] for c in call.call_args_list],
                             ["query", "add"])
            call.reset_mock()
            reg.write_bytes(b'"LeftCommandIsCtrl"="n"\n')
            wine.fix_command_key()
            call.assert_not_called()

    def test_links_user_classes_and_keeps_their_contents(self):
        classes = b"[Software\\\\Classes] 1\n#time=1\n\n"
        clsid = b'[Software\\\\Classes\\\\CLSID\\\\{1}] 1\n@="[x]"\n\n'
        other = b'[Software\\\\ClassesX] 1\n"a"="b"\n\n'
        user, system = wine.link_user_classes(
            b"HEAD\n\n" + classes + clsid + other, b"SYSTEM\n\n[A] 1\n")
        self.assertEqual(system, b"SYSTEM\n\n[A] 1\n\n" + classes + clsid)
        self.assertTrue(user.startswith(b"HEAD\n\n[Software\\\\Classes] 0\n#link"))
        self.assertTrue(user.endswith(other))
        self.assertNotIn(clsid, user)
        self.assertIsNone(wine.link_user_classes(user, system))


def program(machine, rest=b""):
    return (b"MZ".ljust(0x3c, b"\0") + struct.pack("<I", 64) + b"PE\0\0"
            + struct.pack("<H", machine) + rest)


def inno_installer(architectures):
    """An x86 program with the parts of an Inno Setup installer MSW reads."""
    fields = ["App"] + [""] * 29 + [architectures, architectures, "", ""]
    text = b"".join(struct.pack("<I", 2 * len(f)) + f.encode("utf-16-le")
                    for f in fields) + b"\1" * 9000
    options = {"id": lzma.FILTER_LZMA1, "lc": 3, "lp": 0, "pb": 2,
               "dict_size": 1 << 16}
    stream = bytes([93]) + struct.pack("<I", 1 << 16) + lzma.compress(
        text, lzma.FORMAT_RAW, filters=[options])
    blocks = b"".join(b"\0" * 4 + stream[i:i + 4096]
                      for i in range(0, len(stream), 4096))
    return program(0x14c, b"Inno Setup"
                   + b"Inno Setup Setup Data (6.4.0.1)".ljust(64, b"\0")
                   + b"\0" * 4 + struct.pack("<IB", len(blocks), 1) + blocks)


class Arm64Tests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(setattr, wine, "bottle", wine.bottle)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        home = mock.patch.object(config, "HOME", self.home)
        home.start()
        self.addCleanup(home.stop)

    def exe(self, data):
        path = self.home / "a.exe"
        path.write_bytes(data)
        return str(path)

    def install(self):
        path = self.home / "engine-arm64" / "wine-arm64" / "bin" / "wine"
        path.parent.mkdir(parents=True)
        path.write_text("fake")
        return str(path)

    def test_recognises_arm64_programs_and_installers(self):
        for data, arm64 in [
                (program(0xaa64), True), (program(0x8664), False),
                (inno_installer("arm64"), True),
                (inno_installer("x64compatible"), False),
                (inno_installer(""), False),
                (inno_installer("arm64")[:150], False),
                (b"", False), (b"MZ", False), (b"text", False)]:
            self.assertEqual(wine.needs_arm64(self.exe(data)), arm64)
        self.assertFalse(wine.needs_arm64(str(self.home / "none.exe")))

    def test_runs_them_with_their_own_engine_and_drive(self):
        exe = self.exe(program(0xaa64))
        with self.assertRaisesRegex(MswError, "--setup-arm64"):
            wine.run([exe])
        engine = self.install()
        wine.bottle = wine.DEFAULT_BOTTLE
        with mock.patch.object(wine, "ensure_prefix"), \
                mock.patch.object(wine.subprocess, "call",
                                  return_value=0) as call:
            wine.run([exe])
        self.assertEqual(call.call_args[0][0], [engine, exe])
        self.assertEqual(call.call_args[1]["env"]["WINEPREFIX"],
                         str(self.home / "bottles" / "arm64"))
        # Other programs stay where they were.
        wine.bottle = wine.DEFAULT_BOTTLE
        with self.assertRaisesRegex(MswError, "msw --setup$"):
            with mock.patch.object(wine, "ensure_prefix"):
                wine.run([self.exe(program(0x8664))])
        self.assertEqual(wine.bottle, wine.DEFAULT_BOTTLE)

    def test_its_electron_apps_start_without_the_sandbox(self):
        exe = self.exe(program(0xaa64))
        (self.home / "chrome_100_percent.pak").touch()
        wine.bottle = wine.ARM64_BOTTLE
        self.assertEqual(wine.windows_command([exe]),
                         [exe, "--in-process-gpu", "--no-sandbox"])

    def test_leaves_the_signed_mac_files_alone(self):
        self.install()
        wine.bottle = wine.ARM64_BOTTLE
        with mock.patch.object(wine, "find_tool", return_value=str(
                self.home / "engine-arm64/wine-arm64/bin/wineserver")), \
                mock.patch.object(wine, "patch_wineserver") as server, \
                mock.patch.object(wine, "patch_mac_app") as app:
            wine.patch_engine()
        self.assertFalse(server.called or app.called)

    def test_the_name_of_its_bottle_is_reserved(self):
        with self.assertRaisesRegex(MswError, "--setup-arm64"):
            wine.add_bottle("ARM64")


class BottleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "home"
        self.source = Path(tmp.name) / "old"
        (self.source / "drive_c").mkdir(parents=True)
        (self.source / "system.reg").write_text("reg")
        (self.source / "link").symlink_to("drive_c")
        for patch in (mock.patch.object(config, "HOME", self.home),
                      mock.patch.object(wine, "bottle", "default"),
                      mock.patch.object(wine, "tool", lambda name: name)):
            patch.start()
            self.addCleanup(patch.stop)

    def test_copies_and_selects_a_bottle(self):
        wine.add_bottle("Games", str(self.source))
        self.assertEqual(wine.bottles(), ["default", "Games"])
        self.assertEqual(wine.prefix(), self.home / "prefix")
        wine.select_bottle("Games")
        self.assertEqual(wine.prefix(), self.home / "bottles" / "Games")
        self.assertTrue((wine.prefix() / "link").is_symlink())
        self.assertTrue((self.source / "system.reg").exists())
        with self.assertRaises(MswError):
            wine.add_bottle("Games", str(self.source))

    def test_refuses_bad_names_and_folders(self):
        for name in ("", "default", "../x", "a/b", ".x", "a ", "-x"):
            with self.assertRaises(MswError):
                wine.add_bottle(name, str(self.source))
        with self.assertRaises(MswError):
            wine.add_bottle("ok", str(self.source / "drive_c"))
        with self.assertRaises(MswError):
            wine.select_bottle("missing")

    def test_a_failed_new_bottle_leaves_nothing(self):
        def fail():
            wine.prefix().mkdir()
            raise MswError("failed")
        with mock.patch.object(wine, "ensure_prefix", fail):
            with self.assertRaises(MswError):
                wine.add_bottle("New")
        self.assertFalse((self.home / "bottles" / "New").exists())
        self.assertEqual(wine.bottle, "default")


if __name__ == "__main__":
    unittest.main()
