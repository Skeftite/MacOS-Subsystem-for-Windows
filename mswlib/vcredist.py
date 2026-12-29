"""Installing Microsoft's Visual C++ runtimes.

Wine has its own version of most of them, but not of MFC, and some programs
only work with Microsoft's.
"""
import contextlib
import os
import subprocess
import tempfile
from pathlib import Path

from . import config, wine
from .config import MswError

SITE = "https://download.microsoft.com/download/"
OLD = ["/q", "/norestart"]
NEW = ["/install", "/quiet", "/norestart"]

# Name, address, SHA-256 and switches. The old ones no longer change. The links
# to v14, which serves programs made with Visual Studio 2015 and later, always
# give the newest version, so it has no checksum.
V14 = "https://aka.ms/vc14/vc_redist.%s.exe"
X86 = ("v14 (2015 and later) x86", V14 % "x86", None, NEW)
RUNTIMES = [
    ("2010 x86",
     SITE + "1/6/5/165255E7-1014-4D0A-B094-B6A430A6BFFC/vcredist_x86.exe",
     "99dce3c841cc6028560830f7866c9ce2928c98cf3256892ef8e6cf755147b0d8", OLD),
    ("2010 x64",
     SITE + "1/6/5/165255E7-1014-4D0A-B094-B6A430A6BFFC/vcredist_x64.exe",
     "f3b7a76d84d23f91957aa18456a14b4e90609e4ce8194c5653384ed38dada6f3", OLD),
    ("2012 x86",
     SITE + "1/6/B/16B06F60-3B20-4FF2-B699-5E9B7962F9AE/VSU_4/vcredist_x86.exe",
     "b924ad8062eaf4e70437c8be50fa612162795ff0839479546ce907ffa8d6e386", NEW),
    ("2012 x64",
     SITE + "1/6/B/16B06F60-3B20-4FF2-B699-5E9B7962F9AE/VSU_4/vcredist_x64.exe",
     "681be3e5ba9fd3da02c09d7e565adfa078640ed66a0d58583efad2c1e3cc4064", NEW),
    ("2013 x86", "https://aka.ms/highdpimfc2013x86enu",
     "53b605d1100ab0a88b867447bbf9274b5938125024ba01f5105a9e178a3dcdbd", NEW),
    ("2013 x64", "https://aka.ms/highdpimfc2013x64enu",
     "a4bba7701e355ae29c403431f871a537897c363e215cafe706615e270984f17c", NEW),
    X86,
    ("v14 (2015 and later) x64", V14 % "x64", None, NEW),
]
ARM64_RUNTIMES = [
    ("v14 (2015 and later) ARM64", V14 % "arm64", None, NEW), X86]

# Wine passes on the low byte of Windows exit codes: 3010 (restart needed),
# 1638 and, from 2010, 5100 (newer version present).
FINE = (0, 3010 & 255, 1638 & 255, 5100 & 255)

# Wine's copies carry version numbers as high as Microsoft's, so the installers
# would leave them, next to Microsoft's msvcp110.dll and msvcp120.dll.
SHADOWED = ("msvcr110.dll", "msvcr120.dll")


def runtimes():
    return ARM64_RUNTIMES if wine.bottle == wine.ARM64_BOTTLE else RUNTIMES


def describe():
    """What will be downloaded, for the question before it."""
    size = 19 if wine.bottle == wine.ARM64_BOTTLE else 73
    print("  Visual C++ runtimes from Microsoft (about %d MB)" % size)
    for name, url, _, _ in runtimes():
        print("    %s: %s" % (name, url))


@contextlib.contextmanager
def without_wines_copies(windows):
    """Hide Wine's SHADOWED files; put back those that were not replaced."""
    hidden = []
    for folder in ("system32", "syswow64"):
        for name in SHADOWED:
            path = windows / folder / name
            if path.is_file() and b"Wine builtin DLL" in \
                    path.read_bytes()[:256]:
                aside = path.with_name(name + ".wine")
                os.replace(str(path), str(aside))
                hidden.append((path, aside))
    try:
        yield
    finally:
        for path, aside in hidden:
            if path.exists():
                aside.unlink()
            else:
                os.replace(str(aside), str(path))


def install():
    """Download everything first, so that a lost connection changes nothing."""
    wine.ensure_prefix()
    env = wine.environment()
    with tempfile.TemporaryDirectory(dir=str(config.HOME)) as tmp:
        ready = []
        for number, (name, url, sha256, switches) in enumerate(runtimes()):
            path = Path(tmp) / ("vcredist%d.exe" % number)
            print("Downloading Visual C++ %s..." % name, flush=True)
            if subprocess.call(["/usr/bin/curl", "-fL", "--progress-bar",
                                "--proto", "=https", "-o", str(path), url]):
                raise MswError("could not download " + url)
            if sha256 and wine.checksum(path) != sha256:
                raise MswError("Visual C++ %s does not match its checksum; "
                               "nothing was installed" % name)
            ready.append((name, path, switches))
        with without_wines_copies(wine.prefix() / "drive_c" / "windows"):
            for name, path, switches in ready:
                print("Installing Visual C++ %s..." % name, flush=True)
                code = subprocess.call(
                    [wine.tool("wine"), str(path)] + switches, env=env)
                if code not in FINE:
                    raise MswError("Visual C++ %s failed (code %d)"
                                   % (name, code))
        subprocess.call([wine.tool("wineserver"), "-w"], env=env)


def setup():
    wine.tool("wine")
    print("MSW will install into the bottle \"%s\":" % wine.bottle)
    describe()
    if input("Download and install? [y/N] ").strip().lower() != "y":
        raise MswError("cancelled")
    install()
    print("Installed the Visual C++ runtimes.")
