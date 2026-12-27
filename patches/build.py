"""Build KERNELBASE_PATCHES for mswlib/wine.py from kernelbase.c.

Usage: python3 patches/build.py WINE/lib/wine
Needs Wine 11.23 with its original kernelbase.dll files, and LLVM's clang; set
CLANG if it is not on the PATH.
"""
import os
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

STRINGS = "".join(["chrome_100_percent.pak", "--type=", " --in-process-gpu",
                   " -- ", "ELECTRON_RUN_AS_NODE="]).encode()


def compiled(target, source="kernelbase.c"):
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / "k.o"
        subprocess.run([
            os.environ.get("CLANG", "clang"), "--target=" + target, "-Oz",
            "-ffreestanding", "-fshort-wchar", "-fno-builtin", "-mno-sse",
            "-fno-stack-protector", "-fno-jump-tables",
            "-mno-stack-arg-probe",
            "-fno-asynchronous-unwind-tables", "-fomit-frame-pointer", "-c",
            str(Path(__file__).with_name(source)), "-o", str(out)],
            check=True)
        obj = out.read_bytes()
    for i in range(struct.unpack_from("<H", obj, 2)[0]):
        at = 20 + 40 * i
        size, start = struct.unpack_from("<II", obj, at + 16)
        if obj[at:at + 8].rstrip(b"\0") == b".text":
            assert struct.unpack_from("<H", obj, at + 32)[0] == 0   # relocations
            return obj[start:start + size]


class X64:
    folder, target = "x86_64-windows", "x86_64-windows-gnu"
    hook = 0x51557      # where every path has the program and command line
    replaced = bytes.fromhex("488bac2400060000")    # mov rbp, [rsp+0x600]
    entry = 0x80        # room for the stub
    code = 0x76300      # unused end of .text
    attributes, alloc, release = 0x1bfa0, 0xa13f8, 0xa15f0

    @classmethod
    def stub(cls, function, strings):
        def lea(out, prefix, to):
            return out + prefix + struct.pack(
                "<i", to - (cls.code + len(out) + len(prefix) + 4))
        out = bytes.fromhex("4c89f9" "4889f2" "4d89e8")     # app, cmd, original
        out = lea(out, b"\x4c\x8d\x0d", cls.attributes)
        for to, slot in ((cls.alloc, 0x20), (cls.release, 0x28),
                         (strings, 0x40)):
            out = lea(out, b"\x48\x8d\x05", to)
            out += b"\x48\x89\x44\x24" + bytes([slot])
        out += bytes.fromhex("488b8424f8050000" "4889442430")   # environment
        out += bytes.fromhex("8b8424f0050000" "89442438")       # flags
        out += b"\xe8" + struct.pack(
            "<i", function - (cls.code + len(out) + 5))
        return out + b"\x48\x89\xc6"                        # command line


class X86:
    folder, target = "i386-windows", "i686-windows-gnu"
    hook = 0x491b8
    replaced = bytes.fromhex("8b4528" "f74520c0010074")     # eax, test flags
    entry = 0x60
    code = 0x69d40
    attributes, alloc, release = 0x18560, 0x9119c, 0x91298

    @classmethod
    def stub(cls, function, strings):
        def push(to):       # lea ecx, [eax+to]; push ecx
            return b"\x8d\x88" + struct.pack("<i", to - (cls.code + 5)) + b"\x51"
        out = bytes.fromhex("e800000000" "58")              # eax = this address
        out += push(strings) + bytes.fromhex("ff7520" "ff7524")  # flags, env
        out += push(cls.release) + push(cls.alloc) + push(cls.attributes)
        out += bytes.fromhex("ff7510" "57" "56")            # original, cmd, app
        out += b"\xe8" + struct.pack(
            "<i", function - (cls.code + len(out) + 5))
        return out + bytes.fromhex("83c424" "89c7")         # command line


def patches(wine, arch):
    dll = (wine / arch.folder / "kernelbase.dll").read_bytes()
    pe = struct.unpack_from("<I", dll, 0x3c)[0]
    header = pe + 24 + struct.unpack_from("<H", dll, pe + 20)[0]
    size, va, raw_size, raw = struct.unpack_from("<IIII", dll, header + 8)

    text = compiled(arch.target)
    function = arch.code + arch.entry
    strings = function + (len(text) + 1 & ~1)
    stub = arch.stub(function, strings) + arch.replaced
    stub += b"\xe9" + struct.pack(
        "<i", arch.hook + len(arch.replaced) - (arch.code + len(stub) + 5))
    assert len(stub) <= arch.entry
    code = stub.ljust(arch.entry, b"\xcc") + text
    code = code.ljust(strings - arch.code, b"\xcc") + STRINGS

    end = arch.code - va + len(code)
    print(arch.folder, len(code), "bytes", file=sys.stderr)
    at = arch.hook - va + raw
    assert dll[header:header + 5] == b".text" and end <= raw_size
    assert size <= arch.code - va
    assert not dll[raw + size:raw + end].strip(b"\xcc")
    assert dll[at:at + len(arch.replaced)] == arch.replaced
    jump = b"\xe9" + struct.pack("<i", arch.code - (arch.hook + 5))
    return [(header + 8, struct.pack("<I", size), struct.pack("<I", end)),
            (at, arch.replaced, jump.ljust(len(arch.replaced), b"\x90")),
            (arch.code - va + raw, b"\xcc" * len(code), code)]


def main():
    print("KERNELBASE_PATCHES = {")
    for arch in (X86, X64):
        print('    "%s": [' % arch.folder)
        for at, old, new in patches(Path(sys.argv[1]), arch):
            print("        (%d," % at)
            print('         "cc" * %d,' % len(old) if len(old) > 16
                  else '         "%s",' % old.hex())
            lines = [new.hex()[i:i + 56] for i in range(0, len(new) * 2, 56)]
            print("\n".join('         "%s"' % line for line in lines) + "),")
        print("    ],")
    print("}")


if __name__ == "__main__":
    main()
