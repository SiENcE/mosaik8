#!/usr/bin/env python3
"""Shots, changed walls and a room change, seen on the SCREEN of the consoles
that are not a Game Boy (SMS, Game Gear, PC Engine, Atari Lynx).

One world, played by a script that waits and one held button:

  * a shot strikes the actor in its way (On Hit hides it). On the SMS / Game
    Gear the hit rectangle once arrived with a foreign high byte, so a shot
    flew through its target in one room and struck in the next;
  * a shot with `walls` ends at a wall `set_collision` put there, and the actor
    behind that wall stays; the player walks up to the wall and stands;
  * a fading room change shows nothing of the old room: on the SMS / Game Gear
    the old figures stood in the new room through the whole fade-in, because
    the sprite table was held until the first game frame after it.

    python tests/shot_wall_room_change_test.py [console ...]
"""
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import mosaik8_build  # noqa: E402
import vm_fixture  # noqa: E402

CONSOLES = {"sms": "genesis_plus_gx", "gamegear": "genesis_plus_gx",
            "pce": "mednafen_pce_fast", "lynx": "handy"}
W, H = 20, 12               # every console here shows the whole room
GATE = 14                   # the column set_collision closes
STAND = GATE * 8 - 8        # where the player stands when it is shut
#: where the room's top left corner is on the core's picture
ORIGIN = {"pce": (0, 11)}
#: the consoles whose room load ramps in a world without palettes
FADES = ("sms", "gamegear")
FAILS = []


def check(cond, what, detail=""):
    print(("  ok   " if cond else "  FAIL ") + what
          + ("" if cond or not detail else "  [%s]" % (detail,)), flush=True)
    if not cond:
        FAILS.append(what)
    return cond


def scene(name, tile, init, objects):
    clear = [[0] * W for _ in range(H)]
    # row 0 tells the rooms apart on a picture
    picture = [[tile] * W] + [[0] * W for _ in range(H - 1)]
    return ('[[scene]]\nname = "%s"\nscene_type = "topdown"\nmap = %s\ncollision = %s\n'
            'on_init = "%s"\n' % (name, vm_fixture.grid(picture), vm_fixture.grid(clear), init)
            + "".join('[[scene.object]]\nkind = "%s"\nx = %d\ny = %d\n%s' % o for o in objects))


WORLD = ('[world]\nmodule = "scenes"\nmap_w = %d\nmap_h = %d\nvm = true\n'
         '[tileset]\npng = "tiles.png"\n[kinds]\nplayer = 0\nfoe = 1\n' % (W, H)
         + scene("one", 1, "main", [("player", 16, 80, ""),
                                    ("foe", 88, 16, 'on_hit = "near"\n'),
                                    ("foe", 136, 48, 'on_hit = "far"\n')])
         + scene("two", 2, "idle", [("player", STAND, 80, "")]))

SHOT = '{ event = "projectile", x = 24, y = %d, vx = 3, vy = 0, tile = 0, life = 200%s }'
SCRIPTS = """[[script]]
name = "main"
events = [
  { event = "wait", frames = 90 },
  { event = "set_collision", x = %d, y = 0, w = 1, h = %d, cell = "solid" },
  %s,
  %s,
  { event = "wait", frames = 200 },
  { event = "change_scene", room = 1, x = %d, y = 80 } ]
[[script]]
name = "near"
events = [ { event = "actor_visible", actor = 0, on = 0 } ]
[[script]]
name = "far"
events = [ { event = "actor_visible", actor = 1, on = 0 } ]
[[script]]
name = "idle"
events = [ { event = "stop" } ]
""" % (GATE, H, SHOT % (16, ""), SHOT % (48, ", walls = true"), STAND)
# every kind draws its own tile number: the same block four times
SHELL = vm_fixture.SHELL.replace("sprite.set_data(0, 1, SPRITE)", "\n        ".join(
    "sprite.set_data(%d, 1, SPRITE)" % n for n in range(4)))
STUDIO = "[scenes]\nfade = 6\nsolid_actors = false\n"

