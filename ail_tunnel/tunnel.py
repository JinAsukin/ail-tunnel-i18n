"""JIT (Just-In-Time) tunnel-font encoding for legacy Shift-JIS engines.

Idea
----
Many old Japanese games hardcode CP932 (Shift-JIS) and cannot display
arbitrary Unicode. We encode Chinese text into CP932 byte pairs whose CODE
POINTS are unused by the game, then patch a Japanese font so that those code
points render the desired Chinese glyphs. The game sees legal CP932 bytes;
the player sees Chinese.

Critical rules learned the hard way (see PITFALLS.md):
  * tunnel slots MUST be globally unique -- one glyph per code point.
  * slot characters must already exist in the base font (else glyph patching
    silently fails).
  * engine-internal tags and control codes must never be translated.
  * give the patched font a NEW family name: GDI caches glyphs by face name.
"""
import json
import struct
from fontTools.ttLib import TTFont, TTCollection
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.pens.recordingPen import RecordingPen


def cp932_ok(ch):
    try:
        ch.encode("cp932")
        return True
    except Exception:
        return False


def build_map(all_target_text, base_font_path, exclude_chars=("\u3000",)):
    """Map every non-CP932 char in `all_target_text` to a unique CP932 slot.

    base_font_path: Japanese font (.ttc/.ttf) that provides candidate slots.
    Returns a mapping dict: char -> {"cp932": hex, "slot": char, "codepoint": hex}.
    Raises if not enough unique slots exist.
    """
    uniq = set(all_target_text)
    need = sorted({c for c in uniq if not cp932_ok(c)})
    used_cp932 = {c for c in uniq if cp932_ok(c)}

    if base_font_path.lower().endswith(".ttc"):
        coll = TTCollection(base_font_path)
        cmap = coll.fonts[0].getBestCmap()
    else:
        cmap = TTFont(base_font_path).getBestCmap()

    candidates = []
    seen = set()
    for b1 in range(0x81, 0xFD):
        for b2 in range(0x40, 0xFD):
            if b2 == 0x7F:
                continue
            bs = bytes([b1, b2])
            try:
                ch = bs.decode("cp932")
            except Exception:
                continue
            if len(ch) != 1:
                continue
            if ch in used_cp932 or ch in need or ch in exclude_chars:
                continue
            if ch in seen:
                continue
            if ord(ch) not in cmap:
                continue          # base font must have the glyph to replace
            seen.add(ch)
            candidates.append((ch, bs))

    candidates.sort(key=lambda x: x[1], reverse=True)  # prefer rare kanji
    if len(candidates) < len(need):
        raise RuntimeError(
            "Not enough tunnel slots: need %d, have %d" % (len(need), len(candidates)))

    mapping = {}
    for ch, (slot_ch, bs) in zip(need, candidates):
        mapping[ch] = {
            "cp932": bs.hex(),
            "slot": slot_ch,
            "codepoint": hex(ord(ch)),
        }
    return {"count": len(mapping), "map": mapping}


def build_font(base_font_path, zh_font_path, mapping, out_path,
               face_name=None, fallback_zh_font=None):
    """Create a patched font whose tunnel slots render the target glyphs.

    base_font_path: base Japanese font (provides all other glyphs/metrics).
    zh_font_path  : Chinese font to take glyph outlines from (e.g. simhei).
    face_name     : if given, rename all name-table entries to this string.
                    Use a NEW name to bypass GDI glyph caching.
    """
    if base_font_path.lower().endswith(".ttc"):
        font = TTCollection(base_font_path).fonts[0]
    else:
        font = TTFont(base_font_path)
    cmap = font.getBestCmap()

    zh = TTFont(zh_font_path)
    zh_cmap = zh.getBestCmap()
    zh_gs = zh.getGlyphSet()
    zh2 = fallback_zh_font
    zh2_cmap = zh2_gs = None

    src_gs = font.getGlyphSet()
    mapped = 0
    for ch, info in mapping["map"].items():
        slot_cp = ord(info["slot"])
        if slot_cp not in cmap:
            continue
        dst_cp = ord(ch)
        gname = zh_cmap.get(dst_cp)
        gs = zh_gs
        if gname is None and zh2:
            if zh2_cmap is None:
                f2 = TTFont(zh2, fontNumber=0) if zh2.lower().endswith(".ttc") else TTFont(zh2)
                zh2_cmap = f2.getBestCmap()
                zh2_gs = f2.getGlyphSet()
            gname = zh2_cmap.get(dst_cp)
            gs = zh2_gs
        if gname is None:
            continue
        pen = TTGlyphPen(src_gs)
        rec = RecordingPen()
        gs[gname].draw(rec)
        rec.replay(pen)
        font["glyf"][cmap[slot_cp]] = pen.glyph()
        mapped += 1

    if face_name:
        for rec in font["name"].names:
            if rec.nameID in (1, 3, 4, 6, 16):
                try:
                    rec.string.decode("utf-16-be")
                except Exception:
                    continue
                rec.string = face_name.encode("utf-16-be")
                rec.platformID = 3
                rec.platEncID = 1
                rec.langID = 0x409

    font.flavor = None
    font.save(out_path)
    return mapped


def encode_text(text, mapping):
    """UTF-8 text -> tunnel CP932 byte string."""
    m = {ch: bytes.fromhex(v["cp932"]) for ch, v in mapping["map"].items()}
    out = bytearray()
    for ch in text:
        if ch in m:
            out.extend(m[ch])
        elif ord(ch) < 128:
            out.append(ord(ch))
        else:
            try:
                out.extend(ch.encode("cp932"))
            except Exception:
                pass
    return bytes(out)


def decode_text(data, mapping):
    """tunnel CP932 byte string -> UTF-8 text (for verification)."""
    rev = {bytes.fromhex(v["cp932"]): ch for ch, v in mapping["map"].items()}
    out = []
    i = 0
    while i < len(data):
        if data[i] >= 0x81 and i + 1 < len(data):
            pair = data[i:i + 2]
            out.append(rev.get(pair, pair.decode("cp932", errors="replace")))
            i += 2
        else:
            out.append(chr(data[i]))
            i += 1
    return "".join(out)
