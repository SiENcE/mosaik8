#!/usr/bin/env python3
"""`set_collision` changes the room's walls while the game runs, and a
projectile with `walls` ends at one (COL_SET 0x6B, PROJ_WALL 0x6C, vm.solid).

  * RefVM: the last change of a cell wins, a covering rectangle replaces an
    older one, the 17th is not taken, a room change drops them all;
  * a Game Boy ROM, platform and topdown: a gate holds the player although the
    verdict "free" was just remembered, opening it lets a player through who
    leaned on it, a floor taken away drops the one who stood on it, a cell made
    one-way carries, and the next load has the painted room back;
  * a shot with `walls` dies at the wall and hits the foe in front of it; one
    without flies through;
  * a program that uses neither compiles neither.

    python tests/set_collision_test.py
"""
import os
import re
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import mosaik8_build  # noqa: E402
import mosaik_vm  # noqa: E402
import vm_fixture  # noqa: E402

FAILS = []


def check(cond, what, detail=""):
    print(("  ok   " if cond else "  FAIL ") + what
          + ("" if cond or not detail else "  [%s]" % (detail,)), flush=True)
    if not cond:
        FAILS.append(what)
    return cond


def compiled(*events):
    return mosaik_vm.Compiler().compile([{"name": "main", "events": list(events)}])


def cells(x, y, w, h, cell):
    return {"event": "set_collision", "x": x, "y": y, "w": w, "h": h, "cell": cell}


def test_reference():
    prog = compiled(cells(3, 4, 2, 2, "solid"), cells(4, 4, 1, 1, "free"),
                    {"event": "set_var", "var": "k", "value": 9},
                    cells("k + 1", 4, 1, 3, 2), {"event": "stop"})
    vm = mosaik_vm.RefVM(prog.code, entry=prog.entry)
    vm.frame()
    check([vm.cell_at(*c) for c in ((3, 4), (4, 4), (4, 5), (10, 6), (11, 6))] == [1, 0, 1, 2, 0],
          "the last change of a cell wins; the corner may be an expression")
    check(vm.cell_at(0, 0, 1) == 1, "an untouched cell keeps the painted answer")
    prog = compiled(*[cells(k, 0, 1, 1, 1) for k in range(17)], {"event": "stop"})
    vm = mosaik_vm.RefVM(prog.code, entry=prog.entry)
    for _ in range(3):
        vm.frame()
    check(len(vm.cells) == 16 and vm.cell_at(16, 0) == 0, "the 17th rectangle is not taken")
    prog = compiled(*[cells(2, 2, 1, 3, k % 2) for k in range(20)], {"event": "stop"})
    vm = mosaik_vm.RefVM(prog.code, entry=prog.entry)
    for _ in range(3):
        vm.frame()
    check(len(vm.cells) == 1, "a gate opened and closed for ever takes one entry")
    prog = compiled(cells(0, 0, 9, 9, 1), {"event": "change_scene", "room": 1, "x": 0, "y": 0})
    vm = mosaik_vm.RefVM(prog.code, entry=prog.entry)
    for _ in range(3):
        vm.frame()
    check(vm.cells == [], "a room change drops them")
    for bad in (cells(0, 0, 0, 1, 1), cells(0, 0, 1, 1, 3), cells(0, 0, 1, 1, "wall"),
                cells(0, 0, 300, 1, 1)):
        try:
            compiled(bad)
            check(False, "refused: %r" % bad)
        except mosaik_vm.VmError:
            pass
    shot = {"event": "projectile", "x": 0, "y": 20, "vx": 4, "vy": 0, "life": 60, "tile": 0}
    prog = compiled(cells(5, 0, 1, 9, 1), {**shot, "walls": True}, {**shot, "y": 40},
                    {"event": "stop"})
    vm = mosaik_vm.RefVM(prog.code, entry=prog.entry)
    for _ in range(12):
        vm.frame()
    check([p["y"] for p in vm.proj] == [40], "only the shot with `walls` ends at the wall",
          vm.proj)


# 20 x 18: a floor of two rows, a wall on the right, and nothing else
ROOM = [[1 if r >= 16 or c in (0, 19) else 0 for c in range(20)] for r in range(18)]


def world(kind):
    return """[world]
module = "scenes"
map_w = 20
map_h = 18
vm = true

[tileset]
png = "tiles.png"

[kinds]
player = 0
foe = 1
""" + "".join("""
[[scene]]
name = "%s"
scene_type = "%s"
map = %s
collision = %s
on_init = "%s"
[[scene.object]]
kind = "player"
x = 24
y = 120
[[scene.object]]
kind = "foe"
x = 128
y = 40
on_hit = "ouch"
""" % (n, kind, vm_fixture.grid(ROOM), vm_fixture.grid(ROOM), init)
        for n, init in (("one", "main"), ("two", "main")))


def attach(button, script):
    return '{ event = "input_attach", button = "%s", script = "%s" }' % (button, script)


def tml(name, *events):
    return '[[script]]\nname = "%s"\nevents = [ %s ]\n' % (name, ", ".join(events))