#: run in a child (one ROM per process). A line a frame: which of the places
#: (the near foe, the far foe, the player's stand) differ from the empty floor,
#: and the first tile of row 0, which tells the rooms apart
PLAY = """
import sys
def Retro(core, rom):
    import retro
    return retro.Core(core, rom)
class Lynx:             # Handy does not load through retro.Core
    def __init__(self, core, rom):
        import run_lynx as R
        from libretro import SessionBuilder
        from libretro.api.input import JoypadState
        from libretro.drivers.input import IterableInputDriver
        from libretro.drivers.path import ExplicitPathDriver
        self.R, self.held = R, {}
        def pad():
            while True:
                yield JoypadState(**self.held)
        d = R.SYSTEM_DIR
        self.b = (SessionBuilder.defaults(core).with_content(rom).with_perf(None)
                  .with_paths(ExplicitPathDriver(corepath=core, system=d, save=d, assets=d,
                                                 playlist=d))
                  .with_input(IterableInputDriver(pad)).with_options(R.HARDWARE_VIEW).build())
        self.s = self.b.__enter__()
    def press(self, *names):
        self.held = {n.lower(): True for n in names}
    def run(self, n):
        for _ in range(n):
            self.s.run()
    def image(self):
        return self.R.frame_image(self.s)
    def close(self):
        self.b.__exit__(None, None, None)
sys.path.insert(0, %r)
c = %s(%r, %r)
ox, oy = %r
c.run(60)
c.press("RIGHT")
for f in range(560):
    if f == 230:
        c.press()
    c.run(1)
    im = c.image().convert("L")
    def at(x, y):
        return im.crop((ox + x, oy + y, ox + x + 8, oy + y + 8)).tobytes()
    print("@", *[int(at(x, y) != at(40, 64)) for x, y in %r], at(0, 0).hex())
    if f in %r:
        im.save(%r %% f)
c.close()
"""


def core(name):
    for ext in (".dll", ".so"):
        p = os.path.join(ROOT, "emu", "libretro", name + "_libretro" + ext)
        if os.path.isfile(p):
            return p
    return None


def play(plat):
    fx = vm_fixture.build(WORLD, SCRIPTS, plat, files={"studio.toml": STUDIO,
                                                             "src/main.mos": SHELL})
    try:
        if not fx.rom:
            return (fx.build.stdout + fx.build.stderr)[-900:]
        shot = os.environ.get("SHOT_PNG", "")
        code = PLAY % (os.path.join(ROOT, "emu", "libretro"), "Lynx" if plat == "lynx" else "Retro",
                       core(CONSOLES[plat]), fx.rom, ORIGIN.get(plat, (0, 0)),
                       ((88, 16), (136, 48), (STAND, 80)), [int(n) for n in os.environ.get("SHOT_AT", "").split(",") if n],
                       shot and shot.replace("@", plat))
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                           timeout=300)
        if r.returncode:
            return r.stderr[-900:]
        return [tuple(line.split()[1:]) for line in r.stdout.splitlines() if line[:1] == "@"]
    finally:
        shutil.rmtree(fx.tmp, ignore_errors=True)


def main(only=()):
    print("=== shot_wall_room_change_test ===")
    have = {"lynx": mosaik8_build.cc65_available(), "pce": mosaik8_build.cc65_available()}
    plats = [p for p, c in CONSOLES.items() if (not only or p in only) and core(c)
             and have.get(p, mosaik8_build.gbdk_available())]
    if not plats:
        print("  (skip: no toolchain or libretro core installed)")
        return 0
    with ThreadPoolExecutor(max_workers=4) as pool:
        runs = list(pool.map(play, plats))
    for plat, rows in zip(plats, runs):
        if not check(isinstance(rows, list), plat + ": builds and runs", rows):
            continue
        runs_ = [[0, rows[0]]]              # [first frame, what it shows]
        for i, row in enumerate(rows):
            if row != runs_[-1][1]:
                runs_.append([i, row])
        if os.environ.get("SHOT_ROWS"):
            for i, row in runs_:
                print("    %4d  %s %s %s  %s" % ((i,) + row[:3] + (row[3][-24:],)))
        one = rows[0][3]
        old = [row for row in rows if row[3] == one]
        new = rows[len(old):]
        check(any(row[:2] == ("1", "1") for row in old), plat + ": two foes stand there (control)")
        check(old[-1][0] == "0", plat + ": the shot struck the near foe", old[-1])
        check(old[-1][1] == "1", plat + ": the shot with `walls` ended at the changed wall", old[-1])
        check(old[-1][2] == "1", plat + ": the player stands before it", old[-1])
        if plat in FADES:
            empty = "".join(str(int("1" not in row[:3])) for row in new)
            check("1" * 12 in empty, plat + ": the fade-in shows nothing of the old room", empty[:60])
        check(new and new[-1][:3] == ("0", "0", "1"),
              plat + ": the player is drawn in the new room", new and new[-1])
    print("\n%s" % ("ALL PASS" if not FAILS else "%d FAILED" % len(FAILS)))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
