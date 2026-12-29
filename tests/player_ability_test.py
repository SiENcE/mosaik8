#!/usr/bin/env python3
"""A script hands out what the PLATFORM player can do (states 42..45).

`player_run_speed`, `player_air_jumps` and `player_wall_slide` each take over
one number of studio.toml's `[player]` table while the game runs: a found
double jump, a claw, a dash. The rules pinned here, on a Game Boy ROM where
the runtime decides and on RefVM where it only keeps the value:

  * an ability works from the frame the script writes it;
  * it OUTLIVES a room change, although every room load re-applies the
    project's own tuning;
  * -1 gives the project's own number back;
  * `player_grounded()` is 0 exactly while the player is in the air;
  * a program that uses none of it compiles none of it.

    python tests/player_ability_test.py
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


# 20 x 18, a floor and a tall wall on the right
ROOM = [[1 if r >= 16 or c == 19 else 0 for c in range(20)] for r in range(18)]
WORLD = """[world]
module = "scenes"
map_w = 20
map_h = 18
vm = true

[tileset]
png = "tiles.png"

[kinds]
player = 0
""" + "".join("""
[[scene]]
name = "%s"
scene_type = "platform"
map = %s
collision = %s
%s[[scene.object]]
kind = "player"
x = 40
y = 112
""" % (n, vm_fixture.grid(ROOM), vm_fixture.grid(ROOM), init)
    for n, init in (("one", ""), ("two", 'on_init = "main"\n')))

SCRIPTS = """[[script]]
name = "main"
events = [
  { event = "input_attach", button = "b", script = "fast" },
  { event = "input_attach", button = "select", script = "grant" },
  { event = "input_attach", button = "start", script = "take" },
  { event = "input_attach", button = "up", script = "next" },
  { event = "start_thread", script = "watch" },
  { event = "stop" },
]
[[script]]
name = "watch"
events = [
  { event = "while", cond = "1", then = [
    { event = "set_var", var = "gnd", expr = "player_grounded()" },
    { event = "wait", frames = 1 } ] } ]
[[script]]
name = "fast"
events = [ { event = "player_ability", ability = 0, value = 4 }, { event = "stop" } ]
[[script]]
name = "grant"
events = [ { event = "player_ability", ability = 1, value = 1 },
           { event = "player_ability", ability = 2, value = 1 }, { event = "stop" } ]
[[script]]
name = "take"
events = [ { event = "player_ability", ability = 0, value = -1 },
           { event = "player_ability", ability = 1, value = -1 },
           { event = "player_ability", ability = 2, value = "gnd - 2" }, { event = "stop" } ]
