"""Command line entry points.

  python -m ail_tunnel.cli map      --text translations.json --base-font msgothic.ttc --out map.json
  python -m ail_tunnel.cli font     --base-font msgothic.ttc --zh-font simhei.ttf --map map.json --out AILTunnelV2.ttf --name AILTunnelV2
  python -m ail_tunnel.cli inject   --original sall.snl --translation translations.json --map map.json --index index.json --out sall.patched.snl
  python -m ail_tunnel.cli verify   --original sall.snl --patched sall.patched.snl
  python -m ail_tunnel.cli dump     --dmp crash.dmp
"""
import argparse
import json
import sys

from . import sall, tunnel, inject, diagnose


def cmd_map(args):
    full = json.load(open(args.text, encoding="utf-8"))
    # accept either {"data":[...]} or a plain string / list of strings
    if isinstance(full, dict) and "data" in full:
        text = "".join(e.get("z", "") for s in full["data"] for e in s.get("entries", []))
    elif isinstance(full, list):
        text = "".join(full)
    else:
        text = str(full)
    result = tunnel.build_map(text, args.base_font)
    json.dump(result, open(args.out, "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print("mapped %d chars -> %s" % (result["count"], args.out))


def cmd_font(args):
    mapping = json.load(open(args.map, encoding="utf-8"))
    n = tunnel.build_font(args.base_font, args.zh_font, mapping, args.out,
                          face_name=args.name, fallback_zh_font=args.fallback)
    print("patched %d glyphs -> %s" % (n, args.out))


def cmd_inject(args):
    stats = inject.inject(args.original, args.translation, args.map,
                          args.index, args.out)
    print("patched scripts:", stats["scripts_patched"])
    print("segments shrunk:", stats["segments_shrunk"])
    checked = inject.verify_structure(args.original, args.out)
    print("structure verified (%d scripts): OK" % checked)


def cmd_verify(args):
    checked = inject.verify_structure(args.original, args.patched)
    print("structure identical for %d scripts: OK" % checked)


def cmd_dump(args):
    r = diagnose.read_minidump_exception(args.dmp)
    if r is None:
        print("no exception stream found")
    else:
        code, addr, label = r
        print("exception: %s (0x%08X) at 0x%08X" % (label, code, addr))


def main(argv=None):
    p = argparse.ArgumentParser(prog="ail_tunnel", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)

    m = sub.add_parser("map", help="build tunnel codepoint map")
    m.add_argument("--text", required=True)
    m.add_argument("--base-font", required=True)
    m.add_argument("--out", required=True)
    m.set_defaults(func=cmd_map)

    f = sub.add_parser("font", help="build patched tunnel font")
    f.add_argument("--base-font", required=True)
    f.add_argument("--zh-font", required=True)
    f.add_argument("--map", required=True)
    f.add_argument("--out", required=True)
    f.add_argument("--name", default=None, help="new face name (bypass GDI cache)")
    f.add_argument("--fallback", default=None, help="fallback Chinese font")
    f.set_defaults(func=cmd_font)

    i = sub.add_parser("inject", help="length-preserving in-place injection")
    i.add_argument("--original", required=True)
    i.add_argument("--translation", required=True)
    i.add_argument("--map", required=True)
    i.add_argument("--index", required=True)
    i.add_argument("--out", required=True)
    i.set_defaults(func=cmd_inject)

    v = sub.add_parser("verify", help="verify structure unchanged")
    v.add_argument("--original", required=True)
    v.add_argument("--patched", required=True)
    v.set_defaults(func=cmd_verify)

    d = sub.add_parser("dump", help="read exception from a minidump")
    d.add_argument("--dmp", required=True)
    d.set_defaults(func=cmd_dump)

    args = p.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
