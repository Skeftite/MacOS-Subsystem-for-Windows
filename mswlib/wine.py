"""Running Windows files on the Mac with MSW's own copy of Wine."""
import hashlib
import lzma
import mmap
import os
import platform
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

# The same for ARM64 Windows programs. macOS runs an ARM64 Wine only if its
# developer has an entitlement from Apple, so this is a build that has it and is
# notarised, not one that MSW could make.
ARM64_VERSION = "12.0-rc3"
ARM64_URL = ("https://github.com/iagodpassos/wine-macos-arm64/releases/"
             "download/v12.0-rc3/")
ARM64_FILE = "wine-devel-12.0-rc3-macos-arm64.tar.xz"
ARM64_SHA256 = "621c1dae0f67083f571506dffc5287a8cbed734f88f6b1199b0d7c2c3414cb0c"
ARM64_BYTES = 81859600

DXVK_URL = ("https://github.com/Gcenx/DXVK-macOS/releases/download/"
            "v1.10.3-20230507-repack/")
DXVK_FILE = "dxvk-macOS-async-v1.10.3-20230507-repack-builtin.tar.gz"
DXVK_SHA256 = "810b1e5caf8ce975b784fae866a130ad23fa0ea233b0e5609cbc4a45f3ef6f00"
DXVK_BYTES = 2785833


BOTTLE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9 _-]{0,39}(?<! )")

# Microsoft's permanent links to the current Visual C++ runtimes.
RUNTIMES = ["https://aka.ms/vs/17/release/vc_redist.x86.exe",
            "https://aka.ms/vs/17/release/vc_redist.x64.exe"]


DEFAULT_BOTTLE = "default"
ARM64_BOTTLE = "arm64"   # the only one that uses the ARM64 engine
bottle = DEFAULT_BOTTLE  # the one this run uses; see select_bottle


def engine_dir():
    return config.HOME / ("engine-arm64" if bottle == ARM64_BOTTLE
                          else "engine")


def find_tool(name):
    """The Wine program inside MSW's engine, or None."""
    inside = "*/bin/" if bottle == ARM64_BOTTLE else \
        "*.app/Contents/Resources/wine/bin/"
    found = sorted(engine_dir().glob(inside + name))
    return str(found[0]) if found else None


def tool(name):
    path = find_tool(name)
    if not path and bottle == ARM64_BOTTLE:
        raise MswError("this needs the engine for ARM64 programs. "
                       "Run: msw --setup-arm64")
    if not path:
        raise MswError("the Windows engine is not installed. Run: msw --setup")
    return path


def prefix(name=None):
    """A bottle is a separate Windows C: drive and registry."""
    name = name or bottle
    if name == DEFAULT_BOTTLE:
        return config.HOME / "prefix"
    return config.HOME / "bottles" / name


def bottles():
    """Every bottle, the default one first."""
    found = [p.parent.name for p in
             (config.HOME / "bottles").glob("*/system.reg")
             if BOTTLE_NAME.fullmatch(p.parent.name)]
    return [DEFAULT_BOTTLE] + sorted(found, key=str.lower)


def select_bottle(name):
    global bottle
    if name not in bottles():
        raise MswError("no bottle called %s. Add it: msw --add-bottle %s"
                       % (name, name))
    bottle = name


def add_bottle(name, source=None):
    """Create an empty bottle, or copy an existing Wine or CrossOver one."""
    global bottle
    if not BOTTLE_NAME.fullmatch(name) or name.lower() == DEFAULT_BOTTLE:
        raise MswError("a bottle name is up to 40 letters, digits, spaces, "
                       "- or _, and not \"default\"")
    if name.lower() == ARM64_BOTTLE:
        raise MswError("the bottle \"arm64\" is made by: msw --setup-arm64")
    tool("wine")
    target = prefix(name)
    if target.exists():
        raise MswError("there is already a bottle called %s" % name)
    if source is not None:
        source = Path(source).expanduser().resolve()
        if not ((source / "system.reg").is_file()
                and (source / "drive_c").is_dir()):
            raise MswError("not a bottle (no system.reg and drive_c): %s"
                           % source)
        if source in target.resolve().parents:
            raise MswError("cannot copy a folder into itself")
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if source is None:
        previous, bottle = bottle, name
        try:
            ensure_prefix()
        except BaseException:
            shutil.rmtree(str(target), ignore_errors=True)
            raise
        finally:
            bottle = previous
    else:
        # Copy beside the target, so a failed copy never looks like a bottle.
        with tempfile.TemporaryDirectory(dir=str(config.HOME)) as tmp:
            copy = Path(tmp) / "bottle"
            # -c shares unchanged data on APFS; links are kept as links.
            if subprocess.call(["/bin/cp", "-cRp", str(source), str(copy)]):
                raise MswError("could not copy %s" % source)
            copy.rename(target)
    print("Added bottle %s." % name)


def list_bottles():
    for name in bottles():
        print("%s\t%s" % (name, prefix(name)))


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
    # PowerShell reports its use to Microsoft unless told not to, and offers
    # updates that MSW installs itself.
    env.setdefault("POWERSHELL_TELEMETRY_OPTOUT", "1")
    env.setdefault("POWERSHELL_UPDATECHECK", "Off")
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
            raise MswError("the download stopped; run the same command "
                           "again to continue it")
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


