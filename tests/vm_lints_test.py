#!/usr/bin/env python3
"""Script wiring that builds and then does nothing (`mosaik_vm.lints`), and
`scene()` in a start room that is not room 0.

  * `lost_scripts`: the pool is `vm.core`'s VM_CTXS; the ninth script a room
    starts is named, eight are fine, an object of another console and a script
    without an event do not count as lost, parked updates are not spawned at
    the load;
  * `dead_calls`: a `call` into a script that never returns, only where
    something would have run after it;
  * `boxless_hits`: an On Hit no contact can reach, silent as soon as anything
    may give the actor a box;
  * the build prints them, and only for a generated world wiring;
  * a real ROM (GBDK + PyBoy present): a room with ten scripts runs eight, the
    ones the warning names are the ones that did not run; and `scene()` reads
    the start room's own number.
"""
import os
import re
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

import mosaik8_build  # noqa: E402
import vm_fixture  # noqa: E402
from mosaik_vm import lints  # noqa: E402
from mosaik_vm.rooms import emit_rooms_mos  # noqa: E402

FAILS = []


def check(label, cond, detail=""):
    print("  [%s] %s" % ("PASS" if cond else "FAIL", label))
    if not cond:
        FAILS.append(label + ((" -- " + str(detail)) if detail else ""))


def script(name, *events, **keys):
    return {"name": name, "events": list(events), **keys}


WAIT = {"event": "wait", "frames": 1}


def lost():
    print("\n[lost_scripts]")
    core = open(os.path.join(ROOT, "lib", "vm", "core.mos"), encoding="utf-8").read()
    size = int(re.search(r"const VM_CTXS = (\d+)", core).group(1))
    check("the pool is vm.core's", lints.CONTEXTS == size, (lints.CONTEXTS, size))
    scripts = [script("main", WAIT), script("in", WAIT), script("up", WAIT, loop=True),
               script("nothing"), script("room", WAIT)]

    def world(count, **keys):
        ob = {"kind": "bat", "on_init": "in", "on_update": "up", **keys}
        return {"scene": [{"name": "a"}, {"name": "b", "object": [
            {"kind": "player", "on_update": "up"}] + [dict(ob) for _ in range(count)]}],
            "kinds": {"player": 0, "bat": 1}}
    check("eight fit", lints.lost_scripts(world(4), scripts, "gameboy") == [])
    got = lints.lost_scripts(world(5), scripts, "gameboy")
    check("the ninth and tenth are named", got == [("b", 10, ["in", "up"])], got)
    check("the boot script counts in the start room", lints.lost_scripts(
        {**world(4), "world": {"start_scene": "b"}}, scripts, "gameboy") == [("b", 9, ["up"])])
    check("another console's objects do not",
          lints.lost_scripts(world(5, platforms=["sms"]), scripts, "gameboy") == []
          and lints.lost_scripts(world(5, platforms=["sms"]), scripts, "sms") != [])
    check("a parked update is not started at the load",
          lints.lost_scripts(world(5), scripts, "gameboy", park_updates=True) == [])
    check("a script with no event is no loss",
          lints.lost_scripts(world(9, on_init="nothing", on_update=None), scripts,
                             "gameboy") == [])
    late = world(4)
    late["scene"][1]["on_init"] = "room"
    check("a room's own On Init may still find a place",
          lints.lost_scripts(late, scripts, "gameboy") == [])
    late["scene"][1]["object"] = [{"kind": "bat", "on_update": "up"}] * 8
    check("... but not behind eight that run for ever",
          lints.lost_scripts(late, scripts, "gameboy") == [("b", 9, ["room"])])


