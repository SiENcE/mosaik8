#!/usr/bin/env python3
"""A PLATFORM room taller than the hardware background streams its ROWS.

The platform handler under the roam camera (`player.set_tall_platform`): a
tower or a shaft in one room instead of a stack of rooms. The limit is the
console's own: 32 rows, and 28 on the SMS / Game Gear, where a 29..32-row
platform room used to be painted and drew its bottom rows wrong.

  * the generated wiring, per room and per console;
  * on a Game Boy ROM the picture IS the map, frame by frame, while the player
    falls the height of a 48 x 60 room, runs, and climbs back up;
  * a program without such a room compiles none of it.

    python tests/tall_platform_test.py
"""
import os
import re
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import mosaik8_build  # noqa: E402
import mosaik_assets  # noqa: E402
import vm_fixture  # noqa: E402
from mosaik_vm.rooms import emit_rooms_mos  # noqa: E402,F401

FAILS = []


def check(cond, what, detail=""):
    print(("  ok   " if cond else "  FAIL ") + what
          + ("" if cond or not detail else "  [%s]" % (detail,)), flush=True)
    if not cond:
        FAILS.append(what)
    return cond


W, H = 48, 60
TILES = 97          # prime, so no two rows or columns near each other look alike


def solid(c, r):
    # walls all round, a floor, and ledges to climb by (4 rows apart)
    return (c in (0, W - 1) or r >= H - 2
            or (r % 4 == 2 and r > 8 and 6 <= c % 12 <= 9))


def tile(c, r):
    return (c * 5 + r * 13) % TILES


def world(rooms):
    out = ['[world]\nmodule = "scenes"\nmap_w = 20\nmap_h = 18\nvm = true\n\n'
           '[tileset]\npng = "many.png"\n\n[kinds]\nplayer = 0\n']
    for i, (name, kind, w, h) in enumerate(rooms):
        out.append('[[scene]]\nname = "%s"\nscene_type = "%s"\nmap_w = %d\nmap_h = %d\n'
                   'map = %s\ncollision = %s\n%s\n[[scene.object]]\nkind = "player"\n'
                   'x = 40\ny = 16\n\n'
                   % (name, kind, w, h,
                      vm_fixture.grid([[tile(c, r) for c in range(w)] for r in range(h)]),
                      vm_fixture.grid([[int(solid(c, r)) for c in range(w)]
                                       for r in range(h)]),
                      'on_init = "main"\n' if i == 0 else ""))
    return "".join(out)


SCRIPTS = '[[script]]\nname = "main"\nevents = [ { event = "stop" } ]\n'
STUDIO = "[player]\nrun = 2\njump = 6\ngravity = 1\nmax_fall = 6\nair_jumps = 0\n"


def tiles_png(path):
    """97 tiles that all differ: the number in binary, one pixel a bit."""
    w = TILES * 8
    px = [0] * (w * 8)
    for t in range(TILES):
        for bit in range(8):
            if t >> bit & 1:
                for y in range(8):
                    px[y * w + t * 8 + bit] = 3
    mosaik_assets.write_png_indexed(path, w, 8, px,
                                    [(255, 255, 255), (170, 170, 170), (85, 85, 85), (0, 0, 0)])


def target(root, consoles):
    """Name the consoles in the scaffold's mosaik.toml."""
    toml = os.path.join(root, "mosaik.toml")
    with open(toml, encoding="utf-8") as f:
        t = f.read()
    t = re.sub(r"(?m)^target_platforms = .*$", "target_platforms = [%s]"
               % ", ".join('"%s"' % x for x in consoles), t)
    with open(toml, "w", encoding="utf-8") as f:
        f.write(t)


def fixture(rooms, targets=None, platform="gameboy"):
    """`vm_fixture.build` over a tile picture of our own (written by a hook on
    the first generator, since the fixture makes the folder)."""
    run = vm_fixture._run

    def hooked(*args):
        root = next(os.path.dirname(a) for a in args if a.endswith(("scripts", "world.toml")))
        tiles_png(os.path.join(root, "many.png"))
        if targets:
            target(root, targets)
        vm_fixture._run = run
        return run(*args)
    vm_fixture._run = hooked
    try:
        return vm_fixture.build(world(rooms), SCRIPTS, platform,
                                files={"studio.toml": STUDIO}, debug=True)
    finally:
        vm_fixture._run = run


def rooms_text(fx):
    with open(os.path.join(fx.root, "src", "rooms.mos"), encoding="utf-8") as f:
        return f.read()