[[script]]
name = "next"
events = [ { event = "change_scene", room = 1, x = 40, y = 112 } ]
"""
STUDIO = "[player]\nrun = 1\njump = 8\nwall_jump_x = 3\nwall_jump_y = 5\n"


def test_reference():
    p = mosaik_vm.Compiler().compile([{"name": "main", "events": [
        {"event": "player_ability", "ability": 1, "value": 2},
        {"event": "player_ability", "ability": 2, "value": 1},
        {"event": "player_ability", "ability": 2, "value": -1},
        {"event": "set_state", "state": "player_run_speed", "value": 5},
        {"event": "set_var", "var": "g", "expr": "player_grounded() + 10"},
        {"event": "stop"}]}])
    vm = mosaik_vm.refvm.RefVM(p.code, entry=p.entry)
    vm.player_grounded = 0
    for _ in range(4):
        vm.frame()
    check(vm.player_ability == [5, 2, None], "RefVM keeps the three values", vm.player_ability)
    check(vm.heap[p.variables["g"]] == 10, "RefVM: player_grounded() is the host's answer")
    try:
        mosaik_vm.Compiler().compile([{"name": "main", "events": [
            {"event": "player_ability", "ability": 3, "value": 1}]}])
        check(False, "an unknown ability is refused")
    except mosaik_vm.VmError:
        check(True, "an unknown ability is refused")
    # the ids, wherever the VM is spelled
    with open(os.path.join(ROOT, "lib", "vm", "core.mos"), encoding="utf-8") as f:
        core = f.read()
    with open(os.path.join(ROOT, "docs", "vm8-spec.md"), encoding="utf-8") as f:
        spec = f.read()
    for name, sid in (("player_run_speed", 42), ("player_air_jumps", 43),
                      ("player_wall_slide", 44), ("player_grounded", 45)):
        check(mosaik_vm.STATES[name] == sid and "| %d | %s" % (sid, name) in spec
              and (sid == 43 or "ST_%s = %d" % (name.upper(), sid) in core),
              "%s is state %d in the table, the runtime and the spec" % (name, sid))


class Game:
    def __init__(self, rom, noi):
        from pyboy import PyBoy
        with open(noi, encoding="utf-8", errors="replace") as f:
            sym = dict(re.findall(r"^DEF (\S+) 0x([0-9A-Fa-f]+)", f.read(), re.M))
        self.at = {k: int(sym["_vm_" + k], 16) & 0xFFFF
                   for k in ("player_px", "player_py", "core_heap", "core_cur_scene")}
        self.pb = PyBoy(rom, window="null")
        self.pb.set_emulation_speed(0)
        self.run(200)

    def run(self, n, *hold):
        for b in hold:
            self.pb.button_press(b)
        for _ in range(n):
            self.pb.tick(1, False)
        for b in hold:
            self.pb.button_release(b)

    def tap(self, b):
        self.run(6, b)
        self.run(12)

    def u16(self, key):
        return self.pb.memory[self.at[key]] | self.pb.memory[self.at[key] + 1] << 8

    def apex(self):
        """How high two A presses carry the player, and what `gnd` said."""
        y0, top, said = self.u16("player_py"), 0, set()
        for i in range(90):
            if i in (0, 14):
                self.pb.button_press("a")
            if i in (5, 19):
                self.pb.button_release("a")
            self.pb.tick(1, False)
            top = max(top, y0 - self.u16("player_py"))
            up = y0 - self.u16("player_py")
            if up == 0 or up > 16:      # (a script reads it a frame late)
                said.add((self.pb.memory[self.at["core_heap"]], up > 0))
        self.run(40)
        said = {s for s in said if s[1]} | {(self.pb.memory[self.at["core_heap"]], False)}
        return top, said

    def ran(self):
        x = self.u16("player_px")
        self.run(12, "right")
        d = self.u16("player_px") - x
        self.run(12, "left")
        return d


def test_rom():
    if not mosaik8_build.gbdk_available():
        print("  (skip the ROM half: no GBDK)")
        return
    try:
        import pyboy  # noqa: F401
    except ImportError:
        print("  (skip the ROM half: no PyBoy)")
        return
    fx = vm_fixture.build(WORLD, SCRIPTS, files={"studio.toml": STUDIO}, debug=True)
    try:
        if not check(fx.rom, "the fixture builds", (fx.scripts.stderr + fx.scenes.stderr
                                                    + fx.build.stdout + fx.build.stderr)[-900:]):
            return
        g = Game(fx.rom, fx.rom[:-3] + ".noi")
        one, said = g.apex()
        slow = g.ran()
        check(said == {(0, True), (1, False)},
              "player_grounded() is 0 in the air and 1 on the floor", said)
        g.tap("select")
        two, _ = g.apex()
        check(two > one + 6, "the script's air jump carries higher", (one, two))
        g.tap("b")
        fast = g.ran()
        check(fast >= slow * 3, "the script's run speed is run", (slow, fast))
        g.tap("up")
        g.run(120)
        check(g.pb.memory[g.at["core_cur_scene"]] == 1, "the room changed")
        there, _ = g.apex()
        check(there == two and g.ran() == fast, "both abilities outlive the room change",
              (two, there, fast))
        g.tap("start")
        back, _ = g.apex()
        check(back == one and g.ran() == slow, "-1 gives the project's own numbers back",
              (one, back, slow))
        g.pb.stop(save=False)
    finally:
        shutil.rmtree(fx.tmp, ignore_errors=True)


def test_folds_away():
    from mosaik8_build import _vm_dispatch_defines
    for events, want in (([{"event": "stop"}], (False, False)),
                         ([{"event": "player_ability", "ability": 2, "value": 0},
                           {"event": "set_var", "var": "g", "expr": "player_grounded()"},
                           {"event": "stop"}], (True, True))):
        p = mosaik_vm.Compiler().compile([{"name": "main", "events": events}])
        d = _vm_dispatch_defines([("scripts.mos", p.to_scripts_mos())])
        check((d["VM_PLAYER_ABILITY"], d["VM_ST_PLAYER_GROUNDED"]) == want,
              "the runtime half is compiled only when a script asks (%s)" % (want,))


def main():
    print("=== player_ability_test ===")
    test_reference()
    test_folds_away()
    test_rom()
    print("ALL PASS" if not FAILS else "%d FAILURE(S)" % len(FAILS))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
