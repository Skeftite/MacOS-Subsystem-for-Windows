"""Running the Windows virtual machine with QEMU and talking to it."""
import base64
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from . import config
from .config import MswError


def qemu_binary(name="qemu-system-aarch64"):
    system = shutil.which("qemu-system-aarch64")
    if not system:
        raise MswError("QEMU is not installed. Run: brew install qemu")
    # Take qemu-img from the same install: other SDKs ship older copies.
    path = Path(os.path.realpath(system)).parent / name
    if not path.exists():
        raise MswError("missing %s" % path)
    return str(path)


def firmware(name):
    path = Path(qemu_binary()).parent.parent / "share" / "qemu" / name
    if not path.exists():
        raise MswError("missing UEFI firmware %s" % path)
    return path


def qemu_command(cfg, gui=False, cdroms=()):
    forward = "hostfwd=tcp:127.0.0.1:%d-:22" % cfg["ssh_port"]
    cmd = [
        qemu_binary(),
        "-name", "MSW",
        "-machine", "virt,highmem=on",
        "-accel", "hvf",
        "-cpu", "host",
        "-smp", str(cfg["cpus"]),
        "-m", str(cfg["memory"]),
        "-drive", "if=pflash,format=raw,readonly=on,file=%s"
        % firmware("edk2-aarch64-code.fd"),
        "-drive", "if=pflash,format=raw,file=%s" % config.VARS,
        "-device", "ramfb",
        "-device", "qemu-xhci",
        "-device", "usb-kbd",
        "-device", "usb-tablet",
        "-drive", "if=none,id=hd,format=qcow2,discard=unmap,file=%s"
        % config.DISK,
        "-device", "nvme,drive=hd,serial=msw,bootindex=0",
        "-netdev", "user,id=net," + forward,
        "-device", "virtio-net-pci,netdev=net",
        "-rtc", "base=localtime",
        "-qmp", "unix:%s,server=on,wait=off" % config.QMP,
        "-display", "cocoa" if gui else "none",
    ]
    for index, iso in enumerate(cdroms):
        cmd += [
            "-drive", "if=none,id=cd%d,media=cdrom,readonly=on,file=%s"
            % (index, str(iso).replace(",", ",,")),
            "-device", "usb-storage,drive=cd%d,bootindex=%d"
            % (index, index + 1),
        ]
    return cmd


class Qmp:
    def __init__(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(5)
        try:
            self.sock.connect(str(config.QMP))
            self.file = self.sock.makefile("rw")
            self.file.readline()
            self.run("qmp_capabilities")
        except OSError:
            self.sock.close()
            raise

    def run(self, command, **arguments):
        request = {"execute": command}
        if arguments:
            request["arguments"] = arguments
        self.file.write(json.dumps(request) + "\n")
        self.file.flush()
        while True:
            line = self.file.readline()
            if not line:
                return None
            reply = json.loads(line)
            if "return" in reply:
                return reply["return"]
            if "error" in reply:
                raise MswError(reply["error"].get("desc", "QMP error"))

    def close(self):
        self.file.close()
        self.sock.close()


def qmp(command, **arguments):
    conn = Qmp()
    try:
        return conn.run(command, **arguments)
    finally:
        conn.close()


def running():
    try:
        qmp("query-status")
        return True
    except OSError:
        return False


def spawn(cmd, log_path, env=None):
    with open(str(log_path), "ab") as log:
        return subprocess.Popen(
            cmd, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
            start_new_session=True, env=env)


def port_busy(port):
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


def share_request(cfg, method, path):
    auth = base64.b64encode(("msw:" + cfg["share_token"]).encode()).decode()
    request = urllib.request.Request(
        "http://127.0.0.1:%d%s" % (cfg["share_port"], path),
        method=method, headers={"Authorization": "Basic " + auth,
                                "Depth": "0"})
    # Never send the token through a proxy.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    return opener.open(request, timeout=3)


def start_share(cfg):
    if port_busy(cfg["share_port"]):
        try:
            share_request(cfg, "PROPFIND", "/")
            return
        except OSError:
            raise MswError("port %d is in use by another program; change "
                           "share_port in %s"
                           % (cfg["share_port"], config.CONFIG))
    env = dict(os.environ)
    env["PYTHONPATH"] = str(Path(__file__).resolve().parent.parent)
    spawn([sys.executable, "-m", "mswlib.share"], config.SHARE_LOG, env)


def stop_share(cfg):
    try:
        share_request(cfg, "POST", "/__shutdown")
    except (OSError, KeyError):
        pass


def start(gui=False, cdroms=()):
    """Boot Windows if it is not already running."""
    cfg = config.load()
    if running():
        if gui:
            raise MswError("Windows is already running without a window. "
                           "Run 'msw --vm --shutdown' first, then 'msw --vm --gui'.")
        return cfg
    if port_busy(cfg["ssh_port"]):
        raise MswError("port %d is in use; change ssh_port in %s"
                       % (cfg["ssh_port"], config.CONFIG))
    if config.QMP.exists():
        config.QMP.unlink()
    start_share(cfg)
    process = spawn(qemu_command(cfg, gui, cdroms), config.VM_LOG)
    for _ in range(50):
        if process.poll() is not None:
            raise MswError("QEMU exited at once; see %s" % config.VM_LOG)
        if running():
            return cfg
        time.sleep(0.2)
    raise MswError("QEMU did not respond; see %s" % config.VM_LOG)


def shutdown(force=False, timeout=90):
    cfg = config.load()
    if running():
        qmp("quit" if force else "system_powerdown")
        deadline = time.time() + timeout
        while running():
            if time.time() > deadline:
                raise MswError("Windows did not shut down in time. "
                               "'msw --vm --terminate' powers it off.")
            time.sleep(1)
    stop_share(cfg)


def ssh_command(cfg, tty=False):
    cmd = [
        "ssh",
        "-F", "/dev/null",
        "-i", str(config.KEY),
        "-p", str(cfg["ssh_port"]),
        "-o", "IdentitiesOnly=yes",
        "-o", "BatchMode=yes",
        "-o", "UserKnownHostsFile=%s" % config.KNOWN_HOSTS,
        "-o", "StrictHostKeyChecking=accept-new",
        "-o", "ConnectTimeout=5",
        "-o", "LogLevel=ERROR",
    ]
    if tty:
        cmd.append("-t")
    cmd.append("%s@127.0.0.1" % cfg["user"])
    return cmd


def wait_for_ssh(cfg, timeout=180, remote="exit 0"):
    deadline = time.time() + timeout
    while True:
        result = subprocess.run(
            ssh_command(cfg) + [remote], stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if result.returncode == 0:
            return
        if not running():
            raise MswError("Windows stopped while starting; see %s"
                           % config.VM_LOG)
        if time.time() > deadline:
            raise MswError("Windows did not answer over SSH. "
                           "Check it with 'msw --vm --shutdown && msw --vm --gui'.")
        time.sleep(3)
