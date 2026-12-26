"""Installing curl, which Windows 10 and later include but Wine does not."""
import os
import subprocess
import tempfile
import zipfile
from pathlib import Path

from . import config, wine
from .config import MswError

# The curl project's own Windows build, pinned so it can be verified.
VERSION = "8.24.0_4"
URL = ("https://curl.se/windows/dl-%s/curl-%s-win64-mingw.zip"
       % (VERSION, VERSION))
SHA256 = "0dde57adcdb805c3eb0a1200d944527c19c16bddc84c5465ce3efdad7b4e4064"

ROOTS = "/System/Library/Keychains/SystemRootCertificates.keychain"
BUNDLE = "C:\\windows\\system32\\curl-ca-bundle.crt"
ENVIRONMENT = ("HKLM\\System\\CurrentControlSet\\Control\\Session Manager"
               "\\Environment")


def put(data, path):
    """Replace a file in one step; the old one may be running."""
    new = path.with_name(path.name + ".new")
    new.write_bytes(data)
    os.replace(str(new), str(path))


def install(archive, windows, roots):
    """Put curl and its trusted certificates into a Windows folder."""
    with zipfile.ZipFile(str(archive)) as z:
        program = z.read("curl-%s-win64-mingw/bin/curl.exe" % VERSION)
    put(roots, windows / "system32" / "curl-ca-bundle.crt")
    # 32-bit programs see syswow64 as system32.
    for folder in (windows / "system32", windows / "syswow64"):
        if folder.is_dir():
            put(program, folder / "curl.exe")


def setup():
    wine.tool("wine")
    print("MSW will download curl %s for Windows (9 MB) into the bottle "
          "\"%s\" from:\n  %s" % (VERSION, wine.bottle, URL))
    if input("Download and install it? [y/N] ").strip().lower() != "y":
        raise MswError("cancelled")
    # Wine's certificate store looks empty to curl, so use the Mac's list.
    roots = subprocess.run(["/usr/bin/security", "find-certificate", "-a",
                            "-p", ROOTS], stdout=subprocess.PIPE).stdout
    if b"BEGIN CERTIFICATE" not in roots:
        raise MswError("could not read the Mac's trusted certificates")
    wine.ensure_prefix()
    with tempfile.TemporaryDirectory(dir=str(config.HOME)) as tmp:
        archive = Path(tmp) / "curl.zip"
        if subprocess.call(["/usr/bin/curl", "-fL", "--progress-bar",
                            "--proto", "=https", "-o", str(archive), URL]):
            raise MswError("could not download " + URL)
        if wine.checksum(archive) != SHA256:
            raise MswError("curl does not match its checksum; not installed")
        install(archive, wine.prefix() / "drive_c" / "windows", roots)
    if subprocess.call([wine.tool("wine"), "reg", "add", ENVIRONMENT, "/v",
                        "CURL_CA_BUNDLE", "/d", BUNDLE, "/f"],
                       env=wine.environment(), stdout=subprocess.DEVNULL):
        raise MswError("could not save curl's settings")
    print("Installed curl. Windows terminals that are already open need to "
          "be reopened.")
