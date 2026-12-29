#!/usr/bin/env python3
"""The frames of animated background tiles leave the scenes module's code bank.

Under `[build] code_banks` the scenes module is one 16 KB ROM bank, and every
frame of every `[[scene.animated_tile]]` used to sit in it beside the module's
own code: 32 KB of frames did not link (`BK16 overflows` on the PC Engine).
Data that is only ever uploaded (`bkg.set_data(first, count, ARRAY)`) now goes
into data banks once it is 4 KB or more, read by the resident, bank-neutral
`gbs_bkg_data_far`.

A copy of vm-bganim whose room holds 64 tiles that change together, 32 frames
of them: it must build, and on screen all 64 tiles must show ONE frame of the
picture they came from, and the frame must advance.

    python tests/anim_frames_bank_test.py
"""
import functools
import os
import random
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

import toml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import mosaik8_build  # noqa: E402
import mosaik_assets  # noqa: E402
import mosaik_scenes  # noqa: E402
import mosaik_vm  # noqa: E402

CONSOLES = {"sms": (".sms", "genesis_plus_gx"), "pce": (".pce", "mednafen_pce_fast"),
            "gameboy": (".gb", None)}
N, FRAMES, COLS = 64, 32, 16
FAILS = []


def check(cond, what, detail=""):
    print(("  ok   " if cond else "  FAIL ") + what
          + ("" if cond or not detail else "  [%s]" % (detail,)), flush=True)
    if not cond:
        FAILS.append(what)
    return cond


