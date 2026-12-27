"""Build CONSOLE_PATCHES for mswlib/wine.py from conhost.c.

Usage: python3 patches/build_conhost.py WINE/lib/wine
Needs Wine 11.23 with its original conhost.exe, and clang.
"""
import struct
import sys
from pathlib import Path

from build import compiled

# In this file offsets and addresses (from the start of the image) are equal.
CALLS = (0x40a7, 0x5912)    # to write_console, for text and for bytes
WRITE_CONSOLE = 0xa940
CODE, END = 0x13300, 0x14000    # unused end of .text


def main():
    exe = (Path(sys.argv[1]) / "x86_64-windows" / "conhost.exe").read_bytes()
    pe = struct.unpack_from("<I", exe, 0x3c)[0]
    header = pe + 24 + struct.unpack_from("<H", exe, pe + 20)[0]
    size, va, raw_size, raw = struct.unpack_from("<IIII", exe, header + 8)
    assert (size, va, raw_size, raw) == (0x122c4, 0x1000, 0x13000, 0x1000)

    # lea r9, [image]; the function follows.
    code = b"\x4c\x8d\x0d" + struct.pack("<i", -(CODE + 7))
    code += compiled("x86_64-windows-gnu", "conhost.c")
    print(len(code), "bytes", file=sys.stderr)
    assert CODE + len(code) <= END
    assert not exe[va + size:END].strip(b"\xcc\0")

    found = [(header + 8, struct.pack("<I", size),
              struct.pack("<I", CODE + len(code) - va))]
    for at in CALLS:
        old = b"\xe8" + struct.pack("<i", WRITE_CONSOLE - at - 5)
        assert exe[at:at + 5] == old
        found.append((at, old, b"\xe8" + struct.pack("<i", CODE - at - 5)))
    found.append((CODE, exe[CODE:CODE + len(code)], code))

    print('CONSOLE_PATCHES = {\n    "conhost.exe": [')
    for at, old, new in found:
        print("        (%d," % at)
        same = len(old) > 16 and len(set(old)) == 1
        print('         "%02x" * %d,' % (old[0], len(old)) if same
              else '         "%s",' % old.hex())
        lines = [new.hex()[i:i + 56] for i in range(0, len(new) * 2, 56)]
        print("\n".join('         "%s"' % line for line in lines) + "),")
    print("    ],\n}")


if __name__ == "__main__":
    main()
