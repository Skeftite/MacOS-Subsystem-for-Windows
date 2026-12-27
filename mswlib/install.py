"""Unattended Windows 11 ARM installation."""
import secrets
import shutil
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path
from xml.sax.saxutils import escape

from . import config, shell, vm
from .config import MswError

GUEST = Path(__file__).resolve().parent.parent / "guest"
ISO_PAGE = "https://www.microsoft.com/software-download/windows11arm64"
VIRTIO_URL = ("https://fedorapeople.org/groups/virt/virtio-win/"
              "direct-downloads/stable-virtio/virtio-win.iso")


def render(template, values):
    for key, value in values.items():
        template = template.replace("@%s@" % key, value)
    return template


def new_password():
    return "Msw-" + secrets.token_urlsafe(18)


def signin_script(user, password):
    """PowerShell that sets the password and signs in at every start.

    The answer file signs in only once. Later "msw --vm --gui" stopped at a
    sign-in screen, and after 42 days Windows would want a new password.
    """
    key = ("'HKLM:\\SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion"
           "\\Winlogon'")
    user, password = shell.ps_quote(user), shell.ps_quote(password)
    lines = ["Set-LocalUser -Name %s -PasswordNeverExpires $true -Password "
             "(ConvertTo-SecureString %s -AsPlainText -Force)"
             % (user, password)]
    for name, value in (("DefaultUserName", user),
                        ("DefaultDomainName", "$env:COMPUTERNAME"),
                        ("DefaultPassword", password),
                        ("AutoAdminLogon", "'1'")):
        lines.append("Set-ItemProperty %s -Name %s -Value %s"
                     % (key, name, value))
    # Windows stops signing in when this count reaches zero.
    lines.append("Remove-ItemProperty %s -Name AutoLogonCount "
                 "-ErrorAction SilentlyContinue" % key)
    return "\n".join(lines)


def reset_password(cfg):
    """Give a Windows that was installed without a saved password a new one."""
    password = new_password()
    # Through standard input: other users of the Mac can see arguments.
    source = "try { $ErrorActionPreference = 'Stop'; %s; 'msw-ok' } " \
             "catch { \"$_\" }\n" \
             % signin_script(cfg["user"], password).replace("\n", "; ")
    done = subprocess.run(
        vm.ssh_command(cfg) + ["powershell.exe -NoProfile -NonInteractive "
                               "-OutputFormat Text -Command -"],
        input=source, stdout=subprocess.PIPE, universal_newlines=True)
    if "msw-ok" not in done.stdout.split():
        raise MswError("could not set the Windows password: "
                       + done.stdout.strip())
    cfg["password"] = password
    config.save(cfg)


def make_answer_iso(cfg, edition, dest):
    pubkey = config.KEY.with_suffix(".pub").read_text().strip()
    with tempfile.TemporaryDirectory(dir=str(config.HOME)) as tmp:
        src = Path(tmp) / "answer"
        src.mkdir()
        xml = (GUEST / "autounattend.xml").read_text()
        (src / "autounattend.xml").write_text(render(xml, {
            "USER": escape(cfg["user"]),
            "PASSWORD": escape(cfg["password"]),
            "EDITION": escape(edition),
        }))
        ps1 = (GUEST / "msw-setup.ps1").read_text()
        (src / "msw-setup.ps1").write_text(
            render(ps1, {
                "PUBKEY": pubkey.replace("'", ""),
                "SIGNIN": signin_script(cfg["user"], cfg["password"]),
            }))
        if dest.exists():
            dest.unlink()
        subprocess.run(
            ["hdiutil", "makehybrid", "-quiet", "-iso", "-joliet",
             "-default-volume-name", "MSW", "-o", str(dest), str(src)],
            check=True)
    dest.chmod(0o600)


def fetch_virtio():
    if config.VIRTIO_ISO.exists():
        return config.VIRTIO_ISO
    print("Windows needs the virtio network driver (about 750 MB) from:\n  "
          + VIRTIO_URL)
    if input("Download it now? [y/N] ").strip().lower() != "y":
        raise MswError("cancelled. Download it yourself and pass "
                       "--virtio PATH.")
    part = config.VIRTIO_ISO.with_suffix(".part")
    with urllib.request.urlopen(VIRTIO_URL) as src, open(str(part), "wb") as f:
        shutil.copyfileobj(src, f, 1 << 20)
    part.rename(config.VIRTIO_ISO)
    return config.VIRTIO_ISO


def press_key_for_cd():
    """Answer the firmware's 'Press any key to boot from CD' prompt."""
    for _ in range(20):
        vm.qmp("send-key", keys=[{"type": "qcode", "data": "ret"}])
        time.sleep(0.7)


def install(iso, virtio=None, disk_gb=64, edition="Windows 11 Pro"):
    if config.installed():
        raise MswError("Windows is already installed. "
                       "'msw --vm --unregister' removes it.")
    if not iso:
        raise MswError("pass the Windows 11 ARM64 installer with --iso PATH.\n"
                       "Download it from " + ISO_PAGE)
    iso = Path(iso).expanduser().resolve()
    if not iso.is_file():
        raise MswError("no such file: %s" % iso)
    cfg = config.init()
    vm.qemu_binary()
    virtio = Path(virtio).expanduser().resolve() if virtio else fetch_virtio()
    if not virtio.is_file():
        raise MswError("no such file: %s" % virtio)
    if vm.running():
        raise MswError("a Windows VM is running. 'msw --vm --terminate' stops it.")

    if not config.KEY.exists():
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "",
                        "-C", "msw", "-f", str(config.KEY)], check=True)
    # A previous attempt never finished, so its disk holds nothing to keep.
    for stale in (config.DISK, config.VARS, config.KNOWN_HOSTS):
        if stale.exists():
            stale.unlink()
    subprocess.run([vm.qemu_binary("qemu-img"), "create", "-q", "-f", "qcow2",
                    str(config.DISK), "%dG" % disk_gb], check=True)
    shutil.copyfile(str(vm.firmware("edk2-aarch64-vars.fd")), str(config.VARS))
    cfg["password"] = new_password()
    config.save(cfg)
    make_answer_iso(cfg, edition, config.ANSWER_ISO)

    print("Installing %s. A window shows Windows Setup; leave it alone.\n"
          "This usually takes 20-40 minutes." % edition)
    try:
        cfg = vm.start(gui=True, cdroms=[iso, config.ANSWER_ISO, virtio])
        press_key_for_cd()
        vm.wait_for_ssh(cfg, timeout=90 * 60,
                        remote="cmd /c if not exist C:\\msw-ready exit 1")
    except KeyboardInterrupt:
        vm.shutdown(force=True)
        raise MswError("installation interrupted")
    cfg["installed"] = True
    config.save(cfg)
    config.ANSWER_ISO.unlink()
    print("Windows is ready. Shutting it down to detach the install media...")
    vm.shutdown()
    print("Done. Run 'msw --vm' to open a Windows shell.")
