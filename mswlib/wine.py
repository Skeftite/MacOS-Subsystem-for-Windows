"""Running Windows files on the Mac with MSW's own copy of Wine."""
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from . import config
from .config import MswError

# A free Wine build for macOS, pinned so the download can be verified.
ENGINE_VERSION = "11.23"
ENGINE_URL = ("https://github.com/Gcenx/macOS_Wine_builds/releases/download/"
              "%s/%s")
ENGINE_FILE = "wine-devel-11.23-macos-x64.tar.xz"
ENGINE_SHA256 = "65b8b5c9a3efce2c9048e3f1210d2e16800266fd641b4ed608a74332fad23a40"
ENGINE_BYTES = 225802776


def engine_dir():
    return config.HOME / "engine"


def find_tool(name):
    """The Wine program inside MSW's engine, or None."""
    found = sorted(engine_dir().glob("*.app/Contents/Resources/wine/bin/" + name))
    return str(found[0]) if found else None


def tool(name):
    path = find_tool(name)
    if not path:
        raise MswError("the Windows engine is not installed. Run: msw --setup")
    return path


def prefix():
    return config.HOME / "prefix"


def environment():
    env = dict(os.environ)
    env["WINEPREFIX"] = str(prefix())
    env.setdefault("WINEDEBUG", "-all")  # hide Wine's own diagnostics
    env.setdefault("MVK_CONFIG_LOG_LEVEL", "0")  # hide graphics chatter
    return env


def ready():
    return (prefix() / "system.reg").exists()


def unpack(archive, sha256):
    """Check the download, then put it in place as the engine."""
    digest = hashlib.sha256()
    with open(str(archive), "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    if digest.hexdigest() != sha256:
        raise MswError("the download does not match its checksum; "
                       "nothing was installed")
    staging = Path(tempfile.mkdtemp(prefix="engine-", dir=str(config.HOME)))
    try:
        subprocess.run(["/usr/bin/tar", "-xf", str(archive), "-C",
                        str(staging)], check=True)
        if engine_dir().exists():
            shutil.rmtree(str(engine_dir()))
        staging.rename(engine_dir())
    finally:
        if staging.exists():
            shutil.rmtree(str(staging))


def setup():
    """Download MSW's own copy of Wine."""
    if find_tool("wine"):
        print("The Windows engine is already installed.")
        return
    url = ENGINE_URL % (ENGINE_VERSION, ENGINE_FILE)
    print("MSW will download Wine %s (%d MB) from:\n  %s"
          % (ENGINE_VERSION, ENGINE_BYTES // 1000000, url))
    print("It is a community build that Apple has not notarised.")
    if input("Download and install it? [y/N] ").strip().lower() != "y":
        raise MswError("cancelled")
    config.HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
    part = config.HOME / (ENGINE_FILE + ".part")
    # A partial file is kept, so a dropped connection resumes where it was.
    # curl's own --retry can throw away progress, so retry here instead and
    # give up only after several attempts in a row that add nothing.
    fetch = ["/usr/bin/curl", "-fL", "--progress-bar", "-C", "-",
             "-o", str(part), url]
    stalled = 0
    while (part.stat().st_size if part.exists() else 0) < ENGINE_BYTES:
        before = part.stat().st_size if part.exists() else 0
        subprocess.call(fetch)
        grew = part.exists() and part.stat().st_size > before
        stalled = 0 if grew else stalled + 1
        if stalled >= 5:
            raise MswError("the download stopped; run msw --setup again to "
                           "continue it")
        if not grew:
            time.sleep(3)
    try:
        unpack(part, ENGINE_SHA256)
    except subprocess.CalledProcessError:
        raise MswError("unpacking failed; run msw --setup again")
    except MswError:
        part.unlink()  # damaged: start over next time
        raise
    part.unlink()
    tool("wine")
    print("Done. Run Windows programs with: msw app.exe")


def ensure_prefix():
    """Create MSW's Windows C: drive on first use."""
    tool("wine")
    if ready():
        return
    config.HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
    print("Setting up Windows support (first run only, a few minutes)...",
          file=sys.stderr)
    env = environment()
    # Skip the pop-ups that offer to download .NET and browser add-ons.
    env["WINEDLLOVERRIDES"] = "mscoree,mshtml="
    subprocess.run([tool("wine"), "wineboot", "--init"], env=env)
    subprocess.run([tool("wineserver"), "-w"], env=env)
    if not ready():
        raise MswError("Wine could not set up. Apple silicon Macs need "
                       "Rosetta: softwareupdate --install-rosetta")


def windows_command(args, exact=False):
    """What Wine should run for a Mac command line."""
    if not args:
        return ["cmd"]
    first = args[0]
    if os.path.isfile(first):
        full = os.path.abspath(first)
        kind = os.path.splitext(first)[1].lower()
        if kind == ".exe":
            return [full] + args[1:]
        if kind == ".msi":
            return ["msiexec", "/i", full] + args[1:]
        if kind in (".bat", ".cmd"):
            return ["cmd", "/c", full] + args[1:]
        if kind == ".lnk":
            return ["start", "/wait", "/unix", full] + args[1:]
    elif "/" in first and \
            first.lower().endswith((".exe", ".msi", ".bat", ".cmd", ".lnk")):
        raise MswError("no such file: %s" % first)
    # Not a file: a program inside Windows, or a cmd command such as "dir".
    return list(args) if exact else ["cmd", "/c"] + args


def run(args, exact=False):
    command = windows_command(args, exact)
    ensure_prefix()
    return subprocess.call([tool("wine")] + command, env=environment())


def stop():
    if ready():
        subprocess.call([tool("wineserver"), "-k"], env=environment())


def windows_path(path):
    """Wine shows the whole Mac file system as drive Z:."""
    return "Z:" + os.path.realpath(path).replace("/", "\\")


def status():
    print("Engine:          %s" % ("Wine %s" % ENGINE_VERSION
                                   if find_tool("wine")
                                   else "not installed (msw --setup)"))
    print("Windows folder:  %s" %
          (prefix() / "drive_c" if ready() else "created on first run"))


def unregister():
    if not prefix().exists():
        raise MswError("nothing to remove")
    print("This permanently deletes MSW's Windows C: drive, including "
          "installed programs\nand anything they saved there:\n  %s"
          % prefix())
    if input("Type 'delete' to continue: ").strip() != "delete":
        raise MswError("cancelled")
    stop()
    shutil.rmtree(str(prefix()))
    print("Removed.")
