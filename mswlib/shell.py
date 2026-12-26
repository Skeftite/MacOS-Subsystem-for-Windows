"""Turning a Mac command line into something PowerShell runs."""
import base64
import os


def ps_quote(text):
    # PowerShell treats curly single quotes as quote characters too.
    for mark in "'\u2018\u2019\u201a\u201b":
        text = text.replace(mark, mark * 2)
    return "'" + text + "'"


def to_windows_path(path, share_root, drive):
    """Return the Windows path for a Mac path, or None if it is not shared."""
    root = os.path.realpath(share_root)
    real = os.path.realpath(path)
    if real == root:
        return drive + ":\\"
    if not real.startswith(root.rstrip("/") + "/"):
        return None
    rel = os.path.relpath(real, root)
    top = rel.split("/")[0]
    if top.startswith(".") or top.lower() == "library":
        return None
    return drive + ":\\" + rel.replace("/", "\\")


def script(cfg, args, cwd, exact=False):
    """PowerShell to mount the Mac share, change directory and run args."""
    drive = cfg["drive"]
    unc = "\\\\10.0.2.2@%d\\DavWWWRoot" % cfg["share_port"]
    lines = [
        "$ProgressPreference = 'SilentlyContinue'",
        "if (-not (Test-Path %s:\\)) { net use %s: %s /user:msw %s "
        "/persistent:no *> $null }"
        % (drive, drive, ps_quote(unc), cfg["share_token"]),
    ]
    windows_cwd = to_windows_path(cwd, cfg["share_root"], drive)
    if windows_cwd:
        lines.append("if (Test-Path -LiteralPath %s) { Set-Location "
                     "-LiteralPath %s }" % ((ps_quote(windows_cwd),) * 2))
    if args:
        if len(args) == 1 and not exact:
            command = args[0]  # a whole command line, like: msw "dir | sort"
        else:
            command = "& " + " ".join(ps_quote(a) for a in args)
        lines += [
            "$global:LASTEXITCODE = $null",
            command,
            "$ok = $?",
            "if ($null -ne $LASTEXITCODE) { exit $LASTEXITCODE }",
            "if (-not $ok) { exit 1 }",
            "exit 0",
        ]
    return "\n".join(lines)


def remote_command(source, interactive=False):
    encoded = base64.b64encode(source.encode("utf-16-le")).decode()
    flags = "-NoLogo -NoExit" if interactive else "-NoProfile -NonInteractive"
    return "powershell.exe %s -OutputFormat Text -EncodedCommand %s" % (
        flags, encoded)
