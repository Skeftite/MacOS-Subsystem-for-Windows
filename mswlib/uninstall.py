"""Removing installed Windows programs with their own uninstallers."""
import re
import subprocess
import tempfile
from pathlib import Path, PureWindowsPath

from . import config, wine
from .config import MswError

UNINSTALL = "\\Microsoft\\Windows\\CurrentVersion\\Uninstall"
KEYS = ["HKLM\\Software" + UNINSTALL,
        "HKLM\\Software\\Wow6432Node" + UNINSTALL,
        "HKCU\\Software" + UNINSTALL]
PRODUCT = re.compile(r"\{[0-9A-Fa-f]{8}(-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}\}")


def parse(text):
    """The programs in a registry export, as dictionaries of their values."""
    programs, values = [], None
    for line in text.splitlines():
        if line.startswith("["):
            values = {"key": line.strip("[]").rsplit("\\", 1)[-1]}
            programs.append(values)
        elif values is not None:
            match = re.fullmatch(r'"([^"\\]+)"=(?:"(.*)"|dword:([0-9a-f]{8}))',
                                 line)
            if match and match[3]:
                values[match[1]] = int(match[3], 16)
            elif match:
                values[match[1]] = re.sub(r"\\(.)", r"\1", match[2])
    return [p for p in programs
            if p.get("DisplayName") and not p.get("SystemComponent")]


def programs():
    # Ask Wine: it writes the registry files on disk with a delay.
    wine.ensure_prefix()
    found = {}
    with tempfile.TemporaryDirectory(dir=str(config.HOME)) as tmp:
        for i, key in enumerate(KEYS):
            path = Path(tmp) / ("%d.reg" % i)
            subprocess.run([wine.tool("wine"), "reg", "export", key,
                            wine.windows_path(str(path)), "/y"],
                           env=wine.environment(), stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
            if path.exists():
                for program in parse(path.read_text(encoding="utf-16")):
                    found.setdefault(program["key"].lower(), program)
    return list(found.values())


def split(command):
    """The program and arguments of an UninstallString."""
    match = re.match(r'\s*(?:"([^"]+)"|(.+?\.exe)(?=\s|$)|(\S+))(.*)', command,
                     re.I | re.S)
    if not match:
        return []
    rest = re.findall(r'(?:"[^"]*"|[^\s"])+', match[4])
    return [match[1] or match[2] or match[3]] + [a.replace('"', "") for a in rest]


def product(program):
    """The Windows Installer product code, or None for other installers."""
    if program.get("WindowsInstaller") or \
            "msiexec" in program.get("UninstallString", "").lower():
        code = PRODUCT.search(program["key"]) or \
            PRODUCT.search(program.get("UninstallString", ""))
        return code and code[0]
    return None


def folder(program):
    """Where the program is installed, or None if that is not known."""
    place = program.get("InstallLocation", "").strip('"')
    if not place and not product(program):
        command = split(program.get("UninstallString", ""))
        place = str(PureWindowsPath(command[0]).parent) if command else ""
    parts = PureWindowsPath(place).parts
    # A shared folder such as C:\Program Files says nothing about the program.
    if len(parts) < 2 or parts[1].lower() == "windows" or \
            (len(parts) == 2 and parts[1].lower().startswith("program")):
        return None
    return str(PureWindowsPath(place))


def find(name, installed, shortcut=b""):
    """The program a shortcut starts, or the one with this name."""
    data = shortcut.lower()
    matches = []
    for program in installed:
        place = folder(program)
        if place and data:
            text = (place + "\\").lower()
            if text.encode("utf-16-le") in data or \
                    text.encode("cp1252", "replace") in data:
                matches.append((len(place), program))
    if matches:
        # The innermost folder; two programs sharing it cannot be told apart.
        longest = max(size for size, _ in matches)
        found = [p for size, p in matches if size == longest]
        if len(found) > 1:
            found = by_name(name, found)
    else:
        found = by_name(name, installed)
    return found[0] if len(found) == 1 else None


def by_name(name, installed):
    name = name.lower()

    def names(program):
        title = program["DisplayName"].lower()
        version = str(program.get("DisplayVersion", ""))
        yield title
        # "Blender" 3.6.23 is also "Blender 3.6".
        numbers = version.split(".")
        for i in range(1, len(numbers) + 1):
            yield "%s %s" % (title, ".".join(numbers[:i]))
    return [p for p in installed if name in names(p)]


def uninstall(target=None):
    if target is None:
        return wine.run(["uninstaller"], exact=True)  # Wine's own list
    path = Path(target)
    is_link = path.suffix.lower() == ".lnk"
    if is_link and not path.is_file():
        raise MswError("no such file: %s" % target)
    name = path.stem if is_link else target
    program = find(name, programs(), path.read_bytes() if is_link else b"")
    code = program and product(program)
    command = ["msiexec", "/x", code, "/qn"] if code else \
        split((program or {}).get("UninstallString", ""))
    if not command:
        raise MswError("no uninstaller found for %s. "
                       "Choose from the full list: msw --uninstall" % name)
    print("This removes %s %s from bottle %s." % (
        program["DisplayName"], program.get("DisplayVersion", ""), wine.bottle))
    print("Uninstall it? [y/N]", flush=True)  # keep later errors on their own line
    if input().strip().lower() != "y":
        raise MswError("cancelled")
    status = subprocess.call([wine.tool("wine")] + command,
                             env=wine.environment())
    if status:
        raise MswError("the uninstaller stopped with code %d" % status)
    return 0
