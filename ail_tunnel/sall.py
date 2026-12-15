"""Core library for AIL engine `sall.snl` script archives.

Handles the 2008 AIL engine script container format:
  - archive: u32 count + u32[n] sizes + n LZSS-compressed script chunks
  - script: 12-byte header + command area + u16 offset table + string table

The routines here are intentionally dependency-free (stdlib only) so they can
be studied and reused for other titles using the same engine.

Format details were cross-checked against the community tools in
HOKORISAMA/AILSOFT-AIL-Engine-Tools (ParseSall.py / CrSall.py / PkSall.cs).
"""
import struct
import re


# ---------------------------------------------------------------- archive IO

def load_archive(path):
    """Return (count, [chunk_bytes, ...]) from a .snl archive."""
    b = open(path, "rb").read()
    n = struct.unpack_from("<I", b, 0)[0]
    sizes = struct.unpack_from("<" + "I" * n, b, 4)
    data_start = 4 + 4 * n
    chunks = []
    pos = data_start
    for s in sizes:
        chunks.append(b[pos:pos + s])
        pos += s
    return n, chunks


def save_archive(chunks, path):
    """Write a list of script chunks back into a .snl archive."""
    n = len(chunks)
    out = bytearray(struct.pack("<I", n))
    out.extend(struct.pack("<" + "I" * n, *[len(c) for c in chunks]))
    for c in chunks:
        out.extend(c)
    open(path, "wb").write(bytes(out))


# ------------------------------------------------------------- LZSS (variant)

def lzss_unpack(data, expected_size):
    """Decompress the engine's LZSS variant.

    Ring buffer 0x1000 bytes, initialized with 0x20. Control byte is shifted
    MSB-first; bit 0 = literal, bit 1 = back-reference (12-bit offset, 4-bit
    length + 3).
    """
    ring = bytearray(0x1000)
    rpos = 0xFEE
    for i in range(rpos):
        ring[i] = 0x20
    out = bytearray()
    ctl = 0
    ip = 0
    while len(out) < expected_size and ip < len(data):
        ctl >>= 1
        if ctl & 0x100 == 0:
            ctl = data[ip] | 0xFF00
            ip += 1
        if ctl & 1 == 0:
            v = data[ip]
            ip += 1
            out.append(v)
            ring[rpos] = v
            rpos = (rpos + 1) & 0xFFF
        else:
            o = data[ip]
            c = data[ip + 1]
            ip += 2
            o |= (c & 0xF0) << 4
            length = (c & 0x0F) + 3
            for _ in range(length):
                if len(out) >= expected_size:
                    break
                v = ring[o]
                o = (o + 1) & 0xFFF
                out.append(v)
                ring[rpos] = v
                rpos = (rpos + 1) & 0xFFF
    return bytes(out)


def lzss_literal_pack(data):
    """Store decompressed bytes as literal-only LZSS (fast, valid, larger)."""
    out = bytearray()
    for i in range(0, len(data), 8):
        group = data[i:i + 8]
        out.append(0)                      # control: all 8 literals
        out.extend(group)
        if len(group) < 8:
            out.extend(b"\x00" * (8 - len(group)))
    return bytes(out)


# ------------------------------------------------------------------- scripts

HEADER_FMT = "<HHHHHH"   # 6 u16: reserved, reserved, cmd, offsz, strsz, reserved


def is_script(chunk):
    """A script chunk has u16 marker == 1 at offset 0."""
    return len(chunk) >= 12 and (struct.unpack_from("<I", chunk, 0)[0] & 0xFFFF) == 1


def script_unpack(chunk):
    """Return (unpacked_bytes, header_tuple) for one script chunk."""
    expected = struct.unpack_from("<I", chunk, 2)[0]
    raw = lzss_unpack(chunk[6:], expected)
    header = struct.unpack(HEADER_FMT, raw[:12])
    return raw, header


def script_pack(raw):
    """Repack a script: u16 marker + u32 unpacked size + literal LZSS."""
    head = struct.pack("<I", 1)[:2] + struct.pack("<I", len(raw))
    return head + lzss_literal_pack(raw)


def string_table_bounds(header):
    """Return (start, end) of the string table inside an unpacked script."""
    _r, _r2, cmd, offsz, strsz, _r3 = header
    start = 12 + cmd + offsz
    return start, start + strsz


def split_segments(string_table):
    """Split a string table into (start_offset, end_offset) pairs.

    Segments are separated by runs of 2+ NUL bytes; the separator itself is
    preserved by returning exact byte offsets into the original table.
    """
    segs = []
    pos = 0
    for m in re.finditer(b"\x00{2,}", string_table):
        segs.append((pos, m.start()))
        pos = m.end()
    if pos < len(string_table):
        segs.append((pos, len(string_table)))
    return segs


def locate_reference(area, old_offset, previous=0):
    """Find the first u16 reference to old_offset after `previous`.

    Mirrors the community ParseSall.py algorithm: search only inside the
    offset-table area, accept a match only when the preceding byte is in
    {0, 1, 110}, and require offset > previous. Only the FIRST qualifying
    match is a genuine reference; other equal byte patterns are coincidental
    code data and MUST NOT be rewritten.

    Returns the index inside `area`, or -1.
    """
    needle = struct.pack("<H", old_offset)
    s = 0
    while True:
        o = area.find(needle, s)
        if o < 0:
            return -1
        if o > 0 and area[o - 1] not in (0, 1, 110):
            s = o + 1
            continue
        if o > previous:
            return o
        s = o + 1