@functools.lru_cache(None)
def tile(k, t):
    """Tile t of frame k: 4 x 4 blocks of two pixels, unlike any other."""
    r = random.Random(k * 1000 + t)
    b = [[r.randrange(4) for _ in range(4)] for _ in range(4)]
    return [[b[y // 2][x // 2] for x in range(8)] for y in range(8)]


def fixture(tmp, frames):
    dst = os.path.join(tmp, "p%d" % frames)
    shutil.copytree(os.path.join(ROOT, "projects", "vm-bganim"), dst,
                    ignore=shutil.ignore_patterns("build", "__pycache__"))
    rows = [[0] * (COLS * 8) for _ in range(frames * N // COLS * 8)]
    for k in range(frames):
        for t in range(N):
            i = k * N + t
            for y, line in enumerate(tile(k, t)):
                rows[i // COLS * 8 + y][i % COLS * 8:i % COLS * 8 + 8] = line
    pal = [(255, 255, 255), (170, 170, 170), (85, 85, 85), (0, 0, 0)]
    mosaik_assets.write_png_indexed(os.path.join(dst, "assets", "frames.png"),
                                    len(rows[0]), len(rows), rows, pal)
    mosaik_assets.write_png_indexed(os.path.join(dst, "assets", "tiles.png"),
                                    COLS * 8, (N // COLS + 1) * 8,
                                    [[0] * (COLS * 8)] * ((N // COLS + 1) * 8), pal)
    path = os.path.join(dst, "assets", "world.toml")
    world = toml.load(path)
    world.pop("animated_tile")         # the sample's own, world-wide form
    sc = world["scene"][0]
    sc["map"] = [[1 + (r - 2) * COLS + c - 2 if 2 <= r < 2 + N // COLS and 2 <= c < 2 + COLS
                  else 0 for c in range(20)] for r in range(18)]
    sc["collision"] = [[0] * 20 for _ in range(18)]
    sc["object"] = [dict(o, x=80, y=120) for o in sc["object"] if o["kind"] == "player"]
    sc["animated_tile"] = [{"name": "wall", "tile": 1, "count": N, "period": 24,
                            "png": "frames.png", "frames": [k * N for k in range(frames)]}]
    with open(path, "w", encoding="utf-8") as f:
        f.write(toml.dumps(world))
    with open(os.path.join(dst, "scripts", "main.evt.toml"), "w", encoding="utf-8") as f:
        f.write('[[script]]\nname = "main"\nevents = [ { event = "stop" } ]\n')
    toml_path = os.path.join(dst, "mosaik.toml")
    with open(toml_path, encoding="utf-8") as f:
        text = f.read()
    with open(toml_path, "w", encoding="utf-8") as f:
        f.write(text.replace("[build]\n", '[build]\ncode_banks = %s\n'
                             % str(list(mosaik8_build.AUTO_CODE_BANKS)).replace("'", '"'), 1))
    data, base = mosaik_scenes.load_world(path)
    with open(os.path.join(dst, "src", "scenes.mos"), "w", encoding="utf-8") as f:
        f.write(mosaik_scenes.core.transpile(data, base))
    for cmd in (["-m", "mosaik_vm", os.path.join(dst, "scripts"), "-o",
                 os.path.join(dst, "src", "scripts.mos")],):
        subprocess.run([sys.executable] + cmd, cwd=ROOT, check=True, capture_output=True)
    mosaik_vm.generate_rooms(dst)
    return dst


def build(dst, plat):
    r = subprocess.run([sys.executable, os.path.join(ROOT, "mosaik8.py"), "build",
                        "--platform", plat, dst], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", cwd=ROOT)
    rom = os.path.join(dst, "build", plat, "vm-bganim" + CONSOLES[plat][0])
    src = ""
    folder = os.path.join(dst, "build", plat)
    for n in sorted(os.listdir(folder)) if os.path.isdir(folder) else ():
        if n.endswith(".c"):
            with open(os.path.join(folder, n), encoding="utf-8") as f:
                src += f.read()
    return (rom if r.returncode == 0 and os.path.isfile(rom) else None,
            r.stdout + r.stderr, src)


def pictures(rom, plat, tmp):
    """The 20 x 18 room at three moments (grey levels), one ROM per process."""
    out = os.path.join(tmp, plat + "_%d.png")
    if plat == "gameboy":
        code = ("from pyboy import PyBoy\np = PyBoy(%r, window='null')\n"
                "for i in range(3):\n    p.tick(200 if i == 0 else 60, True)\n"
                "    p.screen.image.convert('RGB').save(%r %% i)\np.stop(save=False)"
                % (rom, out))
    else:
        core = os.path.join(ROOT, "emu", "libretro", CONSOLES[plat][1] + "_libretro")
        core += ".dll" if os.path.isfile(core + ".dll") else ".so"
        code = ("import sys; sys.path.insert(0, %r); import retro\nc = retro.Core(%r, %r)\n"
                "for i in range(3):\n    c.run(200 if i == 0 else 60)\n"
                "    c.image().convert('RGB').save(%r %% i)\nc.close()"
                % (os.path.join(ROOT, "emu", "libretro"), core, rom, out))
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=300)
    if r.returncode:
        return r.stderr[-600:]
    from PIL import Image
    return [Image.open(out % i).copy() for i in range(3)]


def frame_shown(img, x0, y0):
    """The frame all 64 tiles show, or None. Colours are compared as a
    one-to-one renaming, so no console's palette matters."""
    for k in range(FRAMES):
        names = {}
        for t in range(N):
            want = tile(k, t)
            bx, by = x0 + (2 + t % COLS) * 8, y0 + (2 + t // COLS) * 8
            if any(names.setdefault(want[y][x], img.getpixel((bx + x, by + y)))
                   != img.getpixel((bx + x, by + y)) for y in range(0, 8, 2)
                   for x in range(0, 8, 2)):
                break
        else:
            if len(set(names.values())) == 4:
                return k
    return None


def installed(plat):
    if plat == "pce" and not mosaik8_build.cc65_available():
        return False
    if plat != "pce" and not mosaik8_build.gbdk_available():
        return False
    if plat == "gameboy":
        try:
            import pyboy  # noqa: F401
        except ImportError:
            return False
        return True
    base = os.path.join(ROOT, "emu", "libretro", CONSOLES[plat][1] + "_libretro")
    return os.path.isfile(base + ".dll") or os.path.isfile(base + ".so")


def main():
    print("=== anim_frames_bank_test ===")
    plats = [p for p in CONSOLES if installed(p)]
    if not plats:
        print("  (skip: no toolchain or emulator core installed)")
        return 0
    tmp = tempfile.mkdtemp(prefix="animbank_")
    try:
        big, small = fixture(tmp, FRAMES), fixture(tmp, 2)

        def one(plat):
            rom, log, src = build(big, plat)
            return plat, rom, log, src, pictures(rom, plat, tmp) if rom else None
        with ThreadPoolExecutor(len(plats) + 1) as ex:
            tiny = ex.submit(build, small, plats[0])
            for plat, rom, log, src, pics in ex.map(one, plats):
                if not check(rom, "%s: %d KB of frames build" % (plat, N * FRAMES * 16 // 1024),
                             log[-400:]):
                    continue
                check("gbs_bkg_data_far(" in src, "%s: uploaded through the far read" % plat)
                if not check(isinstance(pics, list), "%s: the ROM runs" % plat, pics):
                    continue
                w, h = pics[0].size
                spots = {"gameboy": (0, 0)}.get(plat)
                got = []
                for img in pics:
                    hit = None
                    # the room's corner on the screen: the console's border
                    for y0 in ([spots[1]] if spots else range(0, h - 47)):
                        for x0 in ([spots[0]] if spots else range(0, 17, 8)):
                            hit = frame_shown(img, x0, y0)
                            if hit is not None:
                                break
                        if hit is not None:
                            break
                    got.append(hit)
                check(None not in got, "%s: all %d tiles show one frame" % (plat, N), got)
                check(len(set(got)) == 3, "%s: the frames advance" % plat, got)
            rom, log, src = tiny.result()
            check(rom and "gbs_bkg_data_far(" not in src,
                  "2 KB of frames stay in the module's bank (no helper)", log[-300:])
    finally:
        if os.environ.get("KEEP"):
            print("  kept", tmp)
        else:
            shutil.rmtree(tmp, ignore_errors=True)
    print("ALL PASS" if not FAILS else "%d FAILURE(S)" % len(FAILS))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
