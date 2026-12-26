"""Running Windows files on the Mac with MSW's own copy of Wine."""
import hashlib
import os
import re
import shutil
import struct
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

DXVK_URL = ("https://github.com/Gcenx/DXVK-macOS/releases/download/"
            "v1.10.3-20230507-repack/")
DXVK_FILE = "dxvk-macOS-async-v1.10.3-20230507-repack-builtin.tar.gz"
DXVK_SHA256 = "810b1e5caf8ce975b784fae866a130ad23fa0ea233b0e5609cbc4a45f3ef6f00"
DXVK_BYTES = 2785833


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
    env.setdefault("DXVK_LOG_LEVEL", "none")
    env.setdefault("DXVK_ASYNC", "1")  # compile shaders without stalling
    # Without these, heavy shaders can lose the GPU on MoltenVK: the picture
    # turns black or magenta.
    env.setdefault("MVK_CONFIG_RESUME_LOST_DEVICE", "1")
    env.setdefault("MVK_CONFIG_FULL_IMAGE_VIEW_SWIZZLE", "1")
    env.setdefault("MVK_CONFIG_FAST_MATH_ENABLED", "0")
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


def download(url, part, size):
    """Fetch url into part, resuming for as long as it keeps making progress.

    curl's own --retry can throw away progress, so retry here instead.
    """
    fetch = ["/usr/bin/curl", "-fL", "--progress-bar", "-C", "-",
             "-o", str(part), url]
    stalled = 0
    while (part.stat().st_size if part.exists() else 0) < size:
        before = part.stat().st_size if part.exists() else 0
        subprocess.call(fetch)
        grew = part.exists() and part.stat().st_size > before
        stalled = 0 if grew else stalled + 1
        if stalled >= 5:
            raise MswError("the download stopped; run msw --setup again to "
                           "continue it")
        if not grew:
            time.sleep(3)


