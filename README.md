# MSW — macOS Subsystem for Windows

Run Windows files on your Mac, the way `wsl` runs Linux on Windows.

![Notepad++ and 7-Zip File Manager, two Windows programs, in windows on a Mac](docs/images/windows-apps.png)

*Notepad++ and 7-Zip File Manager, made only for Windows, running on a Mac with MSW.*

```
msw app.exe              # run a program (also .msi, .bat, .cmd, .ps1, .lnk)
msw setup.exe            # run an installer
msw                      # Windows command prompt, in the folder you are in
msw dir                  # run one cmd command
msw "dir | findstr txt"  # quote pipes so Windows gets them
```

MSW uses Wine, so there is no virtual machine and no Windows to install. It
keeps its own copy of Wine in `~/.msw`; CrossOver is not needed.

## Install with Homebrew

```
brew tap skeftite/msw https://github.com/Skeftite/MacOS-Subsystem-for-Windows
brew trust --formula skeftite/msw/msw
brew install skeftite/msw/msw
msw --setup
```

This builds MSW on your Mac, in about a minute. Then `msw` opens a Windows
terminal, and `open $(brew --prefix msw)/MSW.app` opens the app. Homebrew asks
for `brew trust` because this is not one of its own formulae.

Removing it with `brew uninstall msw` keeps the engine and your C: drive in
`~/.msw`.

For a new release, update `url`, `version` and `sha256` in `Formula/msw.rb`.

## The app

`MSW.app` does the same without the terminal: drag in or choose an `.exe` or
`.msi`. Programs installed in the chosen bottle appear in a grid with their
icons; click one to run it, or right-click it to uninstall it. In a terminal,
use `msw --uninstall "Blender 3.6"`, or `msw --uninstall` for the full list.
**Open C: Drive** shows the chosen bottle's `drive_c` in Finder.

The app follows the language of your Mac: Vietnamese, or English for any other.
To choose one for MSW alone, use System Settings > General > Language & Region >
Applications.

![The MSW window: a place to drop files, and a grid of installed programs](docs/images/app.png)

**File Explorer** (⌘E) is MSW's own window for a bottle's drives, not Wine's
`explorer.exe`. A double click runs a Windows file, or opens any other file in
its Mac app. You can type a path such as `C:\users`, copy, rename, and move
files to the Mac's Trash. It leaves alone what Windows needs, such as
`C:\windows`.

While a file runs, the window shows its name, how long it has run and whether it
is still starting. Many installers only start another program and end; that one
is shown too, until it ends.

```
./app/build.sh && cp -R app/build/MSW.app ~/Applications/
```

The app carries its own copy of `msw`, so rebuild it after changing the code.

### Terminal

**Terminal** in the app (or ⌘N) opens a Windows command prompt in the chosen
bottle. ⌘T adds a tab, ⌘C and ⌘V copy and paste, ⌘+ and ⌘- change the text
size, and dropping a file types its Windows path.

<img src="docs/images/terminal.png" width="560" alt="A Windows command prompt in MSW, listing a Mac folder and running a batch file">

- It runs `cmd`. For PowerShell, install it as below and type `powershell`.
- Wine's console keeps the size it started with. After resizing the window,
  open a new tab to use the new size.
- Wine's console shows emoji as `��`.

### PowerShell

