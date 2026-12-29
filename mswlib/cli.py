"""The msw command line, modelled on wsl.exe."""
import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

from . import (__version__, config, curl, install, powershell, shell,
               uninstall, vcredist, vm, wine)
from .config import MswError

USAGE = """\
MSW - macOS Subsystem for Windows

Run Windows files on your Mac (with Wine):
  msw --setup                download the Windows engine (once)
  msw --setup-arm64          download the engine for ARM64 programs (once)
  msw --fonts WINDOWS.iso    install the Segoe fonts from your Windows ISO
  msw app.exe [args...]      run a program; also .msi, .bat, .cmd, .ps1, .lnk
  msw                        open a Windows command prompt here
  msw <command> [args...]    run a cmd command, such as: msw dir
  msw -e <program> [args...] run a Windows program without cmd
  msw --status               show the engine and the Windows folder
  msw --shutdown             stop all running Windows programs
  msw --path FILE            print the Windows path of a Mac file
  msw --drivers              install DXVK and the Visual C++ runtimes
  msw --vcredist             install only the Visual C++ runtimes
  msw --curl                 install curl for Windows
  msw --powershell           install PowerShell 7; then: msw powershell
  msw --uninstall [NAME]     remove an installed program, or choose from a list
  msw --unregister           delete MSW's Windows C: drive
  msw --version | --help

Bottles are separate Windows C: drives:
  msw --bottles              list them
  msw --add-bottle NAME [FOLDER]
                             create one, or copy a Wine or CrossOver bottle
  msw --bottle NAME ...      use that bottle for any command above

Full Windows in a virtual machine instead: put --vm first.

VM usage (after "msw --vm"):
  msw                        open PowerShell in the current folder
  msw <command> [args...]    run a command in Windows
  msw -e <program> [args...] run a program with arguments passed exactly
  msw --install --iso PATH   install Windows 11 ARM64
        [--virtio PATH] [--disk GB] [--edition NAME]
  msw --start                boot Windows in the background
  msw --gui                  boot Windows in a window
  msw --password             print the Windows user name and password
  msw --status               show what is running
  msw --shutdown             shut Windows down
  msw --terminate            power Windows off immediately
  msw --path FILE            print the Windows path of a Mac file
  msw --export FILE.tar      back up the Windows disk
  msw --import FILE.tar      restore a backup
  msw --unregister           delete Windows and its disk
  msw --version | --help
"""

BACKUP = ["disk.qcow2", "vars.fd", "config.json", "id_ed25519",
          "id_ed25519.pub"]


def need_install():
    if not config.installed():
        raise MswError("Windows is not installed yet. "
                       "Run: msw --vm --install --iso PATH")


def run(args, exact=False):
    need_install()
    booting = not vm.running()
    cfg = vm.start()
    if booting:
        print("Starting Windows...", file=sys.stderr)
    vm.wait_for_ssh(cfg)
    vm.start_share(cfg)
    source = shell.script(cfg, args, os.getcwd(), exact)
    if args:
        cmd = vm.ssh_command(cfg) + [shell.remote_command(source)]
    else:
        cmd = vm.ssh_command(cfg, tty=True) + [
            shell.remote_command(source, interactive=True)]
    return subprocess.call(cmd)


def parse_options(args, names):
    options = {}
    while args:
        name = args.pop(0)
        if name not in names or not args:
            raise MswError("unexpected argument: %s" % name)
        options[name.lstrip("-")] = args.pop(0)
    return options


def cmd_install(args):
    opts = parse_options(args, {"--iso", "--virtio", "--disk", "--edition"})
    if "disk" in opts:
        if not opts["disk"].isdigit() or int(opts["disk"]) < 40:
            raise MswError("--disk is a size in GB, at least 40")
        opts["disk_gb"] = int(opts.pop("disk"))
    opts.setdefault("iso", None)
    install.install(**opts)


def cmd_status(args):
    cfg = config.load()
    print("Installed:    %s" % ("yes" if config.installed() else "no"))
    print("State:        %s" % ("Running" if vm.running() else "Stopped"))
    print("Resources:    %s CPUs, %s memory" % (cfg["cpus"], cfg["memory"]))
    print("Mac share:    %s -> %s:\\" % (cfg["share_root"], cfg["drive"]))
    print("Files:        %s" % config.HOME)


def cmd_path(args):
    if len(args) != 1:
        raise MswError("usage: msw --path FILE")
    cfg = config.load()
    result = shell.to_windows_path(args[0], cfg["share_root"], cfg["drive"])
    if not result:
        raise MswError("%s is not shared with Windows" % args[0])
    print(result)


def need_stopped():
    if vm.running():
        raise MswError("shut Windows down first: msw --vm --shutdown")