def patch_wineserver(path):
    """Tell Windows programs that UAC is off, as it is under Wine.

    Wine runs everything as administrator but labels it "Limited", which means
    UAC is on. Per-user installers such as Google's then try to drop their
    admin rights and fail. This changes the label to "Default".
    """
    data = path.read_bytes()
    # token_create_admin(TRUE, -1, TokenElevationTypeLimited, 1)
    limited = bytes.fromhex("bf01000000" "beffffffff" "ba03000000"
                            "b901000000" "e8")
    if data.count(limited) != 1:
        return
    default = limited.replace(b"\xba\x03", b"\xba\x01")
    # Replace the file rather than write into it: it may be running.
    new = path.with_name("wineserver.new")
    try:
        new.write_bytes(data.replace(limited, default))
        shutil.copymode(str(path), str(new))
        subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-",
                        str(new)], stderr=subprocess.DEVNULL, check=True)
        os.replace(str(new), str(path))
    finally:
        if new.exists():
            new.unlink()


# Wine's COM type-library marshaler (rpcrt4, ndr_typelib.c) rejects wide-string
# parameters, VT_LPWSTR. Each site below only reported "unhandled type", and now
# handles that type first: its size is one pointer; as a parameter it must be
# freed; and its format is a unique pointer to a wide string (12 08 25 5c).
# The short i386 entries drop relocations inside the replaced code.
# Entries are: file offset, original bytes, new bytes.
RPCRT4_PATCHES = {
    "i386-windows": [
        (139277,
         "f605f87006100174ee83ec1489742410c744240cc2e10410c7442408"
         "d5e10410c7042400000000e8a7eeffff31c083c414ebc4",
         "83fe1f0f85eeffffffc745f404000000b804000000e9d1ffffffcccc"
         "cccccccccccccccccccccccccccccccccccccccccccccc"),
        (139628,
         "f605f8700610010f84c90000000fb7460483ec1489442410c744240c"
         "c2e10410c7442408e9e10410c7042400000000e840edffffb8014000"
         "8083c414e995000000",
         "66837e041f0f85cb0000008b451880080231c0e9be000000cccccccc"
         "cccccccccccccccccccccccccccccccccccccccccccccccccccccccc"
         "cccccccccccccccccc"),
        (140645,
         "f605f870061001742a0fb7430483ec1489442410c744240cc2e10410"
         "c744240838e20410c7042400000000e84be9ffff83c414",
         "66837b041f0f85280000008b0785f67407c704061208255c8d4804e9"
         "32020000cccccccccccccccccccccccccccccccccccccc"),
        (458496,
         "0f3021302930",
         "000000000000"),
        (458512,
         "6e3188319031",
         "000000000000"),
        (458548,
         "67357d358535",
         "000000000000"),
    ],
    "x86_64-windows": [
        (142172,
         "f605d5e50400010f843101000044894c24204c8d05dbda02004c8d0d"
         "bcda020031c9e84debffff31c0e910010000",
         "4183f91f0f8534010000c744242c08000000b808000000e916010000"
         "cccccccccccccccccccccccccccccccccccc"),
        (142885,
         "f6050ce30400010f84c60000000fb74308894424204c8d0527d80200"
         "4c8d0df0d7020031c9e881e8ffffb801400080e99f000000",
         "66837b081f0f85c800000041800f0231c0e9bd000000cccccccccccc"
         "cccccccccccccccccccccccccccccccccccccccccccccccc"),
        (143940,
         "f605edde040001741e410fb74608894424204c8d056bd402004c8d0d"
         "d4d3020031c9e865e4ffff",
         "6641837e081f0f851b000000488b064885ff7407c704071208255c48"
         "8d4804e98a020000cccccc"),
    ],
}


# Wine's winhttp returns a connection to its pool before reading the end of a
# compressed reply, and then takes unread data as a sign that the connection is
# healthy. The next request reads that leftover as its own reply and fails with
# ERROR_WINHTTP_INVALID_SERVER_RESPONSE (0x2f78). In netconn_is_alive, make
# unread data mean "open a new connection": the first entry covers HTTPS, the
# second plain HTTP.
WINHTTP_PATCHES = {
    "i386-windows": [
        (19345, "0f85bb000000", "0f85f1000000"),
        (19514, "83ff01", "83ff7f"),
    ],
    "x86_64-windows": [
        (20759, "0f85c9000000", "0f8500010000"),
        (20942, "83ff01", "83ff7f"),
    ],
}


