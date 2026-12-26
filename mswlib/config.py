"""State directory and settings."""
import json
import os
import secrets
from pathlib import Path

HOME = Path(os.environ.get("MSW_HOME", str(Path.home() / ".msw")))

DISK = HOME / "disk.qcow2"
VARS = HOME / "vars.fd"
CONFIG = HOME / "config.json"
KEY = HOME / "id_ed25519"
KNOWN_HOSTS = HOME / "known_hosts"
QMP = HOME / "qmp.sock"
VM_LOG = HOME / "qemu.log"
SHARE_LOG = HOME / "share.log"
ANSWER_ISO = HOME / "answer.iso"
VIRTIO_ISO = HOME / "virtio-win.iso"

DEFAULTS = {
    "cpus": 4,
    "memory": "6G",
    "ssh_port": 2222,
    "share_port": 8722,
    "share_root": str(Path.home()),
    "drive": "M",
    "user": "msw",
}


class MswError(Exception):
    pass


def write_private(path, text):
    """Write a file only the current user can read."""
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.chmod(str(path), 0o600)


def load():
    cfg = dict(DEFAULTS)
    if CONFIG.exists():
        cfg.update(json.loads(CONFIG.read_text()))
    return cfg


def save(cfg):
    write_private(CONFIG, json.dumps(cfg, indent=2) + "\n")


def init():
    """Create the state directory and secrets on first use."""
    HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
    cfg = load()
    cfg.setdefault("share_token", secrets.token_hex(16))
    save(cfg)
    return cfg


def installed():
    return bool(load().get("installed")) and DISK.exists()
