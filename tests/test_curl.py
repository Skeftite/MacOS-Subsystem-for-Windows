import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from mswlib import cli, curl


class CurlTests(unittest.TestCase):
    def archive(self, folder):
        path = Path(folder) / "curl.zip"
        with zipfile.ZipFile(str(path), "w") as z:
            z.writestr("curl-%s-win64-mingw/bin/curl.exe" % curl.VERSION,
                       b"new")
        return path

    def test_installs_for_64_and_32_bit_programs(self):
        with tempfile.TemporaryDirectory() as d:
            windows = Path(d) / "windows"
            for name in ("system32", "syswow64"):
                (windows / name).mkdir(parents=True)
            (windows / "system32" / "curl.exe").write_bytes(b"old")
            curl.install(self.archive(d), windows, b"roots")
            files = sorted(str(p.relative_to(windows))
                           for p in windows.rglob("*.*"))
            self.assertEqual(files, ["system32/curl-ca-bundle.crt",
                                     "system32/curl.exe",
                                     "syswow64/curl.exe"])
            self.assertEqual(
                (windows / "system32" / "curl.exe").read_bytes(), b"new")

    def test_declining_downloads_nothing(self):
        with mock.patch("builtins.input", return_value=""), \
                mock.patch("builtins.print"), \
                mock.patch.object(curl.wine, "tool"), \
                mock.patch.object(curl.subprocess, "call") as call:
            self.assertEqual(cli.main(["--curl"]), 1)
            call.assert_not_called()


if __name__ == "__main__":
    unittest.main()