# Chromium draws its windows from a separate GPU process. On a Mac, Wine can only
# show what a window's own process draws, so Electron apps are blank. This makes
# Wine start them with --in-process-gpu. Made from patches/kernelbase.c by
# patches/build.py.
KERNELBASE_PATCHES = {
    "i386-windows": [
        (376,
         "358d0600",
         "e38f0600"),
        (299448,
         "8b4528f74520c0010074",
         "e9830b02009090909090"),
        (433472,
         "cc" * 675,
         "e800000000588d885702000051ff7520ff75248d8853750200518d88"
         "57740200518d881be8faff51ff75105756e82e00000083c42489c78b"
         "4528f74520c0010074e93cf4fdffcccccccccccccccccccccccccccc"
         "cccccccccccccccccccccccc5553575681ec540300008bbc24880300"
         "008bb424840300008b8c2468030000648b2d300000008b4518894424"
         "0831db4b31d20fb7045185c0742081fa7c0100000f84560100006689"
         "44540c83f85c740583f82f750289d342ebd885db0f883a0100008d0c"
         "5c83c10c31d283fa16740c0fbe0417668944510242ebef6683612e00"
         "8d44240c50ff94247803000083f8ff0f840701000031db4b31d28b8c"
         "246c03000089c889142466833c5100746c895c240431c983f9070f84"
         "e00000000fb714480fbe5c0f164139da74e931c983f9110f84c70000"
         "000fb714480fbe5c0f1d4139da74e98b5c240485db791e31c983f904"
         "74140fb714480fbe5c0f2e4139da74ed8b5c2404eb038b1c248b1424"
         "4283c0028b8c246c030000eb8a85db0f481c248b84248003000085c0"
         "740ac1e615c1fe1f21c6eb068b45108b704885f6742666833e007420"
         "31c083f81574510fb70c460fbe5407324039d174ed66833e008d7602"
         "75f7ebd68b04248d044524000000506a00ff7424108b842484030000"
         "ff1085c0741a89c631c039c374268b8c246c0300000fb70c4166890c"
         "4640ebea8bb4246c03000089f081c4540300005e5f5b5dc38d045e31"
         "c983f911740c0fbe540f1d6689144841ebef8b8c246c0300008b1424"
         "39d3770c0fb704596689445e2243ebf03b8c247003000074ba516a00"
         "ff7424108b842488030000ff10eba8cc6368726f6d655f3130305f70"
         "657263656e742e70616b2d2d747970653d202d2d696e2d70726f6365"
         "73732d677075202d2d20454c454354524f4e5f52554e5f41535f4e4f"
         "44453d"),
    ],
    "x86_64-windows": [
        (392,
         "e6520700",
         "f3550700"),
        (333143,
         "488bac2400060000",
         "e9a44d0200909090"),
        (484096,
         "cc" * 755,
         "4c89f94889f24d89e84c8d0d905cfaff488d05e1b002004889442420"
         "488d05cdb202004889442428488d057d0200004889442440488b8424"
         "f805000048894424308b8424f005000089442438e82f0000004889c6"
         "488bac2400060000e9feb1fdffcccccccccccccccccccccccccccccc"
         "cccccccccccccccccccccccccccccccc415741564155415456575553"
         "4881ec680300004c89c74889d64c8ba424f0030000448bbc24e80300"
         "004c8bac24e0030000488bac24d0030000654c8b342560000000498b"
         "5e30b8ffffffff31d2440fb704514585c074264881fa7c0100000f84"
         "660100006644894454204183f85c74064183f82f750289d048ffc2eb"
         "d085c00f884501000089c0488d0c444883c12231d24883fa16740f45"
         "0fbe0414664489045148ffc2ebeb668364444e00488d4c242041ffd1"
         "83f8ff0f840d0100004989eab8ffffffff31ed4889f166833c6e0074"
         "6a31d24883fa070f84ed000000440fb70451450fbe4c141648ffc245"
         "39c874e331d24883fa110f84ce000000440fb70451450fbe4c141d48"
         "ffc24539c874e385c0791f31d24883fa047415440fb70451450fbe4c"
         "142e48ffc24539c874e7eb0289e848ffc54883c102eb8f85c04189e8"
         "440f49c04d85ed740d31c0410fbae70a4c0f43e8eb0b498b46204c8b"
         "a8800000004d85ed74316641837d0000742931c04883f8157454410f"
         "b74c4500410fbe54043248ffc039d174e76641837d00004d8d6d0275"
         "f4ebca4589c7448d046d240000004889d931d241ff124885c0741b49"
         "89c64489f831c94839c874280fb7144e664189144e48ffc1ebed4989"
         "f64c89f04881c4680300005b5d5f5e415c415d415e415fc3498d0c46"
         "31d24883fa11741d450fbe44141d664489045148ffc2ebea0fb70c46"
         "6641894c462248ffc04839e876ee4839fe74b64889d931d24989f048"
         "8b8424d8030000ff10eba2cc6368726f6d655f3130305f7065726365"
         "6e742e70616b2d2d747970653d202d2d696e2d70726f636573732d67"
         "7075202d2d20454c454354524f4e5f52554e5f41535f4e4f44453d"),
    ],
}


# Wine looks at the Mac clipboard only when a program reads the clipboard, and at
# most every 2 seconds. It does not look when a program asks for the clipboard's
# sequence number (win32u, NtUserGetClipboardSequenceNumber). Chromium compares
# that number before and after reading, so a paste soon after copying on the Mac
# gave the previous text, and images and files were dropped. The win32u patch
# calls user_driver->pUpdateClipboard first, in place of a trace message; the
# winemac patch changes the 2 seconds to 0.1.
CLIPBOARD_PATCHES = {
    "win32u.so": [
        (36654,
         "0f57c00f298550ffffff0f2945800f298570ffffff0f298560ffffffc785"
         "50ffffffd9000000c7459000000000488dbd50ffffffe85c5314004189c6"
         "85c0740f4489f7e84951140089c7e84851140031db4585f675068b9d64ff"
         "fffff60507d91a0008741d488d15c7f81400488d0de1f81400bf03000000"
         "4189d831c0e8c0edffff",
         "488d0523dd1a00488b00ff90980300000f57c00f298550ffffff0f294580"
         "0f298570ffffff0f298560ffffffc78550ffffffd9000000c74590000000"
         "00488dbd50ffffffe84c5314004189c685c0740f4489f7e83951140089c7"
         "e83851140031db4585f675068b9d64ffffffeb14cccccccccccccccccccc"
         "cccccccccccccccccccc"),
    ],
    "winemac.so": [
        (6054, "3dd0070000", "3d64000000"),      # update_clipboard
        (8317, "81fad1070000", "81fa65000000"),  # request_clipboard_update
    ],
}

# Wine can freeze a program that uses windows from two threads, as Electron does
# with --in-process-gpu. One thread draws a window: it holds win32u's window
# lock and waits for the Mac driver's (win_data_mutex). Another places a window:
# it holds the driver's lock and waits for win32u's. Drawing needs the driver's
# lock only to hide an old 3D view, so it now skips that while the lock is busy;
# the next drawing does it. The new code is in unused space after __unwind_info.
FREEZE_PATCHES = {
    "winemac.so": [
        # import trylock, not mutexattr_destroy
        (376595,
         "5f707468726561645f6d75746578617474725f64657374726f790090"
         "00",
         "5f707468726561645f6d757465785f7472796c6f636b009000000000"
         "00"),
        # its only call
        (242452,
         "e8a8100000",
         "0f1f440000"),
        # macdrv_surface_flush
        (213833,
         "e812140000",
         "e8f2700100"),
        # try_get_win_data
        (308288,
         "00000000000000000000000000000000000000000000000000000000"
         "000000000000000000000000000000000000000000000000",
         "534889fb488d3d2dc90000e8710fffff85c0751c4889dfe804a3feff"
         "4889c3488d3d12c90000e8500fffff4889d85bc331c05bc3"),
    ],
}