def calls():
    print("\n[dead_calls]")
    call = {"event": "call", "script": "sub"}
    ends, back = script("sub", WAIT), script("sub", WAIT, {"event": "ret"})
    check("a call into a script that ends the thread",
          lints.dead_calls([script("main", call, WAIT), ends]) == [("main", "sub")])
    check("... inside a branch, with the rest outside", lints.dead_calls(
        [script("main", {"event": "if", "cond": "1", "then": [call]}, WAIT), ends])
        == [("main", "sub")])
    check("... and in a loop", lints.dead_calls(
        [script("main", call, loop=True), ends]) == [("main", "sub")])
    for what, scripts in (
            ("a script that returns", [script("main", call, WAIT), back]),
            ("a sub", [script("main", call, WAIT), script("sub", WAIT, sub=True)]),
            ("nothing after the call", [script("main", call), ends]),
            ("a script that means to end", [script("main", call, WAIT),
                                            script("sub", {"event": "change_scene"})])):
        check("silent: " + what, lints.dead_calls(scripts) == [])


def hits():
    print("\n[boxless_hits]")
    box = {"event": "actor_set_box", "w": 8, "h": 8}
    scripts = [script("ouch", WAIT), script("in", WAIT)]

    def ask(scripts, studio=None, **keys):
        world = {"scene": [{"name": "a", "object": [
            {"kind": "bat", "on_hit": "ouch", "on_init": "in", **keys}]}],
            "kinds": {"bat": 0}}
        return lints.boxless_hits(world, scripts, studio or {}, ["gameboy"])
    check("no box anywhere", ask(scripts) == [("bat", ["a"])], ask(scripts))
    check("silent: solid_actors", ask(scripts, {"scenes": {"solid_actors": True}}) == [])
    check("silent: its own On Init sets one",
          ask([scripts[0], script("in", box)]) == [])
    check("silent: a script that one calls does",
          ask([scripts[0], script("in", {"event": "call", "script": "b"}),
               script("b", box)]) == [])
    check("... but another actor's script does not",
          ask([*scripts, script("other", box)]) == [("bat", ["a"])])
    check("silent: a script sets a slot's from outside",
          ask([*scripts, script("other", {**box, "actor": 0})]) == [])
    check("silent: projectiles register every box",
          ask([*scripts, script("gun", {"event": "projectile"})]) == [])


def backgrounds():
    print("\n[a room taller than the SMS / Game Gear tile map]")
    world = {"world": {"map_h": 18}, "scene": [
        {"name": "a", "scene_type": "shmup", "map_h": 31},
        {"name": "fits", "scene_type": "shmup", "map_h": 28},
        {"name": "streams", "scene_type": "shmup", "map_h": 60},
        {"name": "still", "scene_type": "menu", "map_h": 32},
        {"name": "tower", "scene_type": "platform", "map_h": 32},
        {"name": "default", "scene_type": "shmup"}]}
    check("only the painted shmup room of 29..32 rows",
          lints.short_backgrounds(world, ["gameboy", "sms"]) == [("a", 31)],
          lints.short_backgrounds(world, ["gameboy", "sms"]))
    check("and only there", lints.short_backgrounds(world, ["gameboy", "pce"]) == [])
    from mosaik_vm.rooms import config
    check("the row count is the generator's", lints.SMSGG_ROWS == config.BKG_ROWS_SMSGG)


def palettes():
    print("\n[palette_set without a palette library]")
    scripts = [{"name": "dusk", "events": [{"event": "if", "cond": "a", "then": [
        {"event": "palette_set", "palette": 1, "slot": 0}]}]}, {"name": "other", "events": []}]
    lib = [{"name": "day"}]
    check("named, also inside a branch",
          lints.dead_palettes({"palette": lib}, scripts) == ["dusk"])
    check("a world that writes palettes is fine",
          lints.dead_palettes({"palette": lib, "world": {"pal_write": True}}, scripts) == [])
    check("one with no palette is not",
          lints.dead_palettes({"world": {"pal_write": True}}, scripts) == ["dusk"])


def printed():
    print("\n[what the build prints]")
    tmp = tempfile.mkdtemp(prefix="vm_lints_")
    try:
        os.makedirs(os.path.join(tmp, "scripts"))
        os.makedirs(os.path.join(tmp, "src"))
        with open(os.path.join(tmp, "world.toml"), "w", encoding="utf-8") as f:
            f.write(WORLD)
        with open(os.path.join(tmp, "scripts", "main.evt.toml"), "w", encoding="utf-8") as f:
            f.write(SCRIPTS)
        check("a hand-written shell is left alone",
              lints.project_warnings(tmp, ["gameboy"]) == [])
        open(os.path.join(tmp, "src", "rooms.mos"), "w").close()
        got = lints.project_warnings(tmp, ["gameboy", "sms"])
        check("each once, whatever the consoles", len(got) == 1
              and "room 'game' starts 11 scripts at once" in got[0]
              and "only 8 can run: late, last does" in got[0], got)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


