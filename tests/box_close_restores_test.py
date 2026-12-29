#!/usr/bin/env python3
"""A closed text box leaves the room as it was, on every console that draws the
box INTO the room.

The SMS, the Game Gear and the PC Engine have no window layer: a box is plotted
into the room's own tile map and the close has to draw the room again. Two
faults showed only in a real game (reported 2026-12-28):

  * the room is WIDER than 32 columns and the camera stands DOWN in it: the
    row-band repaint took the box's row on the SCREEN for a row of the MAP, so
    it repaired the wrong rows and most of the box stayed;
  * the PC Engine registered no repaint at all, so every box left a blank band.

On copies of vm-uiscroll (it waits, opens one box, and nothing moves without
input) the frame before the box and the frame after the dismiss must be the
SAME picture; the frame with the box up is the control. Every tile row of the
room differs from its neighbours, so a repair that is one row off is seen.

    python tests/box_close_restores_test.py [room ...]
"""
import os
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

SAMPLE = os.path.join(ROOT, "projects", "vm-uiscroll")
CONSOLES = {"sms": (".sms", "genesis_plus_gx"), "gamegear": (".gg", "genesis_plus_gx"),
            "pce": (".pce", "mednafen_pce_fast")}
#: name -> (columns, rows, scene type, the player's y in the room)
ROOMS = {"low": (64, 28, "platform", 200),       # wide, the camera at its lowest
         "top": (64, 18, "topdown", 64),         # wide, no vertical camera
         "roam": (48, 40, "topdown", 240),       # streams both ways
         "painted": (32, 28, "topdown", 200),    # drawn once
         "small": (20, 18, "topdown", 64)}       # smaller than the screen
FAILS = []


def check(cond, what, detail=""):
    print(("  ok   " if cond else "  FAIL ") + what
          + ("" if cond or not detail else "  [%s]" % (detail,)), flush=True)
    if not cond:
        FAILS.append(what)
    return cond


def _core(name):
    for ext in (".dll", ".so"):
        p = os.path.join(ROOT, "emu", "libretro", name + "_libretro" + ext)
        if os.path.isfile(p):
            return p
    return None


def fixture(tmp, name):
    w, h, stype, py = ROOMS[name]
    dst = os.path.join(tmp, name)
    shutil.copytree(SAMPLE, dst, ignore=shutil.ignore_patterns("build", "__pycache__"))
    path = os.path.join(dst, "assets", "world.toml")
    world = toml.load(path)
    sc = world["scene"][0]
    n = 7                       # seven tiles, tile k with k + 1 dark lines
    mosaik_assets.write_png_indexed(
        os.path.join(dst, "assets", "tiles.png"), 8 * n, 8,
        [[3 if y <= x // 8 else (x // 8) % 2 for x in range(8 * n)] for y in range(8)],
        [(255, 255, 255), (170, 170, 170), (85, 85, 85), (0, 0, 0)])
    sc["map"] = [[(c // 2 + r + r // n) % n for c in range(w)] for r in range(h)]
    floor = (py + 16) // 8
    sc["collision"] = [[1 if r >= floor and stype == "platform" else 0
                        for _ in range(w)] for r in range(h)]
    for key in ("map_w", "map_h"):
        sc.pop(key, None)
    if stype != "topdown":
        sc["scene_type"] = stype
    sc["object"] = [dict(o, x=w * 4, y=py) for o in sc["object"] if o["kind"] == "player"]
    world["world"].update(map_w=w, map_h=h)
    with open(path, "w", encoding="utf-8") as f:
        f.write(toml.dumps(world))
    data, base = mosaik_scenes.load_world(path)
    with open(os.path.join(dst, "src", "scenes.mos"), "w", encoding="utf-8") as f:
        f.write(mosaik_scenes.core.transpile(data, base))
    mosaik_vm.generate_rooms(dst)
    return dst


def play(dst, plat, tmp):
    """(before, box up, after the dismiss) as pictures, or the build's output."""
    ext, core = CONSOLES[plat]
    r = subprocess.run([sys.executable, os.path.join(ROOT, "mosaik8.py"), "build",
                        "--platform", plat, dst], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", cwd=ROOT)
    rom = os.path.join(dst, "build", plat, "vm-uiscroll" + ext)
    if r.returncode or not os.path.isfile(rom):
        return (r.stdout + r.stderr)[-600:]
    out = os.path.join(tmp, "%s_%s_%%d.png" % (os.path.basename(dst), plat))
    # one ROM per process (retro.Core)
    code = ("import sys; sys.path.insert(0, %r); import retro\nc = retro.Core(%r, %r)\n"
            "def shot(i): c.image().convert('RGB').save(%r %% i)\n"
            "c.run(190); shot(0); c.run(710); shot(1)\n"
            "c.press('A'); c.run(20); c.press(); c.run(180); shot(2); c.close()"
            % (os.path.join(ROOT, "emu", "libretro"), _core(core), rom, out))
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=300)
    if r.returncode:
        return r.stderr[-600:]
    from PIL import Image
    return [Image.open(out % i).copy() for i in range(3)]


def main(only=()):
    print("=== box_close_restores_test ===")
    tmp = tempfile.mkdtemp(prefix="boxclose_")
    from PIL import ImageChops
    try:
        need = {"pce": mosaik8_build.cc65_available()}
        plats = [p for p, (_e, core) in CONSOLES.items()
                 if _core(core) and need.get(p, mosaik8_build.gbdk_available())]
        if not plats:
            print("  (skip: no toolchain or libretro core installed)")
            return 0
        rooms = {name: fixture(tmp, name) for name in ROOMS if not only or name in only}
        jobs = [(name, dst, p) for name, dst in rooms.items() for p in plats]
        with ThreadPoolExecutor(max_workers=4) as pool:
            shots = list(pool.map(lambda j: play(j[1], j[2], tmp), jobs))
        for (name, _dst, plat), got in zip(jobs, shots):
            what = "%s on %s: " % (name, plat)
            if not check(isinstance(got, list), what + "builds and runs", got):
                continue
            before, up, after = got
            diff = ImageChops.difference(before, up).getbbox()
            check(diff and diff[2] - diff[0] >= 120, what + "the box opens (control)", diff)
            check(before.tobytes() == after.tobytes(), what + "the box is gone without a trace")
            if os.environ.get("BOX_SHOTS"):
                for i, im in enumerate(got):
                    im.save(os.path.join(os.environ["BOX_SHOTS"], "%s_%s_%d.png" % (name, plat, i)))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("\n%s" % ("ALL PASS" if not FAILS else "%d FAILED" % len(FAILS)))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