# Wine's console takes escape sequences for text, so it loses track of the cursor
# and PowerShell draws what you type over its prompt. This makes it follow them.
# Made from patches/conhost.c by patches/build_conhost.py.
CONSOLE_PATCHES = {
    "conhost.exe": [
        (392,
         "c4220100",
         "2f2c0100"),
        (16551,
         "e894680000",
         "e854f20000"),
        (22802,
         "e829500000",
         "e8e9d90000"),
        (78592,
         "cc" * 2351,
         "4c8d0df9ccfeff4157415641554154565755534881eca80000004c89"
         "c34889d64889cf8b410cf7d0a8050f85aa0800008b471c8944244c83"
         "671c00498da910980100498d81608700004889842498000000498d81"
         "a08300004889842490000000498d815084000048898424800000004d"
         "8da940a9000049bc01000000010000004531f64c894c24304c896c24"
         "6048896c24404939de0f836d080000418b890098010085c97439420f"
         "b7147683f902770d8d42816683f8a00f861f0600006683fa7f776e41"
         "8b8104980100483de70300000f87a100000088540500e9a30000004a"
         "8d14764d89f74c39fb740d6642833c7e1b740849ffc7ebee4989df4d"
         "89f84d29f0760b4889f941ffd54c8b4c24304939df0f84f107000049"
         "ffc74d89a10098010041c681109801001b4d89fee961ffffff6681fa"
         "ff077753418b8104980100483de8030000736b4189d041c1e8064180"
         "c8c044884405003de703000074104189d04180e03f4180c880448844"
         "2801448d4002e9bc0000003de80300000f85bb000000448d4001e9a8"
         "0000004189d04181e000f80000418b8104980100664181f800d8751d"
         "3de7030000777cc64405003feb7c41b8e90300003de80300007474eb"
         "7c3de80300000f83dc0000004189d041c1e80c4180c8e04588840110"
         "9801004c8d50014589910498010041b8e90300003de7030000743c41"
         "89d041c1e8064180e03f4180c88046884415003de503000077104189"
         "d04180e03f4180c880448844280283c003eb093de8030000750fffc0"
         "4189c0458981049801004489c049ffc683f9040f848e00000083f902"
         "743083f9017537448d42b04183f80f777041ba01e10000450fa3c273"
         "4983f802756941c7810098010003000000e914feffff6683fa400f82"
         "0afeffffeb4d83fa07744883fa1b0f85fafdffff41c7810098010004"
         "000000e9eafdffff41b8e90300007483eb8b4183f80b751583f80275"
         "1a41c7810098010002000000e9c5fdffff6683fa2f0f86bbfdffff3d"
         "e80300000f87fa0300004c8b174983ba2001000000740d49397a100f"
         "94c28954242ceb08c744242c000000008d50ff448a64150048836424"
         "7800448b5f10448b4714448bbf8400000083f9014c894424684c895c"
         "243844897c2474746a83f9020f85ad000000418a891298010080e1fe"
         "80f93e0f85c201000083f8060f85910000004180b913980100320f85"
         "830000004180b914980100357579410fb6c483f86c0f844e05000083"
         "f86849bc01000000010000000f854a030000c744244c01000000e93d"
         "03000083f80275474531db4180fc38b900000000ba750000000f44ca"
         "8b5720448b7f244180fc370f8520030000488b442438ffc839c20f42"
         "c24189c54589a9089801004589b90c980100e9e20200008b5720458d"
         "6bff4439ea440f42ea448b7f244531dbbd010000004531e4807c242c"
         "00744a4c89d14589f84489ac248c0000004c89bc24a00000004589e7"
         "4189ec4c89d54589ddff9424900000004589eb4989ea4489e54589fc"
         "4c8bbc24a0000000448bac248c0000004c8b4c2430440faf7c243845"
         "01fd4180fc580f84b6010000410fb6c483f84b488b6c24400f842501"
         "000083f84a0f85260200004183fb020f871c020000488b4424384489"
         "d9448b5c2474440fafd885c9450f44dd41ffc54c8b442468440fafc0"
         "83f901450f44c583642450008b4f104489d831d2f7f1894424548d41"
         "ff89442458418d40ff31d2f7f18944245c4539c30f83c30100004489"
         "d84489c14839c80f838d010000488b573866c704822000440fb74728"
         "66448944820248ffc0ebdd4d89d531c941b81298010041bf0f270000"
         "4d8d90f067feff4939d27350438a2c014080fd3b7504ffc1eb3d4080"
         "c5d04080fd0a410f92c283f902410f92c34520d34180fb01751c4189"
         "ca466b5c94780a440fb6cd4501d94539f9450f43cf46894c94784c8b"
         "4c243049ffc0eba44180fc6d488b6c24404d89ea0f841b0100008b57"
         "20448b7f24448b5c2478e9490100004183fb020f87000100004585db"
         "4489f9410f44cd41ffc54489d84c8b5c24384501fb83f801450f44dd"
         "8364245000448b471089c831d241f7f089442454418d40ff89442458"
         "418d43ff31d241f7f08944245c4439d90f83af00000089c84489d948"
         "39c8737e488b573866c704822000440fb7472866448944820248ffc0"
         "ebe14401ed44037c24384439fd440f42fd83642450008b4f104489e8"
         "31d2f7f1894424548d41ff89442458418d47ff31d2f7f18944245c45"
         "39fd488b6c2440734c4489e84489f94839c8731a488b573866c70482"
         "2000440fb7472866448944820248ffc0ebe1488b074883b820010000"
         "00751a4889f9488d5424504d89d7ff9424800000004d89fa4c8b4c24"
         "30807c242c007419458b81049801004c89d14889eaff942498000000"
         "4c8b4c24304c8b6c246049bc01000000010000004183a10098010000"
         "e9a9f9ffff4189cc488b4c2438448d41ff4439c24589c5440f42ea41"
         "83fb014489dd83d5004180fc750f842d010000410fb6cc83f9420f84"
         "f100000083f9430f845a01000083f9440f843701000083f9450f84bf"
         "00000083f9460f843301000083f9470f84d800000083f948742d83f9"
         "64744483f966742383f9730f84d100000083f9410f859afcffff4129"
         "efb800000000440f42f8e911010000448b6c247c4183fd014183d500"
         "488b4c24384139cd440f43e941ffcd036c2474488b4c246839cd0f43"
         "e9ffcd807c242c0049bc010000000100000074284189c04c89d1488b"
         "5424404d89d7ff9424980000004c8b4c24304589af301100004189af"
         "3411000044896f20896f244c8b6c2460488b6c2440e9e2feffff4401"
         "fd4c8b7c246841ffcf4439fd440f42fd4531edeb124401fd4c8b7c24"
         "6841ffcf4439fd440f42fdeb6b488b44243839c50f42c5ffc84189c5"
         "eb5a488b6c2440e998fbffff418b8108980100418b890c9801004439"
         "c0440f42c04c8b7c246841ffcf4439f9440f42f94589c5eb274129ed"
         "b800000000440f42e8eb194531ed4129ef450f42fdeb0d4401ed4439"
         "c5410f43e84189ed44896f2044897f24807c242c00488b6c244049bc"
         "010000000100000074154c89d14489ea4589f8ff9424900000004c8b"
         "4c24304c8b6c2460e90ffeffffc744244c00000000e9f8fdffff4183"
         "a100980100004981c140a900004889f94889f24989d84881c4a80000"
         "005b5d5f5e415c415d415e415f49ffe18b44244c89471c4889f94889"
         "f24531c041ffd54881c4a80000005b5d5f5e415c415d415e415fc3"),
    ],
}