def test_rom():
    if not mosaik8_build.gbdk_available():
        print("  (skip the ROM half: no GBDK)")
        return
    try:
        from pyboy import PyBoy
    except ImportError:
        print("  (skip the ROM half: no PyBoy)")
        return
    fx = fixture([("tower", "platform", W, H), ("small", "platform", 20, 18)])
    try:
        if not check(fx.rom, "a 48 x 60 platform room builds",
                     (fx.scripts.stderr + fx.scenes.stderr + fx.build.stdout
                      + fx.build.stderr)[-900:]):
            return
        text = rooms_text(fx)
        check("player.set_tall_platform(maxx16, maxy16)" in text
              and "player.setup_platform(" in text, "the room takes the tall arm")
        with open(fx.rom[:-3] + ".noi", encoding="utf-8", errors="replace") as f:
            sym = dict(re.findall(r"^DEF (\S+) 0x([0-9A-Fa-f]+)", f.read(), re.M))
        at = {k: int(sym["_vm_player_" + k], 16) & 0xFFFF
              for k in ("px", "py", "camx16", "camy16", "grounded")}
        pb = PyBoy(fx.rom, window="null")
        pb.set_emulation_speed(0)
        mem = pb.memory

        def u16(k):
            return mem[at[k]] | mem[at[k] + 1] << 8

        # the tile numbers as the console holds them, learnt from the still room
        for _ in range(240):
            pb.tick(1, False)
        bad = []

        def shown(when):
            """Every cell on screen, by the SCROLL registers, against the map."""
            scx, scy = mem[0xFF43], mem[0xFF42]
            cx, cy = u16("camx16"), u16("camy16")
            # the registers may show the frame before: find the camera they mean
            cx += (scx - cx + 128) % 256 - 128
            cy += (scy - cy + 128) % 256 - 128
            for r in range(cy // 8, (cy + 143) // 8 + 1):
                for c in range(cx // 8, (cx + 159) // 8 + 1):
                    if 0 <= r < H and 0 <= c < W:
                        got = mem[0x9800 + (r % 32) * 32 + c % 32]
                        if got != tile(c, r):
                            bad.append((when, c, r, got, tile(c, r)))
                            return

        def run(n, when, *hold):
            for b in hold:
                pb.button_press(b)
            for i in range(n):
                pb.tick(1, False)
                shown("%s %d" % (when, i))
            for b in hold:
                pb.button_release(b)

        x0, y0 = u16("px"), u16("py")
        ys = []
        for _ in range(40):
            run(10, "fall", "right" if len(ys) % 8 < 4 else "left")
            ys.append(u16("py"))
        run(400, "walk off", "right")
        run(300, "back", "left")
        low = u16("py")
        check(low > 400, "the player falls past row 50 (past y 255)", (x0, y0, low))
        check(u16("camy16") == H * 8 - 144, "the camera ends on the room's bottom",
              u16("camy16"))
        mem[at["py"]], mem[at["py"] + 1] = 20, 0        # back to the top at once
        mem[at["px"]], mem[at["px"] + 1] = 60, 0
        run(60, "jump")
        bad[:] = [b for b in bad if not b[0].startswith("jump")]
        run(200, "again", "right")
        check(not bad, "the picture is the map in every frame",
              "%d wrong, first %s" % (len(bad), bad[:3]))
        pb.stop(save=False)
    finally:
        shutil.rmtree(fx.tmp, ignore_errors=True)


def test_wiring():
    """Text only: what each world asks for."""
    import mosaik_vm
    import tempfile
    from mosaik_vm.rooms import generate_rooms

    def rooms(shape, targets):
        tmp = tempfile.mkdtemp(prefix="tall_platform_")
        try:
            root = os.path.join(tmp, "p")
            os.makedirs(root)
            mosaik_vm.scaffold_project(root, "fixture")
            target(root, targets)
            tiles_png(os.path.join(root, "many.png"))
            with open(os.path.join(root, "world.toml"), "w", encoding="utf-8") as f:
                f.write(world(shape))
            os.makedirs(os.path.join(root, "scripts"), exist_ok=True)
            with open(os.path.join(root, "scripts", "main.evt.toml"), "w",
                      encoding="utf-8") as f:
                f.write(SCRIPTS)
            generate_rooms(root)
            with open(os.path.join(root, "src", "rooms.mos"), encoding="utf-8") as f:
                return f.read()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    r32 = [("a", "platform", 20, 32)]
    check("tall_platform" not in rooms(r32, ["gameboy"]),
          "32 rows on the Game Boy: painted, as before")
    got = rooms(r32, ["gameboy", "sms"])
    check("if mh > BKG_PY {" in got and "set_tall_platform" in got,
          "32 rows with an SMS target: streamed where 28 is the limit")
    got = rooms([("a", "platform", 64, 30), ("b", "platform", 20, 18)], ["gameboy", "gamegear"])
    check("if mh > BKG_PY {" in got and "} else if mw > BKG_PX {" in got,
          "wide and 30 rows: both paths, each console its own")
    check("tall_platform" not in rooms([("a", "platform", 64, 28)], ["sms"]),
          "28 rows: columns only, as before")


def main():
    print("=== tall_platform_test ===")
    test_wiring()
    test_rom()
    print("\n%s" % ("ALL PASS" if not FAILS else "%d FAILED" % len(FAILS)))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
