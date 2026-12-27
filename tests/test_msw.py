import base64
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import xml.dom.minidom
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mswlib import cli, config, install, shell, share, vm  # noqa: E402


class PathTests(unittest.TestCase):
    def test_maps_shared_paths(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(shell.to_windows_path(d, d, "M"), "M:\\")
            self.assertEqual(
                shell.to_windows_path(d + "/a b/c", d, "M"), "M:\\a b\\c")
            self.assertIsNone(shell.to_windows_path(d + "/.ssh", d, "M"))
            self.assertIsNone(shell.to_windows_path("/etc", d, "M"))

    def test_quoting_keeps_arguments_literal(self):
        self.assertEqual(shell.ps_quote("a'; rm x"), "'a''; rm x'")
        self.assertEqual(shell.ps_quote("\u2019"), "'\u2019\u2019'")


class TemplateTests(unittest.TestCase):
    def test_answer_file_is_valid_xml(self):
        text = install.render(
            (ROOT / "guest" / "autounattend.xml").read_text(),
            {"USER": "msw", "PASSWORD": "p", "EDITION": "Windows 11 Pro"})
        self.assertNotIn("@", text)
        xml.dom.minidom.parseString(text)


class ShareTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.outside = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        (root / "docs").mkdir()
        (root / ".ssh").mkdir()
        (root / ".ssh" / "key").write_text("secret")
        (root / "Library").mkdir()
        (Path(self.outside.name) / "x").write_text("outside")
        os.symlink(self.outside.name, str(root / "escape"))
        os.symlink(str(root / ".ssh"), str(root / "sneaky"))
        self.root = root
        self.server = share.make_server(self.tmp.name, "tok", 0)
        self.server.RequestHandlerClass.log_message = lambda *a: None
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = "http://127.0.0.1:%d" % self.server.server_address[1]

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()
        self.outside.cleanup()

    def call(self, method, path, data=None, token="tok", headers=None):
        auth = base64.b64encode(("msw:" + token).encode()).decode()
        headers = dict(headers or {}, Authorization="Basic " + auth)
        request = urllib.request.Request(
            self.base + path, data=data, method=method, headers=headers)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(request, timeout=5) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as error:
            return error.code, b""

    def test_requires_token(self):
        self.assertEqual(self.call("PROPFIND", "/", token="bad")[0], 401)

    def test_read_write_move_delete(self):
        self.assertEqual(self.call("PUT", "/docs/a%20b.txt", b"hi")[0], 201)
        self.assertEqual(self.call("GET", "/docs/a%20b.txt"), (200, b"hi"))
        dest = {"Destination": self.base + "/docs/c.txt"}
        self.assertEqual(
            self.call("MOVE", "/docs/a%20b.txt", headers=dest)[0], 201)
        self.assertEqual(self.call("DELETE", "/docs/c.txt")[0], 204)
        self.assertEqual(self.call("MKCOL", "/docs/new")[0], 201)

    def test_hides_private_and_outside_files(self):
        status, body = self.call("PROPFIND", "/", headers={"Depth": "1"})
        self.assertEqual(status, 207)
        self.assertIn(b"docs", body)
        for name in (b".ssh", b"Library", b"escape", b"sneaky"):
            self.assertNotIn(name, body)
        for path in ("/.ssh/key", "/sneaky/key", "/escape/x",
                     "/%2e%2e/x", "/library"):
            self.assertIn(self.call("GET", path)[0], (401, 404), path)
        self.assertEqual(self.call("PUT", "/.zshrc", b"x")[0], 409)

    def test_cannot_delete_root_or_overwrite_folder(self):
        self.assertEqual(self.call("DELETE", "/")[0], 403)
        self.call("PUT", "/f", b"1")
        dest = {"Destination": self.base + "/docs"}
        self.assertEqual(self.call("MOVE", "/f", headers=dest)[0], 409)
        self.assertTrue((self.root / "docs").is_dir())


class SignInTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        patches = [mock.patch.object(config, "HOME", home)] + [
            mock.patch.object(config, name, home / getattr(config, name).name)
            for name in ("CONFIG", "KEY", "DISK", "ANSWER_ISO")]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def test_answer_files_share_the_saved_password(self):
        cfg = dict(config.DEFAULTS, password="p'&w")
        config.KEY.with_suffix(".pub").write_text("ssh-ed25519 AAAA msw")
        written = {}

        def run(command, check):
            for path in Path(command[-1]).iterdir():
                written[path.name] = path.read_text()
            config.ANSWER_ISO.write_bytes(b"")

        with mock.patch.object(install.subprocess, "run", run):
            install.make_answer_iso(cfg, "Windows 11 Pro", config.ANSWER_ISO)
        self.assertIn("<Value>p'&amp;w</Value>", written["autounattend.xml"])
        script = written["msw-setup.ps1"]
        self.assertIn("-Name DefaultPassword -Value 'p''&w'", script)
        self.assertIn("-Name AutoAdminLogon -Value '1'", script)
        self.assertIn("-Name AutoLogonCount", script)
        self.assertNotIn("@SIGNIN@", script)
        # A later failure, such as no network, must not lose the sign-in.
        self.assertLess(script.index("AutoAdminLogon"),
                        script.index("Add-WindowsCapability"))

    def test_password_of_an_older_installation_is_replaced(self):
        config.save({"installed": True})
        config.DISK.write_bytes(b"")
        answers = [mock.Mock(stdout="Access is denied.\n"),
                   mock.Mock(stdout="msw-ok\n")]
        with mock.patch.object(vm, "start", config.load), \
                mock.patch.object(vm, "wait_for_ssh"), \
                mock.patch("builtins.print") as shown, \
                mock.patch.object(install.subprocess, "run",
                                  side_effect=answers) as run:
            with self.assertRaises(config.MswError):
                cli.cmd_password([])
            self.assertNotIn("password", config.load())     # nothing changed
            cli.cmd_password([])
            password = config.load()["password"]
            cli.cmd_password([])                            # only prints now
        self.assertEqual(run.call_count, 2)
        self.assertIn(password, shown.call_args[0][0])
        self.assertIn(password, run.call_args[1]["input"])
        self.assertNotIn(password, " ".join(run.call_args[0][0]))
        self.assertEqual(config.CONFIG.stat().st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