# The same as KERNELBASE_PATCHES for the ARM64 engine, where Electron also needs
# --no-sandbox. Made by patches/build.py.
ARM64_PATCHES = {
    "kernelbase.dll": [
        (409764,
         "08388052",
         "238a0014"),
        (551216,
         "00" * 792,
         "e0031aaae10317aae20313aaa307d51084e24c1025f24c10e62f40f9"
         "e7031c2a29150010e90f1ff805000094ff430091f70300aa08388052"
         "d075ff17f353baa9f55b01a9f76302a9f96b03a9fb7304a9fe2b00f9"
         "ff430dd15a3240f9fcdb41f9561b40f9f903072af80306aaf40305aa"
         "f70304aaf50302aaf30301aae9031faa08008012ea2300910b786978"
         "6b0100343ff105f1800d00547f7101714b792978600000547fbd0071"
         "41000054e803092a29050091f5ffff17680cf837ea230091e9031faa"
         "4a45288b4a0900913f5900f1a00000548b6be9384b79297829050091"
         "fbffff17e9230091e02300912845288b1f5d007960003fd61f040031"
         "400a0054ef031faa885b00919b7700918aef009109008012eb0313aa"
         "6c7a6f78ec030034ec031faa9f1d00f1e00800546d796c780e69ec38"
         "8c050091bf010e6b40ffff54ec031faa9f4500f1e00700546d796c78"
         "6e6bec388c050091bf010e6b40ffff546901f836ec031faa9f1100f1"
         "e00000546d796c784e69ec388c050091bf010e6b40ffff5402000014"
         "e9030f2aef0500916b090091e1ffff173f010071ed41891a980000b4"
         "3f031672e803989a03000014481340f9084140f989ff0091c80100b4"
         "0a0140798a010034ea031faa5f5500f1a00300540b796a782c69ea38"
         "4a0500917f010c6b40ffff540a254078eaffff35f3ffff17e8791f53"
         "e90240f9e00316aae1031f2af9030daaf8030faa02f9001120013fd6"
         "800100b4287f7fd3f70300aaec0319aae9031faaeb0318aa1f0109eb"
         "e00100546a6a6978ea6a297829090091fbffff17f70313aae00317aa"
         "ff430d91fb7344a9fe2b40f9f96b43a9f76342a9f55b41a9f353c6a8"
         "c0035fd6e8060c8be9031faa3f7900f1200100546a6be9380a792978"
         "29050091fbffff17687a6c78e9060c8b8c050091287900799f010beb"
         "69ffff547f0215eb00fdff54880240f9e00316aae1031f2ae20313aa"
         "00013fd6e2ffff176368726f6d655f3130305f70657263656e742e70"
         "616b2d2d747970653d202d2d696e2d70726f636573732d677075202d"
         "2d6e6f2d73616e64626f78202d2d20454c454354524f4e5f52554e5f"
         "41535f4e4f44453d"),
    ],
}

# Load mswmac.so (mswmac.m) with Wine's Mac driver: one more load command, in
# the unused space after the others. It is a weak one: Wine works without it.
MAC_APP_PATCHES = [
    (16, "21000000f0100000", "2200000020110000"),   # count and size
    (4368, "00" * 48,
     "180000803000000018000000020000000000010000000100"
     + b"@loader_path/mswmac.so".ljust(24, b"\0").hex()),
]


