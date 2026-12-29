#!/usr/bin/env python3
"""A box over the cells a small room does not cover goes away when it closes.

The SMS and the Game Gear plot a box into the room's own tilemap, at the
bottom of the SCREEN, and close it by painting the room again
(`rooms.redraw_rows`). A room smaller than the screen has no cells there: a
20x18 room (a Game Boy screen, what New Project starts with) covers rows 0..17
of the SMS's 24 and the box is on rows 21..23, so its text stayed for good.
The generated `redraw_rows` now blanks the box's cells outside the room first,
the same cells the room load blanks.

On copies of vm-uiscroll, which waits, opens one box and never moves without
input, so the frame before the box and the frame after the dismiss must be the
SAME picture; the frame with the box up is the control. Three rooms: 20x18
(painted, too low and too narrow), 20x24 (painted, too narrow only, under a text
that runs past column 20) and the sample's own 64x18, which is streamed: its
refill rewrites the whole width of the rows, so it was right before and must stay.

    python tests/box_outside_room_test.py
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
import mosaik_scenes  # noqa: E402
import mosaik_vm  # noqa: E402

SAMPLE = os.path.join(ROOT, "projects", "vm-uiscroll")
FAILS = []


def check(cond, what, detail=""):
    print(("  ok   " if cond else "  FAIL ") + what + ("" if cond or not detail else "  [%s]" % (detail,)))
    if not cond:
        FAILS.append(what)
    return cond


def _core():
    for ext in (".dll", ".so"):
        p = os.path.join(ROOT, "emu", "libretro", "genesis_plus_gx_libretro" + ext)
        if os.path.isfile(p):
            return p
    return None


def fixture(tmp, name, size=None, letterbox=False, text=None):
    """A copy of the sample, its room cut to ``size`` (columns, rows)."""
    dst = os.path.join(tmp, name)
    shutil.copytree(SAMPLE, dst, ignore=shutil.ignore_patterns("build", "__pycache__"))
    path = os.path.join(dst, "assets", "world.toml")
    world = toml.load(path)
    if size:
        w, h = size
        for scene in world["scene"]:
            for key in ("map", "collision"):
                if key in scene:
                    rows = [row[:w] for row in scene[key]]
                    scene[key] = [rows[r % len(rows)] for r in range(h)]
            scene.pop("map_w", None)
            scene.pop("map_h", None)
            for ob in scene.get("object", []):
                ob["x"], ob["y"] = min(ob["x"], w * 8 - 16), min(ob["y"], h * 8 - 16)
        world["world"].update(map_w=w, map_h=h)
        with open(path, "w", encoding="utf-8") as f:
            f.write(toml.dumps(world))
    if text:
        script = os.path.join(dst, "scripts", "main.evt.toml")
        with open(script, encoding="utf-8") as f:
            events = f.read()
        assert "SCROLL HOLD TEST" in events
        with open(script, "w", encoding="utf-8") as f:
            f.write(events.replace("SCROLL HOLD TEST", text))
        with open(os.path.join(dst, "src", "scripts.mos"), "w", encoding="utf-8") as f:
            f.write(mosaik_vm.compile_path(os.path.join(dst, "scripts")).to_scripts_mos())
    if letterbox:
        studio = os.path.join(dst, "studio.toml")
        with open(studio, encoding="utf-8") as f:
            text = f.read()
        with open(studio, "w", encoding="utf-8") as f:
            f.write(text.replace("[scenes]\n", "[scenes]\nletterbox = true\n", 1))
    data, base = mosaik_scenes.load_world(path)
    with open(os.path.join(dst, "src", "scenes.mos"), "w", encoding="utf-8") as f:
        f.write(mosaik_scenes.core.transpile(data, base))
    mosaik_vm.generate_rooms(dst)
    return dst


def redraw_rows(dst):
    with open(os.path.join(dst, "src", "rooms.mos"), encoding="utf-8") as f:
        src = f.read()
    return src[src.index("function redraw_rows("):].split("\n        }\n", 1)[0]


def play(dst, plat, ext, core, tmp):
    """(before, box up, after the dismiss) as pictures, or the build's output."""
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
            "c.run(150); shot(0); c.run(750); shot(1)\n"
            "c.press('A'); c.run(20); c.press(); c.run(180); shot(2); c.close()"
            % (os.path.join(ROOT, "emu", "libretro"), core, rom, out))
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=300)
    if r.returncode:
        return r.stderr[-600:]
    from PIL import Image
    return [Image.open(out % i).copy() for i in range(3)]


def main():
    print("=== box_outside_room_test ===")
    tmp = tempfile.mkdtemp(prefix="boxout_")
    try:
        rooms = {"64x18": fixture(tmp, "wide"), "20x18": fixture(tmp, "small", (20, 18)),
                 "20x24": fixture(tmp, "narrow", (20, 24),
                                   text="A TEXT THAT IS 28 LONG, SEE?")}
        for name, dst in rooms.items():
            body = redraw_rows(dst)
            check(body.count("text.clear_area(") == 2, "%s: the close blanks outside the room" % name)
            paint = body.find("scenes.map_tile(")
            check(0 < body.rfind("text.clear_area(") < paint, "%s: ...before it draws the room" % name)
        check("clear_area" not in redraw_rows(fixture(tmp, "big", (32, 28))),
              "a room no console's screen is larger than: nothing added")
        check("clear_area" not in redraw_rows(fixture(tmp, "boxed", (20, 18), letterbox=True)),
              "letterboxed (the box is inside the room): nothing added")
        core = _core()
        if not (mosaik8_build.gbdk_available() and core):
            print("  (skip: GBDK or the genesis_plus_gx core not installed)")
        else:
            jobs = [(name, dst, plat, ext) for name, dst in rooms.items()
                    for plat, ext in (("sms", ".sms"), ("gamegear", ".gg"))]
            with ThreadPoolExecutor(max_workers=3) as pool:
                shots = list(pool.map(lambda j: play(j[1], j[2], j[3], core, tmp), jobs))
            for (name, _dst, plat, _ext), got in zip(jobs, shots):
                what = "%s on %s: " % (name, plat)
                if not check(isinstance(got, list), what + "builds and runs", got):
                    continue
                before, up, after = got
                check(before.tobytes() != up.tobytes(), what + "the box opens (control)")
                check(before.tobytes() == after.tobytes(), what + "the box is gone without a trace")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("\n%s" % ("ALL PASS" if not FAILS else "%d FAILED" % len(FAILS)))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