Wine's own `powershell` is an empty stand-in. This installs Microsoft's
[PowerShell 7](https://github.com/PowerShell/PowerShell) (110 MB) in a bottle:

```
msw --powershell
msw powershell                         # open it, in the folder you are in
msw script.ps1 one two                 # run a script
msw powershell -Command "1..3"         # run one command
```

Windows programs that start `powershell` or `pwsh` get it too.

- It is PowerShell 7, not Windows PowerShell 5.1. A command needs `-Command`:
  `powershell Get-Date` looks for a script called `Get-Date`.
- What Wine lacks is missing here too, such as `Get-CimInstance` and
  `Resolve-DnsName`.
- With no terminal at all, as in a scheduled job, it cannot read piped input,
  and a `.bat` file that starts it gets nothing from it.
- MSW turns off its reports to Microsoft and its update notices.

### Closing programs

The Dock and the menu bar show a program's own name, such as Gemini. Closing its
last window quits it, together with the helpers in its folder. This includes
programs that would keep running in the background on Windows, such as chat apps
that close to the tray.

A program without a window has no icon in the Dock, so one that starts another,
such as Riot Client, shows one icon and not two.

### Menu bar icons

Programs that have an icon in the Windows tray show it in the menu bar. A click
does what the program does for it on Windows, and a right click opens its menu.
If a program does nothing for a click, that opens the menu too.

### Keyboard

In Windows programs the left ⌘ is Ctrl, so ⌘C and ⌘V copy and paste. The right
⌘ is Alt. To make both Alt again, run this and restart the program:

```
msw -e reg add "HKCU\Software\Wine\Mac Driver" /v LeftCommandIsCtrl /d n /f
```

## Setup

```
./msw --setup
```

This asks first, then downloads Wine 11.23 (about 226 MB) from
[Gcenx/macOS_Wine_builds](https://github.com/Gcenx/macOS_Wine_builds) and
checks its SHA-256. It is a community build that Apple has not notarised.
Apple silicon Macs also need Rosetta.

To use `msw` from any folder (Homebrew already does this):

```
ln -s "$PWD/msw" /opt/homebrew/bin/msw
```

`--setup` also installs
[DXVK-macOS](https://github.com/Gcenx/DXVK-macOS) (3 MB), which many
Direct3D 11 programs need. Wine's original DLLs are kept in
`~/.msw/engine-originals`.

For the Windows 11 look, copy the Segoe fonts from a Windows ISO you have
(needs `brew install sevenzip`):

```
./msw --fonts ~/path/to/Windows11.iso
```

Those fonts are Microsoft's and are licensed for use with Windows.

The first program you run takes a few minutes, while MSW creates its Windows
C: drive in `~/.msw/prefix`.

## Commands

| Command | Does |
| --- | --- |
| `msw -e PROGRAM` | run a Windows program without going through `cmd` |
| `msw --setup` | download the Windows engine |
| `msw --fonts ISO` | install the Segoe fonts from a Windows ISO |
| `msw --drivers` | install DXVK and Microsoft's Visual C++ runtimes |
| `msw --setup-arm64` | download the engine for [ARM64 programs](#arm64-programs) |
| `msw --vcredist` | install only the Visual C++ runtimes: 2010, 2012, 2013 and v14 (2015 and later) |
| `msw --curl` | install curl, which Wine lacks, from [curl.se](https://curl.se/windows/) |
| `msw --powershell` | install Microsoft's PowerShell 7 |
| `msw --bottles` | list bottles (separate Windows C: drives) |
| `msw --add-bottle NAME [FOLDER]` | create a bottle, or copy a Wine or CrossOver one |
| `msw --bottle NAME ...` | use that bottle for any of these commands |
| `msw --status` | show the engine and the Windows folder |
| `msw --shutdown` | stop all running Windows programs |
| `msw --path FILE` | print the Windows path of a Mac file |
| `msw --unregister` | delete MSW's Windows C: drive |

## ARM64 programs

Some programs come only for Windows on ARM. They need a second engine, once:

```
msw --setup-arm64
```

It downloads an ARM64 build of Wine 12.0-rc3 (81 MB) from
[iagodpassos/wine-macos-arm64](https://github.com/iagodpassos/wine-macos-arm64)
and needs an Apple silicon Mac with macOS 27. It is a community build, signed by
its developer and notarised by Apple: macOS runs an ARM64 Wine only with an
entitlement that Apple gives to developers.

After that, `msw app.exe` and `MSW.app` recognise ARM64 programs, and Inno Setup
installers made only for ARM64, and run them in a bottle of their own called
`arm64`. For any other ARM64 installer, choose that bottle yourself.

- Electron apps run there without Chromium's sandbox, which does not work with
  this Wine. A web page that breaks out of the app's browser is not held back.
- There is no DXVK, so expect little from games. The Dock shows the programs as
  "wine", and text copied on the Mac can take 2 seconds to reach them.

## Limits

- Not every Windows program works under Wine. Drivers and many anti-cheat games
  do not.
- ARM64 programs need their own engine; see [ARM64 programs](#arm64-programs).
- **It is not a sandbox.** A Windows program run with `msw` can read, change
  and delete your files: the whole Mac is visible as drive `Z:`. Only run programs you trust.

## Tests

```
python3 -m unittest discover -s tests
```

`winmac/` is a separate experiment that goes the other way, running Mac
programs on Windows.

---

## Optional: real Windows in a VM

`msw --vm` runs Windows 11 ARM64 in a QEMU virtual machine instead, for
programs Wine cannot run. Its commands go over SSH and your Mac home folder
appears as `M:`.

**Status: untested with Windows.** The VM starts, but a full Windows
installation and commands inside it have not been tried.

### Requirements

- Apple silicon Mac
- `brew install qemu`
- The [Windows 11 ARM64 ISO](https://www.microsoft.com/software-download/windows11arm64),
  and a Windows licence to activate it
- About 40 GB of free disk space. The virtual disk grows as it is used.

### Install

```
./msw --vm --install --iso ~/Downloads/Win11_ARM64.iso
```

It asks before downloading the virtio network driver (or pass
`--virtio PATH`). A window shows Windows Setup, which runs by itself.
Running `--vm --install` again after a failed attempt starts from an empty disk.
To stop a stuck attempt first, use `msw --vm --terminate`.

Setup accepts the Microsoft licence terms for you, creates a local
administrator called `msw`, and skips the TPM and Secure Boot checks.

Windows signs in by itself, so `--gui` opens the desktop. If you lock it or sign
out, `msw --vm --password` shows the password. It is random and kept in
`~/.msw/config.json`, which only you can read, and in Windows. For a Windows
installed before MSW kept it, the same command sets a new one.

### Commands

| MSW | WSL equivalent |
| --- | --- |
| `msw --vm --status` | `wsl --status` |
| `msw --vm --shutdown` / `--terminate` | `wsl --shutdown` / `--terminate` |
| `msw --vm --path FILE` | `wslpath -w` |
| `msw --vm --export` / `--import FILE.tar` | `wsl --export` / `--import` |
| `msw --vm --unregister` | `wsl --unregister` |
| `msw --vm --gui` | open the Windows desktop |
| `msw --vm --password` | (none) print the Windows user name and password |

### Settings

`~/.msw/config.json`: `cpus`, `memory`, `share_root`, `drive`, `ssh_port`,
`share_port`. Changes apply after `msw --vm --shutdown`.

### What Windows can reach on your Mac

- Windows can **read, change and delete** files under `share_root` (your home
  folder by default). Set it to a smaller folder if you run untrusted programs.
- Top-level dot files and folders (`~/.ssh`, `~/.zshrc`) and `~/Library` are
  hidden.
- The share and SSH listen on `127.0.0.1` only, and both need a secret.
- The VM has internet access, and like any QEMU user-mode network it can reach
  services listening on your Mac's localhost.

### Not there yet

- Running Mac commands from inside Windows (WSL "interop"). Left out on
  purpose, since it would let any Windows program run code on your Mac.
- Multiple distributions, port forwarding, GPU acceleration, app windows
  integrated into the macOS desktop.
