import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mswlib import cli, vcredist, wine

BUILTIN = b"MZ".ljust(64, b"\0") + b"Wine builtin DLL\0"


class VcredistTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.addCleanup(setattr, wine, "bottle", wine.bottle)
        self.windows = self.home / "prefix" / "drive_c" / "windows"
        (self.windows / "system32").mkdir(parents=True)
        self.calls = []
        self.code = 0

    def call(self, args, **_):
        self.calls.append(args)
        if args[0] == "/usr/bin/curl":
            Path(args[args.index("-o") + 1]).write_bytes(b"installer")
        elif args[0] == "wine":
            return self.code
        return 0

    def msw(self, *args, answer="y", checksum=None):
        sums = iter([r[2] for r in vcredist.RUNTIMES if r[2]])
        with mock.patch("builtins.input", return_value=answer), \
                mock.patch("builtins.print"), \
                mock.patch.object(vcredist.config, "HOME", self.home), \
                mock.patch.object(wine, "tool", side_effect=lambda n: n), \
                mock.patch.object(wine, "ensure_prefix"), \
                mock.patch.object(wine, "setup_dxvk"), \
                mock.patch.object(wine, "checksum", side_effect=lambda p:
                                  checksum or next(sums)), \
                mock.patch.object(vcredist.subprocess, "call", self.call):
            return cli.main(list(args))

    def installed(self):
        return [c[2:] for c in self.calls if c[0] == "wine"]

    def test_installs_every_version_quietly(self):
        self.assertEqual(self.msw("--vcredist"), 0)
        self.assertEqual(self.installed(),
                         [["/q", "/norestart"]] * 2 +
                         [["/install", "/quiet", "/norestart"]] * 6)

    def test_drivers_install_them_too(self):
        self.assertEqual(self.msw("--drivers"), 0)
        self.assertEqual(len(self.installed()), 8)

    def test_arm64_bottle_gets_arm64_and_x86(self):
        bottle = self.home / "bottles" / "arm64"
        bottle.mkdir(parents=True)
        (bottle / "system.reg").touch()
        self.assertEqual(self.msw("--bottle", "arm64", "--vcredist"), 0)
        urls = [c[-1] for c in self.calls if c[0] == "/usr/bin/curl"]
        self.assertEqual(urls, [vcredist.V14 % "arm64", vcredist.V14 % "x86"])

    def test_declining_downloads_nothing(self):
        self.assertEqual(self.msw("--vcredist", answer=""), 1)
        self.assertEqual(self.calls, [])

    def test_wrong_checksum_installs_nothing(self):
        self.assertEqual(self.msw("--vcredist", checksum="0" * 64), 1)
        self.assertEqual(self.installed(), [])

    def test_newer_or_restart_is_fine_but_failure_is_not(self):
        for code, result in ((3010 & 255, 0), (1638 & 255, 0),
                             (5100 & 255, 0), (1603 & 255, 1)):
            self.code = code
            self.assertEqual(self.msw("--vcredist"), result)

    def test_wines_copies_give_way_or_come_back(self):
        folder = self.windows / "system32"
        for name in vcredist.SHADOWED:
            (folder / name).write_bytes(BUILTIN)
        with vcredist.without_wines_copies(self.windows):
            self.assertEqual(list(folder.iterdir()), [
                p for p in folder.iterdir() if p.suffix == ".wine"])
            (folder / "msvcr110.dll").write_bytes(b"Microsoft's")
        self.assertEqual({p.name: p.read_bytes() for p in folder.iterdir()},
                         {"msvcr110.dll": b"Microsoft's",
                          "msvcr120.dll": BUILTIN})

    def test_microsofts_copies_stay(self):
        path = self.windows / "system32" / "msvcr120.dll"
        path.write_bytes(b"MZ Microsoft's")
        with vcredist.without_wines_copies(self.windows):
            self.assertTrue(path.exists())


if __name__ == "__main__":
    unittest.main()
