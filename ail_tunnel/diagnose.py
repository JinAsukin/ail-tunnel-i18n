"""Diagnostic helpers: crash dumps, exe font-name patching, structure diff."""
import struct
import re

# Win32 exception codes worth recognizing when a legacy game dies silently.
_EXC_NAMES = {
    0xC0000005: "ACCESS_VIOLATION",
    0xC0000006: "IN_PAGE_ERROR",
    0xC000001D: "ILLEGAL_INSTRUCTION",
    0xC0000094: "DIVIDE_BY_ZERO",
    0xC00000FD: "STACK_OVERFLOW",
    0xC000041D: "UNHANDLED_EXCEPTION",
}


def read_minidump_exception(path):
    """Extract (code, address, label) from a Windows minidump's Exception stream."""
    d = open(path, "rb").read()
    if d[:4] != b"MDMP":
        raise ValueError("not a minidump")
    nstreams = struct.unpack_from("<I", d, 8)[0]
    dir_rva = struct.unpack_from("<I", d, 12)[0]
    for i in range(nstreams):
        stype, _size, rva = struct.unpack_from("<III", d, dir_rva + i * 12)
        if stype == 6:  # Exception stream
            # MINIDUMP_EXCEPTION_STREAM: ThreadId(4) + Alignment(4) +
            #   ExceptionRecord{Code(4), Flags(4), Record(8), Address(4), NumParams(4)}
            code = struct.unpack_from("<I", d, rva + 8)[0]
            address = struct.unpack_from("<I", d, rva + 8 + 4 + 4 + 8)[0]
            return code, address, _EXC_NAMES.get(code, hex(code))
    return None


def pe_image_base(path):
    d = open(path, "rb").read()
    pe = struct.unpack_from("<I", d, 0x3C)[0]
    coff = pe + 4
    opt = coff + 20
    return struct.unpack_from("<I", d, opt + 28)[0]


def find_bytes(path, needle):
    """Return file offsets of all occurrences of a byte pattern."""
    d = open(path, "rb").read()
    return [m.start() for m in re.finditer(re.escape(needle), d)]


def patch_font_name(exe_path, old_name, new_name, offsets, out_path):
    """Rewrite font-family strings embedded in an exe (fixed-offset slots).

    offsets: list of file offsets where the NUL-terminated font name lives.
    Each slot must be large enough for new_name + NUL. Verify with
    `check_font_name` afterwards. The GDI caches glyphs BY FACE NAME, so a
    renamed font is the reliable way to dodge stale cached glyphs.
    """
    d = bytearray(open(exe_path, "rb").read())
    payload = new_name + b"\x00"
    for off in offsets:
        old_slot = bytes(d[off:off + len(payload)])
        if not old_slot.startswith(old_name):
            raise ValueError("unexpected bytes at offset 0x%X: %r" % (off, old_slot))
        d[off:off + len(payload)] = payload
    open(out_path, "wb").write(bytes(d))
    return len(offsets)


def check_font_name(exe_path, name, old_name=None):
    d = open(exe_path, "rb").read()
    result = {"new_name_count": d.count(name)}
    if old_name:
        # count old name occurrences that are not part of the new name
        result["old_name_count"] = len(re.findall(re.escape(old_name) + b"(?!V)", d))
    return result