#: The start room is room 1 and starts eleven scripts: the boot script, one per
#: object (`own0` .. `own6` and the last three), so the pool is full at `own6`.
_MAP = vm_fixture.grid([[0] * 20 for _ in range(18)])
_NAMES = ["own%d" % i for i in range(7)] + ["late", "late", "last"]
WORLD = """[[scene]]
name = "title"
map = %s
[[scene]]
name = "game"
map = %s
%s
[world]
module = "scenes"
map_w = 20
map_h = 18
vm = true
start_scene = "game"

[tileset]
png = "tiles.png"

[kinds]
player = 0
bat = 1
""" % (_MAP, _MAP, "".join(
    '[[scene.object]]\nkind = "bat"\nx = %d\ny = 40\non_init = "%s"\n' % (16 * i, name)
    for i, name in enumerate(_NAMES)))
SCRIPTS = """[[script]]
name = "main"
events = [ { event = "set_var", var = "room", expr = "scene() + 40" }, { event = "stop" } ]
""" + "".join("""[[script]]
name = "%s"
events = [ { event = "set_var", var = "ran_%s", value = 77 }, { event = "stop" } ]
""" % (n, n) for n in dict.fromkeys(_NAMES))


def start_room():
    print("\n[scene() in the start room]")
    base = {"types": ["topdown"], "uniform": True}
    line = "core.cur_scene = start_room"
    check("a start room 0 emits nothing new", line not in emit_rooms_mos(dict(base)))
    got = emit_rooms_mos(dict(base, start=1))
    check("any other is stored, before the room loads (its scripts read it)",
          0 < got.find(line) < got.find("load_room(start_room"), got.find(line))


def rom():
    print("\n[a real ROM]")
    if not mosaik8_build.gbdk_available():
        print("  [skip] no GBDK")
        return
    try:
        from pyboy import PyBoy
    except ImportError:
        print("  [skip] no PyBoy")
        return
    fx = vm_fixture.build(WORLD, SCRIPTS, extra_build="actor_pool = 16", debug=True)
    try:
        if not fx.rom:
            check("the fixture builds", False, fx.build.stdout[-800:] + fx.build.stderr[-400:])
            return
        check("the build says it", "only 8 can run: late, last does" in fx.build.stdout,
              fx.build.stdout[:600])
        with open(os.path.splitext(fx.rom)[0] + ".noi", encoding="utf-8") as f:
            heap = int(re.search(r"DEF _vm_core_heap (0x[0-9A-Fa-f]+)", f.read()).group(1), 16)
        import mosaik_vm
        cells = mosaik_vm.Compiler().compile(
            mosaik_vm.load_scripts(os.path.join(fx.root, "scripts"))).variables
        pb = PyBoy(fx.rom, window="null", sound_emulated=False)
        try:
            for _ in range(240):
                pb.tick()
            value = {n: pb.memory[heap + 2 * i] for n, i in cells.items()}
        finally:
            pb.stop(save=False)
        check("scene() is 1 there", value["room"] == 41, value)
        ran = {n for n in dict.fromkeys(_NAMES) if value["ran_" + n] == 77}
        check("the scripts it names are the ones that never ran",
              ran == {"own%d" % i for i in range(7)}, sorted(ran))
    finally:
        shutil.rmtree(fx.tmp, ignore_errors=True)


def main():
    print("=== vm_lints_test ===")
    lost()
    calls()
    hits()
    backgrounds()
    palettes()
    printed()
    start_room()
    rom()
    print("\n%s" % ("ALL PASS" if not FAILS else "%d FAILED" % len(FAILS)))
    for f in FAILS:
        print("  - " + f)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
