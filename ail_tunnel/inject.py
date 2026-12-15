"""In-place, length-preserving translation injector.

This is the ONLY injection strategy that stayed stable on the target engine.
Rebuilding the string table (changing its size) or appending to it both caused
a DIV_ZERO crash in the engine's scenario decoder. Preserving every byte
length and the exact table structure avoids the crash entirely.

For each segment: encode the translation into tunnel bytes, shrink
punctuation (ellipsis/dash pairs) if too long, pad with 0x20 if too short,
and overwrite the original bytes at the same offsets. Offsets, command area,
header and string-table size are never touched.
"""
import json
import struct
from . import sall


def enc_char(ch, mapping):
    m = mapping["map"]
    if ch in m:
        return bytes.fromhex(m[ch]["cp932"])
    if ord(ch) < 128:
        return bytes([ord(ch)])
    try:
        return ch.encode("cp932")
    except Exception:
        return b""


def fit_translation(text, max_len, mapping):
    """Encode `text` to <= max_len bytes, shrinking punctuation if needed.

    Returns (bytes, was_shrunk). Never splits a double-byte character.
    """
    chars = list(text)
    enc = [enc_char(c, mapping) for c in chars]
    total = sum(len(x) for x in enc)

    # Semantically harmless compression: drop doubled ellipsis/dash pairs.
    k = len(chars) - 1
    while total > max_len and k > 0:
        ch = chars[k]
        if ch in ("…", "—") and chars[k - 1] == ch:
            del chars[k]
            del enc[k]
            total -= 2
        k -= 1

    out = bytearray()
    acc = 0
    shrunk = total > max_len
    for x in enc:
        if acc + len(x) > max_len:
            break
        out.extend(x)
        acc += len(x)
    return bytes(out), shrunk


def inject(original_snl, translation_json, mapping_json, index_json, out_snl):
    """Build a patched archive.

    translation_json: {"data": [{"file": "sall#00045",
                                  "entries": [{"i": 0, "j": orig, "z": zh}, ...]}, ...]}
    index_json      : unpacked sall index, list of {"idx": int, "packed": bool}
    """
    mapping = json.load(open(mapping_json, encoding="utf-8")) if isinstance(mapping_json, str) else mapping_json
    full = json.load(open(translation_json, encoding="utf-8")) if isinstance(translation_json, str) else translation_json
    idx = json.load(open(index_json, encoding="utf-8")) if isinstance(index_json, str) else index_json

    fmap = {s["file"]: sorted(s["entries"], key=lambda e: e["i"]) for s in full["data"]}
    idx2name = {e["idx"]: "sall#%05d" % e["idx"] for e in idx if e.get("packed")}

    n, chunks = sall.load_archive(original_snl)
    new_chunks = []
    patched = shrunk_count = 0

    for i, chunk in enumerate(chunks):
        name = idx2name.get(i)
        if not name or name not in fmap or not sall.is_script(chunk):
            new_chunks.append(chunk)
            continue

        raw, header = sall.script_unpack(chunk)
        st_start, st_end = sall.string_table_bounds(header)
        st = bytes(raw[st_start:st_end])
        segs = sall.split_segments(st)
        entries = fmap[name]

        new_st = bytearray(st)
        for j, (a, zend) in enumerate(segs):
            if j >= len(entries):
                break
            zh = entries[j]["z"]
            if not zh or not zh.strip():
                continue
            length = zend - a
            tb, shrunk = fit_translation(zh, length, mapping)
            if shrunk:
                shrunk_count += 1
            new_st[a:zend] = tb + b"\x20" * (length - len(tb))

        raw[st_start:st_end] = new_st
        new_chunks.append(sall.script_pack(bytes(raw)))
        patched += 1

    sall.save_archive(new_chunks, out_snl)
    return {"scripts_patched": patched, "segments_shrunk": shrunk_count}


def verify_structure(original_snl, patched_snl):
    """Assert command area / offset table / header are byte-identical.

    Raises AssertionError on any structural drift. Returns number checked.
    """
    n1, c1 = sall.load_archive(original_snl)
    n2, c2 = sall.load_archive(patched_snl)
    assert n1 == n2, "script count changed"
    checked = 0
    for a, b in zip(c1, c2):
        if not sall.is_script(a):
            continue
        ua, ha = sall.script_unpack(a)
        ub, hb = sall.script_unpack(b)
        assert ha == hb, "header (incl. string-table size) changed"
        s_start, _ = sall.string_table_bounds(ha)
        assert ua[:s_start] == ub[:s_start], "command/offset area changed"
        checked += 1
    return checked