def patch_dll(path, patches):
    """Change the bytes of a Wine library, or do nothing.

    Applies only to the exact build the offsets were made for.
    """
    data = bytearray(path.read_bytes())
    for offset, old, new in patches:
        old, new = bytes.fromhex(old), bytes.fromhex(new)
        if data[offset:offset + len(old)] != old:
            return
        data[offset:offset + len(old)] = new
    new = path.with_name(path.name + ".new")
    try:
        new.write_bytes(bytes(data))
        shutil.copymode(str(path), str(new))
        if path.suffix == ".so":  # a Mac library: macOS checks its signature
            subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-",
                            str(new)], stderr=subprocess.DEVNULL, check=True)
        os.replace(str(new), str(path))
    finally:
        if new.exists():
            new.unlink()


def patch_engine():
    """Fix what per-user installers such as Google's need from Wine."""
    server = Path(tool("wineserver"))
    if bottle == ARM64_BOTTLE:
        # Only Windows libraries: the Mac ones must keep their signature.
        libs = server.parent.parent / "lib" / "wine" / "aarch64-windows"
        for name, patches in ARM64_PATCHES.items():
            if (libs / name).exists():
                patch_dll(libs / name, patches)
        return
    patch_wineserver(server)
    libs = server.parent.parent / "lib" / "wine"
    for name, table in (("rpcrt4.dll", RPCRT4_PATCHES),
                        ("winhttp.dll", WINHTTP_PATCHES),
                        ("kernelbase.dll", KERNELBASE_PATCHES)):
        for arch, patches in table.items():
            path = libs / arch / name
            if path.exists():
                patch_dll(path, patches)
    for folder, table in (("x86_64-unix", CLIPBOARD_PATCHES),
                          ("x86_64-unix", FREEZE_PATCHES),
                          ("x86_64-windows", CONSOLE_PATCHES)):
        for name, patches in table.items():
            path = libs / folder / name
            if path.exists():
                patch_dll(path, patches)
    patch_mac_app(libs / "x86_64-unix")