SHOT = ('{ event = "projectile", x = 24, y = %d, vx = 3, vy = 0, tile = 0, life = 200%s }')
SCRIPTS = (tml("main", '{ event = "wait_until", cond = "op != 0", poll = 1 }',
               '{ event = "switch", value = "op", cases = ['
               ' { value = 1, then = [ { event = "set_collision", x = 8, y = 10, w = 1, h = 6, cell = "solid" } ] },'
               ' { value = 2, then = [ { event = "set_collision", x = 8, y = 10, w = 1, h = 6, cell = "free" } ] },'
               ' { value = 3, then = [ { event = "set_collision", x = 1, y = 16, w = 18, h = 1, cell = "free" } ] },'
               ' { value = 4, then = [ { event = "set_collision", x = 1, y = 16, w = 18, h = 1, cell = "platform" } ] },'
               ' { value = 5, then = [ { event = "set_var", var = "op", value = 0 }, { event = "change_scene", room = 1, x = 24, y = 100 } ] },'
               ' { value = 6, then = [ { event = "set_collision", x = 12, y = 0, w = 1, h = 16, cell = "solid" }, '
               + SHOT % (60, ", walls = true") + ", " + SHOT % (80, "") + " ] },"
               ' { value = 7, then = [ { event = "set_collision", x = 17, y = 0, w = 1, h = 16, cell = "solid" },'
               ' { event = "set_collision", x = 12, y = 0, w = 1, h = 16, cell = "free" }, '
               + SHOT % (42, ", walls = true") + " ] } ] }",
               '{ event = "set_var", var = "op", value = 0 }',
               '{ event = "goto", name = "top" }').replace(
                   'events = [ ', 'events = [ { event = "label", name = "top" }, ', 1)
           + tml("ouch", '{ event = "set_var", var = "hurt", expr = "hurt + 1" }',
                 '{ event = "stop" }'))
STUDIO = ("[player]\nrun = 1\njump = 6\ngravity = 1\nmax_fall = 4\nwidth = 8\nheight = 8\n"
          "[scenes]\nsolid_actors = false\n")


class Game:
    def __init__(self, fx):
        from pyboy import PyBoy
        self.vars = mosaik_vm.Compiler().compile(
            mosaik_vm.load_scripts(os.path.join(fx.root, "scripts"))).variables
        with open(fx.rom[:-3] + ".noi", encoding="utf-8", errors="replace") as f:
            sym = dict(re.findall(r"^DEF (\S+) 0x([0-9A-Fa-f]+)", f.read(), re.M))
        self.at = {k: int(sym["_vm_" + k], 16) & 0xFFFF
                   for k in ("player_px", "player_py", "core_heap", "core_cur_scene",
                             "projectile_p_active", "projectile_p_x", "projectile_p_y")}
        self.pb = PyBoy(fx.rom, window="null")
        self.pb.set_emulation_speed(0)
        self.run(200)

    def run(self, n, *hold):
        for b in hold:
            self.pb.button_press(b)
        for _ in range(n):
            self.pb.tick(1, False)
        for b in hold:
            self.pb.button_release(b)

    def u16(self, key, i=0):
        a = self.at[key] + 2 * i
        return self.pb.memory[a] | self.pb.memory[a + 1] << 8

    def cell(self, name):
        return self.at["core_heap"] + 2 * self.vars[name]

    def op(self, n):
        self.pb.memory[self.cell("op")] = n
        self.run(6)

    def x(self):
        return self.u16("player_px")

    def y(self):
        return self.u16("player_py")

    def shots(self):
        return {self.u16("projectile_p_y", i): self.u16("projectile_p_x", i) for i in range(8)
                if self.pb.memory[self.at["projectile_p_active"] + i]}


def test_rom(kind):
    fx = vm_fixture.build(world(kind), SCRIPTS, files={"studio.toml": STUDIO}, debug=True)
    try:
        if not check(fx.rom, "%s: the fixture builds" % kind,
                     (fx.scripts.stderr + fx.scenes.stderr + fx.build.stdout
                      + fx.build.stderr)[-900:]):
            return
        g = Game(fx)
        g.run(30, "right")
        check(g.x() > 24, "%s: the player walks" % kind, g.x())
        g.op(1)
        g.run(120, "right")
        check(g.x() == 56, "%s: the closed gate holds" % kind, g.x())
        g.run(30, "right")
        g.op(2)
        g.run(40, "right")
        check(g.x() > 72, "%s: opened, the one who leaned on it walks through" % kind, g.x())
        if kind == "platform":
            y = g.y()
            g.op(3)
            g.run(20)
            check(y == 120 and g.y() == 128, "a floor row taken away: the player falls one row",
                  (y, g.y()))
            g.pb.memory[g.at["player_py"]] = 60
            g.op(4)
            g.run(60)
            check(g.y() == 120, "made one-way, it carries again", g.y())
        g.op(6)
        g.run(4)
        both = g.shots()
        check(set(both) == {60, 80}, "%s: two shots fly" % kind, both)
        g.run(28)                   # past the wall, and still on the screen
        left = g.shots()
        check(60 not in left and left.get(80, 0) > 104,
              "%s: the wall ends the one with `walls` alone" % kind, left)
        hurt = g.pb.memory[g.cell("hurt")]
        g.op(7)
        g.run(90)
        check(g.pb.memory[g.cell("hurt")] == hurt + 1,
              "%s: a foe in front of a wall is hit" % kind, (hurt, g.pb.memory[g.cell("hurt")]))
        g.op(1)
        g.op(5)
        g.run(90)
        check(g.pb.memory[g.at["core_cur_scene"]] == 1, "%s: the room changed" % kind)
        g.run(120, "right")
        check(g.x() > 72, "%s: the new room is the painted one" % kind, g.x())
        g.pb.stop(save=False)
    finally:
        shutil.rmtree(fx.tmp, ignore_errors=True)


def main():
    print("=== set_collision_test ===")
    test_reference()
    try:
        import pyboy  # noqa: F401
        rom = mosaik8_build.gbdk_available()
    except ImportError:
        rom = False
    if rom:
        test_rom("platform")
        test_rom("topdown")
    else:
        print("  (skip the ROM half: no GBDK or no PyBoy)")
    print("\n%s" % ("ALL PASS" if not FAILS else "%d FAILED" % len(FAILS)))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
