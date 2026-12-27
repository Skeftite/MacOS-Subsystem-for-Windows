"""Installing PowerShell 7; the powershell in Wine is an empty stand-in."""
import subprocess
import tempfile
import zipfile
from pathlib import Path

from . import config, wine
from .config import MswError
from .curl import put

# Microsoft's own build, pinned so it can be verified. 7.6 has long-term
# support.
VERSION = "7.6.11"
URL = ("https://github.com/PowerShell/PowerShell/releases/download/v%s/"
       "PowerShell-%s-win-x64.zip" % (VERSION, VERSION))
SHA256 = "6be9b24d7675e053209e4c7a388f01524d95c8eb083523b45ee40523d91a463a"

FOLDER = "Program Files/PowerShell/7"
# Where Windows programs look for it. 32-bit ones see syswow64 as system32.
LAUNCHERS = ("system32/pwsh.exe", "syswow64/pwsh.exe",
             "system32/WindowsPowerShell/v1.0/powershell.exe",
             "syswow64/WindowsPowerShell/v1.0/powershell.exe")


def launcher(program, path):
    """A copy of pwsh.exe that starts the pwsh.dll at another relative path.

    .NET keeps that path in the program, in a field of 1024 bytes.
    """
    field = b"pwsh.dll".ljust(1024, b"\0")
    if program.count(field) != 1:
        raise MswError("this pwsh.exe is not one MSW knows")
    return program.replace(field, path.encode().ljust(1024, b"\0"))


def install(archive, drive):
    """Unpack PowerShell into a C: drive and make both its names start it."""
    folder = drive / FOLDER
    with zipfile.ZipFile(str(archive)) as z:
        program = z.read("pwsh.exe")
        for item in z.infolist():
            if not item.is_dir():
                path = folder / item.filename
                path.parent.mkdir(parents=True, exist_ok=True)
                put(z.read(item), path)
    for name in LAUNCHERS:
        path = drive / "windows" / name
        if (drive / "windows" / name.split("/")[0]).is_dir():
            path.parent.mkdir(parents=True, exist_ok=True)
            up = "..\\" * (name.count("/") + 1)
            put(launcher(program, up + FOLDER.replace("/", "\\") +
                         "\\pwsh.dll"), path)


def setup():
    wine.tool("wine")
    print("MSW will download PowerShell %s (110 MB, 260 MB installed) into "
          "the bottle \"%s\" from:\n  %s" % (VERSION, wine.bottle, URL))
    if input("Download and install it? [y/N] ").strip().lower() != "y":
        raise MswError("cancelled")
    wine.ensure_prefix()
    with tempfile.TemporaryDirectory(dir=str(config.HOME)) as tmp:
        archive = Path(tmp) / "powershell.zip"
        if subprocess.call(["/usr/bin/curl", "-fL", "--progress-bar",
                            "--proto", "=https", "-o", str(archive), URL]):
            raise MswError("could not download " + URL)
        if wine.checksum(archive) != SHA256:
            raise MswError("PowerShell does not match its checksum; "
                           "not installed")
        install(archive, wine.prefix() / "drive_c")
    print("Installed PowerShell. Start it with: msw powershell")
