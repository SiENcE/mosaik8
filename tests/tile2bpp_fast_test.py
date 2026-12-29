#!/usr/bin/env python3
"""The SMS / Game Gear 2bpp tile upload draws what GBDK's draws.

The compiler defines `set_tile_2bpp_data` itself (mosaik/codegen/
gbdk_tile2bpp.py: about 1,400 cycles a tile where the port's nibble-map loop
takes 17,000), and only for a program whose nibble maps it can draw. So the
same program with one foreign map named AFTER its picture is finished keeps
GBDK's routine, and the two ROMs must show the same picture: every pixel value,
through all four palette slots, as background tiles and as sprites.

    python tests/tile2bpp_fast_test.py
"""
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import mosaik8_build  # noqa: E402
from mosaik.codegen.gbdk_tile2bpp import plain_map  # noqa: E402
from mosaik.compiler import MosaikCompiler  # noqa: E402

FAILS = []

PROGRAM = """module "main" {
    import "platform.video"
    import "graphics.bkg"
    import "graphics.sprite"
    import "graphics.palette"

    const ART: array[u8, 48] = [
        0x55, 0x33, 0xAA, 0x33, 0x0F, 0xF0, 0xFF, 0x00,
        0x00, 0xFF, 0x3C, 0xC3, 0x81, 0x7E, 0x12, 0x48,
        0x01, 0x00, 0x00, 0x01, 0x80, 0x80, 0xFE, 0x7F,
        0x6D, 0xB6, 0x24, 0x92, 0x11, 0x22, 0xF0, 0x3C,
        0xFF, 0xFF, 0x81, 0xFF, 0xBD, 0xC3, 0xA5, 0xDB,
        0xA5, 0xDB, 0xBD, 0xC3, 0x81, 0xFF, 0xFF, 0xFF
    ]
    const SLOTS: array[u16, 4] = [ 0x3210, 0x7654, 0xBA98, 0xFEDC ]
    var cell: array[u8, 1]

    function main() {
        var s: u8 = 0
        var t: u8 = 0
        while s < 4 {
            palette.set_bkg(s, palette.rgb(248 - s * 60, 240, 240), palette.rgb(60 * s, 160, 80),
                            palette.rgb(200, 60 * s, 60), palette.rgb(0, 0, 60 * s))
            palette.set_sprite(s, palette.rgb(0, 0, 0), palette.rgb(250, 60 * s, 0),
                               palette.rgb(0, 250, 60 * s), palette.rgb(60 * s, 0, 250))
            palette.set_2bpp(SLOTS[s])
            bkg.set_data(100 + s * 3, 3, ART)
            t = 0
            while t < 3 {
                cell[0] = 100 + s * 3 + t
                bkg.set_tiles(8 + t * 2, 4 + s * 2, 1, 1, cell)
                t += 1
            }
            s += 1
        }
        palette.set_2bpp(0x3210)
        sprite.set_data(0, 3, ART)
        palette.set_2bpp(0x7650)
        sprite.set_data(3, 3, ART)
        palette.set_2bpp(0xBA90)
        sprite.set_data(6, 3, ART)
        palette.set_2bpp(0xFED0)
        sprite.set_data(9, 3, ART)
        t = 0
        while t < 12 {
            sprite.set_tile(t, t)
            sprite.move(t, 30 + (t %% 6) * 16, 98 + t / 6 * 18)
            t += 1
        }
        video.enable_lcd()
        video.show_background()
        video.show_sprites()
        %s
        loop {
            video.wait_vblank()
        }
    }
    export main
}
"""
SLOW = "palette.set_2bpp(0x3470)"


def check(cond, what, detail=""):
    print(("  ok   " if cond else "  FAIL ") + what
          + ("" if cond or not detail else "  [%s]" % (detail,)), flush=True)
    if not cond:
        FAILS.append(what)
    return cond


def picture(tmp, arm, line, plat, core):
    folder = os.path.join(tmp, arm + "_" + plat)
    os.makedirs(folder)
    src = os.path.join(folder, "p.mos")
    with open(src, "w", encoding="utf-8") as f:
        f.write(PROGRAM % line)
    r = subprocess.run([sys.executable, os.path.join(ROOT, "mosaik8.py"), "build",
                        "--platform", plat, src], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", cwd=ROOT)
    m = re.search(r"ROM created: (\S+?) \(", r.stdout)
    if r.returncode or not m:
        return (r.stdout + r.stderr)[-500:]
    out = os.path.join(folder, "p.png")
    code = ("import sys; sys.path.insert(0, %r); import retro\nc = retro.Core(%r, %r)\n"
            "c.run(120); c.image().convert('RGB').save(%r); c.close()"
            % (os.path.join(ROOT, "emu", "libretro"), core, m.group(1), out))
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    if r.returncode:
        return r.stderr[-500:]
    from PIL import Image
    return Image.open(out).copy()


def main():
    print("=== tile2bpp_fast_test ===")
    check(all(plain_map(v) for v in (0x3210, 0x7654, 0xBA98, 0xFEDC, 0x7650, 0xBA90, 0xFED0)),
          "the four slots, background and sprite, are plain maps")
    check(not any(plain_map(v) for v in (0x3470, 0x0123, 0x6540, 0x3218, 0xBA94, 0)),
          "any other map is not")
    for plat in ("sms", "gamegear", "gameboy"):
        fast, slow = (MosaikCompiler().compile_program([("p.mos", PROGRAM % s)], platform=plat) for s in ("", SLOW))
        mine = "void set_tile_2bpp_data("
        check((mine in fast) == (plat != "gameboy") and mine not in slow,
              "%s: its own upload only where every map is plain" % plat)
    core = os.path.join(ROOT, "emu", "libretro", "genesis_plus_gx_libretro")
    core += ".dll" if os.path.isfile(core + ".dll") else ".so"
    if not (mosaik8_build.gbdk_available() and os.path.isfile(core)):
        print("  (skip the pictures: no toolchain or libretro core installed)")
    else:
        with tempfile.TemporaryDirectory(prefix="tile2bpp_") as tmp, ThreadPoolExecutor(4) as ex:
            from PIL import ImageChops
            jobs = {(p, a): ex.submit(picture, tmp, a, s, p, core)
                    for p in ("sms", "gamegear") for a, s in (("fast", ""), ("gbdk", SLOW))}
            for p in ("sms", "gamegear"):
                a, b = jobs[(p, "fast")].result(), jobs[(p, "gbdk")].result()
                if isinstance(a, str) or isinstance(b, str):
                    check(False, "%s: both ROMs run" % p, a if isinstance(a, str) else b)
                    continue
                check(len(a.getcolors(100000)) >= 12, "%s: the picture has its colours" % p,
                      len(a.getcolors(100000)))
                check(ImageChops.difference(a, b).getbbox() is None,
                      "%s: the same picture as GBDK's upload" % p)
                if os.environ.get("SHOTS"):
                    a.save(os.path.join(os.environ["SHOTS"], p + ".png"))
    print("ALL PASS" if not FAILS else "%d FAILURE(S)" % len(FAILS))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