def patch_mac_app(libs):
    """Name programs in the Dock, and quit them with their last window."""
    driver = libs / "winemac.so"
    source = Path(__file__).with_name("mswmac.m")
    if not driver.exists() or not source.exists():
        return
    built = libs / "mswmac.so"
    stamp = libs / "mswmac.sha256"      # of the source it was built from
    digest = checksum(source)
    if not built.exists() or not stamp.exists() or \
            stamp.read_text() != digest:
        new = libs / ("mswmac.so.%d" % os.getpid())
        try:
            # /usr/bin/python3, which runs MSW, comes with this compiler.
            subprocess.run(["/usr/bin/clang", "-arch", "x86_64",
                            "-mmacosx-version-min=11.0", "-dynamiclib",
                            "-fobjc-arc", "-Os", "-framework", "AppKit",
                            "-o", str(new), str(source)], check=True,
                           stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            os.replace(str(new), str(built))
            stamp.write_text(digest)
        except (OSError, subprocess.CalledProcessError):
            return      # programs still run, as "wine"
        finally:
            if new.exists():
                new.unlink()
    patch_dll(driver, MAC_APP_PATCHES)


def link_user_classes(user, system):
    """Make HKCU\\Software\\Classes a link to the one in HKLM.

    Windows looks up COM classes in both; Wine only in HKLM, so it misses the
    servers of programs installed for one user. Returns the new contents of
    user.reg and system.reg, or None if there is nothing to do.
    """
    head, *sections = re.split(rb"(?m)^(?=\[)", user)
    root = b"[Software\\\\Classes]"
    kept, moved = [], []
    for section in sections:
        if section.startswith(root):
            if b"\n#link" in section:
                return None
            moved.append(section)
        elif section.startswith(root[:-1] + b"\\\\"):
            moved.append(section)
        else:
            kept.append(section)
    target = "\\Registry\\Machine\\Software\\Classes".encode("utf-16-le")
    link = root + b' 0\n#link\n"SymbolicLinkValue"=hex(6):' + \
        ",".join("%02x" % b for b in target).encode() + b"\n\n"
    return (head + link + b"".join(kept),
            system.rstrip(b"\n") + b"\n\n" + b"".join(moved))


def fix_user_classes():
    # Wine rewrites these files when it exits, so only touch them while it is
    # not running; otherwise the next start does it.
    if subprocess.call([tool("wineserver"), "-k0"], env=environment(),
                       stderr=subprocess.DEVNULL) == 0:
        return
    files = [prefix() / "system.reg", prefix() / "user.reg"]
    changed = link_user_classes(files[1].read_bytes(), files[0].read_bytes())
    if not changed:
        return
    # system.reg first: if this stops halfway, no setting is lost.
    for path, data in zip(files, reversed(changed)):
        new = path.with_name(path.name + ".new")
        new.write_bytes(data)
        os.replace(str(new), str(path))


def fix_command_key():
    """Make the left Command key Ctrl, so that Cmd+C and Cmd+V work.

    Wine sends both Command keys as Alt. The right one stays Alt, for menus and
    shortcuts. A choice already made in the registry is kept.
    """
    if b'"LeftCommandIsCtrl"=' in (prefix() / "user.reg").read_bytes():
        return
    key = "HKCU\\Software\\Wine\\Mac Driver"
    reg = [tool("wine"), "reg"]
    quiet = dict(env=environment(), stdin=subprocess.DEVNULL,
                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    # Wine saves user.reg with a delay, so ask it too.
    if subprocess.call(reg + ["query", key, "/v", "LeftCommandIsCtrl"],
                       **quiet):
        subprocess.call(reg + ["add", key, "/v", "LeftCommandIsCtrl",
                               "/d", "y", "/f"], **quiet)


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


def install_engine(url, name, sha256, size):
    config.HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
    part = config.HOME / (name + ".part")
    download(url, part, size)
    try:
        unpack(part, sha256)
    except subprocess.CalledProcessError:
        raise MswError("unpacking failed; run the same command again")
    except MswError:
        part.unlink()  # damaged: start over next time
        raise
    part.unlink()


def setup_arm64():
    """Download a second Wine, for ARM64 Windows programs."""
    global bottle
    bottle = ARM64_BOTTLE
    if find_tool("wine"):
        ensure_prefix()
        print("The engine for ARM64 programs is installed.")
        return
    version = subprocess.run(["/usr/bin/sw_vers", "-productVersion"],
                             stdout=subprocess.PIPE).stdout.decode()
    if platform.machine() != "arm64" or int(version.split(".")[0]) < 27:
        raise MswError("ARM64 Windows programs need an Apple silicon Mac "
                       "with macOS 27 or later")
    url = ARM64_URL + ARM64_FILE
    print("MSW will download Wine %s for ARM64 programs (%d MB) from:\n  %s"
          % (ARM64_VERSION, ARM64_BYTES // 1000000, url))
    print("This is a community build, notarised by Apple. It has its own C: "
          "drive,\nthe bottle \"arm64\", and needs about 1.5 GB.")
    if input("Download and install it? [y/N] ").strip().lower() != "y":
        raise MswError("cancelled")
    install_engine(url, ARM64_FILE, ARM64_SHA256, ARM64_BYTES)
    ensure_prefix()
    print("Done. ARM64 programs now run like any other: msw app.exe")


def setup():
    """Download MSW's own copy of Wine."""
    if bottle == ARM64_BOTTLE:
        return setup_arm64()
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
    install_engine(url, ENGINE_FILE, ENGINE_SHA256, ENGINE_BYTES)
    setup_dxvk()
    print("Done. Run Windows programs with: msw app.exe")


def ensure_prefix():
    """Create MSW's Windows C: drive on first use."""
    patch_engine()
    if ready():
        fix_user_classes()
        fix_command_key()
        return
    prefix().parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    print("Setting up Windows support (first run only, a few minutes)...",
          file=sys.stderr)
    env = environment()
    # Skip the pop-ups that offer to download .NET and browser add-ons.
    env["WINEDLLOVERRIDES"] = "mscoree,mshtml="
    subprocess.run([tool("wine"), "wineboot", "--init"], env=env)
    subprocess.run([tool("wineserver"), "-w"], env=env)
    if not ready() and bottle == ARM64_BOTTLE:
        raise MswError("Wine could not set up the C: drive for ARM64 programs")
    if not ready():
        raise MswError("Wine could not set up. Apple silicon Macs need "
                       "Rosetta: softwareupdate --install-rosetta")
    fix_user_classes()
    fix_command_key()


def electron_switch(program, args):
    """The switch an Electron app needs, for the program Wine starts first.

    KERNELBASE_PATCHES covers the ones that other Windows programs start.
    """
    pak = os.path.join(os.path.dirname(program), "chrome_100_percent.pak")
    if not os.path.isfile(pak) or os.environ.get("ELECTRON_RUN_AS_NODE") or \
            any(a.startswith(("--type=", "--in-process-gpu")) for a in args):
        return []
    if bottle == ARM64_BOTTLE:
        return ["--in-process-gpu", "--no-sandbox"]
    return ["--in-process-gpu"]


def inno_strings(data):
    """The settings at the start of an Inno Setup 6 installer's own data."""
    at = data.rfind(b"Inno Setup Setup Data (6.")
    if at < 0:
        return []
    # A 64-byte title, then: checksum, size, whether it is compressed.
    size, packed = struct.unpack_from("<IB", data, at + 68)
    if packed != 1:
        return []
    # Blocks of 4096 bytes, each after its own checksum. The start is enough.
    raw = data[at + 73:at + 73 + min(size, 40 * 4100)]
    stream = b"".join(raw[i + 4:i + 4100] for i in range(0, len(raw), 4100))
    kind, dictionary = struct.unpack_from("<BI", stream)
    if kind >= 225 or dictionary > 1 << 28:
        return []
    text = lzma.LZMADecompressor(lzma.FORMAT_RAW, filters=[{
        "id": lzma.FILTER_LZMA1, "lc": kind % 9, "lp": kind // 9 % 5,
        "pb": kind // 45, "dict_size": dictionary}]).decompress(
            stream[5:], 1 << 18)
    found, at = [], 0
    while len(found) < 34 and at + 4 <= len(text):
        size = struct.unpack_from("<I", text, at)[0]
        found.append(text[at + 4:at + 4 + size].decode("utf-16-le", "replace"))
        at += 4 + size
    return found


def needs_arm64(path):
    """Whether an .exe is an ARM64 program, or an installer only for ARM64.

    Installers are x86 programs themselves. Those made with Inno Setup, as for
    VS Code and its relatives, say which Windows they accept.
    """
    try:
        with open(path, "rb") as f, \
                mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data:
            if data[:2] != b"MZ":
                return False
            pe = struct.unpack_from("<I", data, 0x3c)[0]
            if data[pe:pe + 4] != b"PE\0\0":
                return False
            if struct.unpack_from("<H", data, pe + 4)[0] == 0xaa64:
                return True
            return data.find(b"Inno Setup", 0, 1 << 22) >= 0 and \
                "arm64" in inno_strings(data)
    except (OSError, ValueError, struct.error, lzma.LZMAError):
        return False    # let Wine say what is wrong with it


def windows_command(args, exact=False):
    """What Wine should run for a Mac command line."""
    if not args:
        return ["cmd"]
    first = args[0]
    if os.path.isfile(first):
        full = os.path.abspath(first)
        kind = os.path.splitext(first)[1].lower()
        if kind == ".exe":
            return [full] + electron_switch(full, args[1:]) + args[1:]
        if kind == ".msi":
            return ["msiexec", "/i", full] + args[1:]
        if kind in (".bat", ".cmd"):
            return ["cmd", "/c", full] + args[1:]
        if kind == ".ps1":
            return ["powershell", "-File", windows_path(full)] + args[1:]
        if kind == ".lnk":
            return ["start", "/wait", "/unix", full] + args[1:]
    elif "/" in first and \
            first.lower().endswith((".exe", ".msi", ".bat", ".cmd", ".ps1", ".lnk")):
        raise MswError("no such file: %s" % first)
    # Not a file: a program inside Windows, or a cmd command such as "dir".
    return list(args) if exact else ["cmd", "/c"] + args


def run(args, exact=False):
    global bottle
    if bottle != ARM64_BOTTLE and args and \
            args[0].lower().endswith(".exe") and needs_arm64(args[0]):
        bottle = ARM64_BOTTLE
        tool("wine")
        print("An ARM64 program: using the bottle \"arm64\".", file=sys.stderr)
    command = windows_command(args, exact)
    ensure_prefix()
    if starts_powershell(command) and not powershell_installed():
        raise MswError("PowerShell is not installed in this bottle. "
                       "Run: msw --powershell")
    if re.search(r"\b(powershell|pwsh)\b", " ".join(command), re.I):
        return run_with_console([tool("wine")] + command)
    return subprocess.call([tool("wine")] + command, env=environment())


def starts_powershell(command):
    """Whether a command starts PowerShell, itself or through cmd /c."""
    if command[:2] == ["cmd", "/c"]:
        command = command[2:]
    first = re.match(r'\s*(?:"([^"]*)"|([^\s|&<>]*))', "".join(command[:1]))
    path = first.group(1) or first.group(2) or ""
    name = path.replace("/", "\\").rsplit("\\", 1)[-1].lower()
    return name in ("powershell", "powershell.exe", "pwsh", "pwsh.exe")


def powershell_installed():
    return (prefix() / "drive_c" / "Program Files" / "PowerShell" / "7" /
            "pwsh.dll").exists()


def run_with_console(command):
    """Run a program that needs a console even when all its output is piped.

    Without one, PowerShell does nothing and reports success. Wine makes a
    console only if it is given a terminal, so a script or another program that
    has none gets an unused one as standard input.
    """
    if any(os.isatty(fd) for fd in (0, 1, 2)):
        return subprocess.call(command, env=environment())
    if command[-1] == "-":
        raise MswError("PowerShell can only read commands from standard input "
                       "in a terminal; use -Command or a .ps1 file")
    keyboard, terminal = os.openpty()
    try:
        return subprocess.call(command, env=environment(), stdin=terminal)
    finally:
        os.close(terminal)
        os.close(keyboard)


def stop():
    if ready():
        subprocess.call([tool("wineserver"), "-k"], env=environment())


def stop_all():
    for name in bottles():
        select_bottle(name)
        stop()


def setup_drivers():
    """Install what programs usually mean by "drivers" under Wine.

    Windows hardware drivers (.sys, .inf) cannot work here: macOS drives the
    hardware. Programs need the graphics layer and Microsoft's runtimes.
    """
    if bottle == ARM64_BOTTLE:
        raise MswError("these drivers are not for the bottle \"arm64\"")
    tool("wine")
    print("MSW will install into the bottle \"%s\":" % bottle)
    if not dxvk_installed():
        print("  DXVK-macOS, for Direct3D 11 (3 MB, shared by all bottles)\n"
              "    " + DXVK_URL + DXVK_FILE)
    print("  Visual C++ runtimes from Microsoft (about 40 MB)")
    for url in RUNTIMES:
        print("    " + url)
    print("Windows hardware drivers (.sys, .inf) cannot be used on a Mac.")
    if input("Download and install? [y/N] ").strip().lower() != "y":
        raise MswError("cancelled")
    setup_dxvk()
    ensure_prefix()
    with tempfile.TemporaryDirectory(dir=str(config.HOME)) as tmp:
        for url in RUNTIMES:
            path = Path(tmp) / url.rsplit("/", 1)[1]
            if subprocess.call(["/usr/bin/curl", "-fL", "--progress-bar",
                                "--proto", "=https", "-o", str(path), url]):
                raise MswError("could not download " + url)
            code = subprocess.call([tool("wine"), str(path), "/install",
                                    "/quiet", "/norestart"],
                                   env=environment())
            # Wine passes on the low byte of Windows exit codes:
            # 3010 (restart needed) and 1638 (newer version present).
            if code not in (0, 3010 & 255, 1638 & 255):
                raise MswError("%s failed (code %d)" % (path.name, code))
        subprocess.call([tool("wineserver"), "-w"], env=environment())
    print("Drivers installed.")


def windows_path(path):
    """Wine shows the whole Mac file system as drive Z:."""
    return "Z:" + os.path.realpath(path).replace("/", "\\")


def status():
    print("Engine:          %s" % ("Wine %s" % (
        ARM64_VERSION if bottle == ARM64_BOTTLE else ENGINE_VERSION)
                                   if find_tool("wine")
                                   else "not installed (msw --setup)"))
    print("Bottle:          %s" % bottle)
    print("Windows folder:  %s" %
          (prefix() / "drive_c" if ready() else "created on first run"))


def unregister():
    if not prefix().exists():
        raise MswError("nothing to remove")
    print("This permanently deletes the Windows C: drive of the bottle "
          "\"%s\",\nincluding installed programs and anything they saved there:\n  %s"
          % (bottle, prefix()))
    if input("Type 'delete' to continue: ").strip() != "delete":
        raise MswError("cancelled")
    stop()
    shutil.rmtree(str(prefix()))
    print("Removed.")
