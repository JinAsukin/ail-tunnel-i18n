# ail-tunnel-i18n

A reusable toolkit for localizing games built on the **AIL engine** (the same
engine behind `エインズワースの魔物たち`, 2008), which hardcodes Shift-JIS /
CP932 and therefore cannot display arbitrary Unicode.

It implements a **JIT tunnel-font** approach: store Chinese text in unused
CP932 code points, then patch a Japanese font so those code points render the
Chinese glyphs. The game sees legal CP932; the player sees Chinese.

> Read **[PITFALLS.md](PITFALLS.md)** before using this. It documents the
> non-obvious engine constraints that cost the most time to discover.

## Why this approach

| Constraint | Consequence |
|---|---|
| Engine only understands CP932 bytes | Cannot write UTF-8 Chinese into scripts |
| Engine reads `dir` via ANSI APIs | Install path must be ASCII-only (use a junction) |
| String-table size/layout is load-bearing | Injection must be **length-preserving in-place** |
| GDI caches glyphs by face name | Renamed font after glyph changes (`...V2`) |
| Internal tags / control codes | Never translate segment-0 labels or `?K` |

## Pipeline

```
1. extract + parse original sall.snl
        (community: ParseSall.py / ExAil.py)

2. translations.json  --[build map]-->  tunnel_map.json
        map each non-CP932 char to a unique free CP932 slot

3. tunnel_map + base Japanese font + Chinese font
        --[build font]-->  AILTunnelV2.ttf
        patch slot glyphs; give a NEW face name

4. original sall.snl + translations + map
        --[inject in-place]-->  patched sall.snl
        same byte lengths, same offsets, same header

5. verify: command area / offset table / header byte-identical to original

6. install: register font (plain filename), patch exe font name,
    set no-CD key with an ASCII-only dir (junction), log off/on once
```

## Install

```bash
pip install fonttools
# (no other runtime dependencies; Python 3.8+)
```

## Usage

Translation file format:

```json
{
  "data": [
    {
      "file": "sall#00045",
      "entries": [
        {"i": 0, "j": "森の中の館", "z": "森林中的宅邸"},
        {"i": 3, "j": "あの木を過ぎたら…", "z": "走过那棵树…"}
      ]
    }
  ]
}
```

Build the tunnel map (needs the base Japanese font to validate slots):

```bash
python -m ail_tunnel.cli map \
  --text translations.json \
  --base-font /usr/share/fonts/msgothic.ttc \
  --out tunnel_map.json
```

Build the patched font:

```bash
python -m ail_tunnel.cli font \
  --base-font /usr/share/fonts/msgothic.ttc \
  --zh-font  /usr/share/fonts/simhei.ttf \
  --map tunnel_map.json \
  --out AILTunnelV2.ttf \
  --name AILTunnelV2
```

Inject translations (length-preserving; requires the unpacked sall index):

```bash
python -m ail_tunnel.cli inject \
  --original sall.snl \
  --translation translations.json \
  --map tunnel_map.json \
  --index index.json \
  --out sall.patched.snl
```

Verify structure and inspect a crash dump:

```bash
python -m ail_tunnel.cli verify --original sall.snl --patched sall.patched.snl
python -m ail_tunnel.cli dump --dmp game.crash.dmp
```

## Module overview

- `ail_tunnel/sall.py` — archive/script parsing, LZSS variant, segment split,
  community-compatible reference locator.
- `ail_tunnel/tunnel.py` — unique-slot map generation, glyph patching, tunnel
  encode/decode.
- `ail_tunnel/inject.py` — length-preserving in-place injector + structure
  verifier.
- `ail_tunnel/diagnose.py` — minidump exception reader, exe font-name patcher.
- `ail_tunnel/cli.py` — command line wrapper.

## Engine compatibility

Tested on the AIL engine build used by `エインズワースの魔物たち`. The container
format and LZSS variant are shared across a family of AIL titles; adapt the
font paths and index generation for other games. Always verify byte-level
structure against the original before shipping.

## Credits

- [HOKORISAMA/AILSOFT-AIL-Engine-Tools](https://github.com/HOKORISAMA/AILSOFT-AIL-Engine-Tools)
  — `ParseSall.py`, `CrSall.py`, `PkSall.cs`, `Lzss.cs`. The offset-reference
  logic here follows their research. Please star that repository.
- fontTools for glyph manipulation.

## License

GPL-3.0-or-later. See [LICENSE](LICENSE).
