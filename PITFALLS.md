# Pitfalls & Post-mortem

A consolidated record of everything that went wrong while localizing a 2008
AIL-engine title with the JIT tunnel-font method. Each item lists the symptom,
the real cause, and the rule that prevents it. Read this before touching code.

---

## 1. Wrong characters (克**涡**斯 instead of 克劳斯)

**Symptom:** Specific Chinese characters render as unrelated Japanese kanji,
consistently (same wrong glyph every time).

**Cause:** The tunnel map generator assigned slots without deduplication.
1053 target characters mapped to only 691 unique slots; 362 slots were shared
by two different Chinese characters. A code point has one glyph, so the later
one overwrote the earlier.

**Rule:** Slots must be globally unique. Exclude target characters from the
candidate pool, track `seen_slots`, and assert `len(unique_slots) >= len(need)`.

---

## 2. GDI shows stale glyphs even though the font file is correct

**Symptom:** The font renders correctly in FreeType/PIL, but the game shows
wrong glyphs. Reinstalling the same-named font and editing the registry path
changes nothing.

**Cause:** Windows GDI caches glyphs **by font face name**. Within a session,
`CreateFont("AILTunnel")` keeps returning cached glyphs from the first font
loaded under that name.

**Rule:** When you change a tunnel font's glyphs, give it a NEW face name
(e.g. `AILTunnelV2`), patch the exe's embedded font-name string, and register
the new name. Log off/on once so the session reloads it.
Note: local GDI *simulation* via `CreateFontA` can be misleading if the font
isn't actually selected (`GetTextFaceA` returns empty). Trust real-game runs.

---

## 3. Silent crash / "scenario decode error" / DIV_ZERO at a fixed address

**Symptom:** Game crashes with no dialog, or shows a "scenario code decode
error" popup; minidump exception code `0xC0000094` (divide by zero) at a fixed
exe address in the scenario decoder.

**Root cause (the big one):** The engine performs layout/count arithmetic that
is sensitive to the **string-table size and structure**. Any of these crashed:
- rebuilding the string table (changing `strsz`)
- appending translations to the table (increasing total length)
- translating segment-0 scene labels (engine-internal tags)
- dropping engine control codes such as `?K`

Only **length-preserving in-place replacement** (every segment keeps its exact
byte length; header, offsets and command area byte-identical) was stable.

**Rule:** Never change the table size. Overwrite each segment in place, padding
with `0x20` and shrinking punctuation when the translation is longer. Verify
that command area + offset table + header are byte-for-byte identical to the
original after injection.

---

## 4. Text missing / blank dialogue after in-place injection

**Symptom:** No crashes, but dialogue boxes are partly empty or truncated.

**Causes (two):**
1. The encoder silently dropped any non-ASCII char not in the tunnel map
   (e.g. Japanese kept verbatim in segment 0) -> those segments became spaces.
2. Chinese translations were often LONGER than the Japanese source; naive
   `text[:L]` byte truncation cut double-byte characters mid-sequence.

**Rule:** For unmapped non-ASCII chars, fall back to `char.encode("cp932")`.
Shrink punctuation (`……` -> `…`, `——` -> `—`) before truncating, and only
truncate on character boundaries.

---

## 5. "Insert game disk" when path contains non-ASCII characters

**Symptom:** A fully legal, complete install prompts for the CD when placed
under a path containing Japanese/Chinese folder names.

**Cause:** The exe imports `RegOpenKeyExA` / `RegQueryValueExA` (ANSI, not
Unicode). It reads the registry `dir` value through the system ANSI code page;
non-ASCII path characters become `?` and the data path resolves to nothing.

**Rule:** Point the no-CD registry `dir` at an **ASCII-only path**. Create a
directory junction at the drive root (e.g. `C:\AinsworthData`) that targets the
real install folder, and write the junction path into the registry. (Verify
which registry API the exe uses by counting `RegQueryValueExA` vs `...W`.)

---

## 6. Launcher starts the WRONG executable

**Symptom:** Patched game still shows slot characters (as if the font wasn't
installed), even though the font file, registry, and exe name all check out.

**Cause:** The folder contained two game exes: the original `エインズ.exe` and
the patch's `game_patch.exe`. The launcher looped over `*.exe`, excluded only
the tool executables, and picked the LAST match: the unpatched original. The
install script had written the patch to `game_patch.exe` instead of overwriting
the original, because it failed to exclude its own output from the search.

**Rule:** Keep exactly ONE game exe in the folder. Overwrite the original exe
in place. If you dynamically search for an exe, exclude patch artifacts too.
When symptoms look like "font not loaded", first confirm *which file actually
ran*.

---

## 7. .bat files with Japanese text break under a Chinese code page

**Symptom:** A launcher bat containing a Japanese exe filename fails to find
the file on a Chinese-locale Windows.

**Cause:** cmd reads bat files using the system code page (GBK/936); UTF-8
Japanese bytes are decoded as garbage.

**Rule:** Keep `.bat` files pure ASCII. Put any non-ASCII path logic in a
PowerShell script (`-ExecutionPolicy Bypass -File`), which is Unicode-native.
If you must spell a Japanese name in PowerShell, use `[char]0x....` escapes so
the source stays ASCII.

---

## 8. Over-rewriting offset references

**Symptom:** Scene labels fail to decode, text disappears, CG-related errors.

**Cause:** injecting "all matches" of an offset value inside the offset table
(333 rewrites) corrupted the engine's code data. The community `ParseSall.py`
only rewrites the FIRST match with `offset > previous`, because the rest are
coincidental byte patterns, not genuine references.

**Rule:** In the offset table region only, rewrite exactly one reference per
segment: the first match after the previous one, with the preceding byte in
`{0, 1, 110}`. Never search the whole file (that also hits the command area).

---

## 9. General debugging discipline

- Read the minidump exception code first (`MDMP` stream type 6). A fixed
  address across all dumps means one deterministic bug, not random memory.
- Bisect to find the culprit: script level, then segment level.
- Always diff your patched binary against the pristine original at the byte
  level; "it loads" is not proof of correctness.
- Keep a pristine backup as the injection BASE. Rebuilding from an already
  patched file compounds errors.
- A symptom's surface (wrong glyphs) often isn't its cause (wrong exe launched).
  Verify the simplest preconditions before deep reverse engineering.