def checksum(path):
    digest = hashlib.sha256()
    with open(str(path), "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def dxvk_installed():
    return (engine_dir() / "dxvk-version").exists()


def patch_d3d10core(path):
    """Let Direct2D get a Direct3D 10 device from DXVK.

    DXVK first asks Wine's adapter whether it can do Direct3D 10. On a Mac the
    answer is no, although DXVK can, so Direct2D windows stay black. This
    removes the jump taken on that "no".
    """
    data = bytearray(path.read_bytes())
    # call adapter->CheckInterfaceSupport; test eax,eax; mov ebx,eax; js fail
    hits = [m.start() for m in re.finditer(
        rb"\xff\x50\x48\x85\xc0\x89\xc3\x0f\x88..\x00\x00", bytes(data), re.S)]
    if len(hits) == 1:
        data[hits[0] + 7:hits[0] + 13] = b"\x90" * 6
        path.write_bytes(bytes(data))


def setup_dxvk():
    """Replace Wine's Direct3D 11 with DXVK, keeping the originals."""
    if dxvk_installed():
        return
    part = config.HOME / (DXVK_FILE + ".part")
    download(DXVK_URL + DXVK_FILE, part, DXVK_BYTES)
    if checksum(part) != DXVK_SHA256:
        part.unlink()
        raise MswError("DXVK does not match its checksum; not installed")
    libs = Path(tool("wine")).parent.parent / "lib" / "wine"
    with tempfile.TemporaryDirectory(dir=str(config.HOME)) as tmp:
        subprocess.run(["/usr/bin/tar", "-xzf", str(part), "-C", tmp],
                       check=True)
        for new in Path(tmp).glob("*/*-windows/*.dll"):
            old = libs / new.parent.name / new.name
            keep = config.HOME / "engine-originals" / new.parent.name / new.name
            if old.exists() and not keep.exists():
                keep.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(str(old), str(keep))
            shutil.copyfile(str(new), str(old))
    patch_d3d10core(libs / "x86_64-windows" / "d3d10core.dll")
    (engine_dir() / "dxvk-version").write_text(DXVK_FILE + "\n")
    part.unlink()


def font_registry():
    """Registry settings that make Segoe UI the Windows interface font."""
    def logfont(weight):
        # LOGFONTW: height, width, angles, weight, 8 flag bytes, face name.
        data = struct.pack("<5i8B", -12, 0, 0, 0, weight,
                           0, 0, 0, 1, 0, 0, 0, 0)
        data += "Segoe UI".encode("utf-16-le").ljust(64, b"\0")
        return "hex:" + ",".join("%02x" % b for b in data)

    lines = ["Windows Registry Editor Version 5.00", "",
             "[HKEY_CURRENT_USER\\Control Panel\\Desktop\\WindowMetrics]"]
    for name in ("Caption", "SmCaption", "Menu", "Status", "Message", "Icon"):
        lines.append('"%sFont"=%s' % (name, logfont(400)))
    lines += ["", "[HKEY_CURRENT_USER\\Control Panel\\Desktop]",
              '"FontSmoothing"="2"', '"FontSmoothingType"=dword:00000002',
              "", "[HKEY_LOCAL_MACHINE\\Software\\Microsoft\\Windows NT"
              "\\CurrentVersion\\FontSubstitutes]"]
    for old in ("MS Shell Dlg", "MS Shell Dlg 2", "Tahoma",
                "Microsoft Sans Serif"):
        lines.append('"%s"="Segoe UI"' % old)
    return "\r\n".join(lines) + "\r\n"


def apply_fonts():
    with tempfile.TemporaryDirectory(dir=str(config.HOME)) as tmp:
        reg = Path(tmp) / "fonts.reg"
        reg.write_text(font_registry(), encoding="utf-16")
        subprocess.run([tool("wine"), "regedit", "/S", windows_path(str(reg))],
                       env=environment(), check=True)
        # Let Wine finish with the file before it is removed.
        subprocess.run([tool("wine"), "reg", "query",
                        "HKCU\\Control Panel\\Desktop"],
                       env=environment(), stdout=subprocess.DEVNULL)


def setup_fonts(iso):
    """Copy the Segoe fonts from the user's own Windows ISO."""
    seven = shutil.which("7z") or shutil.which("7zz")
    if not seven:
        raise MswError("7-Zip is needed: brew install sevenzip")
    iso = Path(iso).expanduser()
    if not iso.is_file():
        raise MswError("no such file: %s" % iso)
    ensure_prefix()
    fonts = prefix() / "drive_c" / "windows" / "Fonts"
    with tempfile.TemporaryDirectory(dir=str(config.HOME)) as tmp:
        mount = Path(tmp) / "iso"
        out = Path(tmp) / "fonts"
        mount.mkdir()
        subprocess.run(["/usr/bin/hdiutil", "attach", "-quiet", "-readonly",
                        "-nobrowse", "-mountpoint", str(mount), str(iso)],
                       check=True)
        try:
            images = [p for n in ("install.wim", "install.esd")
                      for p in [mount / "sources" / n] if p.exists()]
            if not images:
                raise MswError("that ISO has no sources/install.wim")
            print("Extracting fonts, this can take a minute...")
            # The first edition in the image holds the same fonts as the rest.
            subprocess.run([seven, "e", "-y", "-ssc-", "-o" + str(out),
                            str(images[0]), "1/Windows/Fonts/seg*"],
                           stdout=subprocess.DEVNULL, check=True)
        finally:
            subprocess.call(["/usr/bin/hdiutil", "detach", "-quiet",
                             str(mount)])
        found = sorted(out.glob("*.tt[fc]")) if out.exists() else []
        if not found:
            raise MswError("no Segoe fonts were found in that ISO")
        fonts.mkdir(parents=True, exist_ok=True)
        for font in found:
            shutil.copyfile(str(font), str(fonts / font.name))
    apply_fonts()
    print("Installed %d Segoe fonts. Restart Windows programs to use them."
          % len(found))


def confirm_dxvk():
    print("MSW will download DXVK-macOS (3 MB) from:\n  "
          + DXVK_URL + DXVK_FILE)
    if input("Download and install it? [y/N] ").strip().lower() != "y":
        raise MswError("cancelled")
    setup_dxvk()


def setup():
    """Download MSW's own copy of Wine."""
    if find_tool("wine"):
        if not dxvk_installed():
            confirm_dxvk()
        print("The Windows engine is installed.")
        return
    url = ENGINE_URL % (ENGINE_VERSION, ENGINE_FILE)
    print("MSW will download Wine %s (%d MB) from:\n  %s"
          % (ENGINE_VERSION, ENGINE_BYTES // 1000000, url))
    print("It also downloads DXVK-macOS (3 MB), for Direct3D 11:\n  "
          + DXVK_URL + DXVK_FILE)
    print("These are community builds that Apple has not notarised.")
    if input("Download and install it? [y/N] ").strip().lower() != "y":
        raise MswError("cancelled")
    config.HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
    part = config.HOME / (ENGINE_FILE + ".part")
    download(url, part, ENGINE_BYTES)
    try:
        unpack(part, ENGINE_SHA256)
    except subprocess.CalledProcessError:
        raise MswError("unpacking failed; run msw --setup again")
    except MswError:
        part.unlink()  # damaged: start over next time
        raise
    part.unlink()
    setup_dxvk()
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