def cmd_export(args):
    if len(args) != 1:
        raise MswError("usage: msw --export FILE.tar")
    need_install()
    need_stopped()
    dest = Path(args[0])
    if dest.exists():
        raise MswError("%s already exists" % dest)
    fd = os.open(str(dest), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f, tarfile.open(fileobj=f, mode="w") as tar:
        for name in BACKUP:
            tar.add(str(config.HOME / name), arcname=name)
    print("Exported to %s (it contains the SSH key; keep it private)." % dest)


def cmd_import(args):
    if len(args) != 1:
        raise MswError("usage: msw --import FILE.tar")
    need_stopped()
    if config.DISK.exists():
        raise MswError("a Windows disk already exists; "
                       "run msw --vm --unregister first")
    config.HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tarfile.open(args[0]) as tar:
        members = {m.name: m for m in tar.getmembers() if m.isfile()}
        if set(members) != set(BACKUP):
            raise MswError("not an MSW backup")
        for name in BACKUP:
            fd = os.open(str(config.HOME / name),
                         os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "wb") as out:
                shutil.copyfileobj(tar.extractfile(members[name]), out)
    # A backup must not choose which Mac folder Windows can see.
    cfg = config.load()
    cfg["share_root"] = config.DEFAULTS["share_root"]
    config.save(cfg)
    print("Imported.")


def cmd_unregister(args):
    if not config.DISK.exists():
        raise MswError("nothing to remove")
    print("This permanently deletes the Windows disk and every file on it:\n"
          "  %s" % config.DISK)
    if input("Type 'delete' to continue: ").strip() != "delete":
        raise MswError("cancelled")
    if vm.running():
        vm.shutdown(force=True)
    for path in (config.DISK, config.VARS, config.CONFIG, config.KEY,
                 config.KEY.with_suffix(".pub"), config.KNOWN_HOSTS,
                 config.ANSWER_ISO):
        if path.exists():
            path.unlink()
    print("Removed.")


def cmd_start(args, gui=False):
    need_install()
    cfg = vm.start(gui=gui)
    print("Windows is starting.")
    if gui and "password" not in cfg:
        print("If it asks for a password, run: msw --vm --password")


def cmd_password(args):
    need_install()
    cfg = config.load()
    if "password" not in cfg:       # installed by an older MSW
        print("Setting a new Windows password...", file=sys.stderr)
        cfg = vm.start()
        vm.wait_for_ssh(cfg)
        install.reset_password(cfg)
    print("User:      %s\nPassword:  %s" % (cfg["user"], cfg["password"]))


def dispatch_wine(args):
    """The default engine."""
    chosen = args[:1] == ["--bottle"]
    if chosen:
        if len(args) < 2:
            raise MswError("usage: msw --bottle NAME [command...]")
        wine.select_bottle(args[1])
        args = args[2:]
    name, rest = (args[0], args[1:]) if args else (None, [])
    if name in ("--help", "-h"):
        print(USAGE, end="")
    elif name == "--version":
        print("msw " + __version__)
    elif name == "--setup":
        wine.setup()
    elif name == "--setup-arm64":
        wine.setup_arm64()
    elif name == "--fonts":
        if len(rest) != 1:
            raise MswError("usage: msw --fonts WINDOWS.iso")
        wine.setup_fonts(rest[0])
    elif name == "--drivers":
        wine.setup_drivers()
    elif name == "--vcredist":
        vcredist.setup()
    elif name == "--curl":
        curl.setup()
    elif name == "--powershell":
        powershell.setup()
    elif name == "--uninstall":
        if len(rest) > 1:
            raise MswError("usage: msw --uninstall [NAME]")
        return uninstall.uninstall(*rest)
    elif name == "--bottles":
        wine.list_bottles()
    elif name == "--add-bottle":
        if len(rest) not in (1, 2):
            raise MswError("usage: msw --add-bottle NAME [FOLDER]")
        wine.add_bottle(*rest)
    elif name == "--status":
        wine.status()
    elif name in ("--shutdown", "--terminate"):
        wine.stop() if chosen else wine.stop_all()
    elif name == "--path":
        if len(rest) != 1:
            raise MswError("usage: msw --path FILE")
        print(wine.windows_path(rest[0]))
    elif name == "--unregister":
        wine.unregister()
    elif name == "-e":
        if not rest:
            raise MswError("-e needs a program")
        return wine.run(rest, exact=True)
    elif name == "--":
        return wine.run(rest)
    elif name and name.startswith("-"):
        raise MswError("unknown option %s (see msw --help)" % name)
    else:
        return wine.run(args)
    return 0


def main(argv):
    args = list(argv)
    use_vm = args[:1] == ["--vm"]
    if use_vm:
        args = args[1:]
    commands = {
        "--install": cmd_install,
        "--status": cmd_status,
        "--start": cmd_start,
        "--gui": lambda a: cmd_start(a, gui=True),
        "--password": cmd_password,
        "--shutdown": lambda a: vm.shutdown(),
        "--terminate": lambda a: vm.shutdown(force=True),
        "--path": cmd_path,
        "--export": cmd_export,
        "--import": cmd_import,
        "--unregister": cmd_unregister,
        "--version": lambda a: print("msw " + __version__),
        "--help": lambda a: print(USAGE, end=""),
        "-h": lambda a: print(USAGE, end=""),
    }
    try:
        if not use_vm:
            return dispatch_wine(args)
        if args and args[0] in commands:
            return commands[args[0]](args[1:]) or 0
        if args and args[0] == "-e":
            if len(args) < 2:
                raise MswError("-e needs a program")
            return run(args[1:], exact=True)
        if args and args[0] == "--":
            return run(args[1:])
        if args and args[0].startswith("-"):
            raise MswError("unknown option %s (see msw --help)" % args[0])
        return run(args)
    except MswError as error:
        print("msw: %s" % error, file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        return 130
