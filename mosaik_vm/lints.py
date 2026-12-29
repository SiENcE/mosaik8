"""mosaik_vm.lints - script wiring that builds and then does nothing.

Five mistakes no compiler refuses, because each is legal bytecode over a legal
world, and which show in the game only as "that does not happen":

* a room starts more scripts than there are thread contexts (`lost_scripts`):
  every placed object's On Init and On Update is a thread of its own, all of
  them are spawned before the first one runs, and `core.spawn` answers a full
  pool with 255, which nobody reads;
* a `call` into a script that never returns (`dead_calls`): only a script with a
  `ret` (or `sub = true`) comes back, any other one ends in STOP, and that ends
  the CALLER's thread with it;
* an On Hit on an actor with no collision box (`boxless_hits`): the contact scan
  skips it;
* a SHMUP room of 29 to 32 rows on the SMS / Game Gear (`short_backgrounds`):
  their tile map has 28 rows, only a taller room streams them;
* a `palette_set` in a world without `[world] pal_write` (`dead_palettes`): no
  palette library reaches the ROM, so there is nothing to load.

`project_warnings(root, platforms)` is what the build prints. It speaks only of
what is certain: a sum that may fit, a box a script may set, a called script
that ends the thread on purpose are left alone. It covers projects with the
generated world wiring (`src/rooms.mos`); a hand-written shell spawns what it
likes.
"""
import os

try:
    import toml
except ImportError:  # pragma: no cover
    toml = None

from .loader import load_scripts
from .projio import _find_world

#: `lib/vm/core.mos` VM_CTXS (pinned by tests/vm_lints_test.py).
CONTEXTS = 8
#: The rows of the SMS / Game Gear tile map (`rooms.generate.BKG_ROWS_SMSGG`).
SMSGG_ROWS = 28
#: Events that end the thread on purpose.
_ENDS = ("stop", "change_scene", "reset", "raise")


def _bodies(ev):
    for key in ("then", "else", "default"):
        if isinstance(ev.get(key), list):
            yield ev[key]
    for case in ev.get("cases") or []:
        if isinstance(case, dict) and isinstance(case.get("then"), list):
            yield case["then"]


def _walk(events):
    for ev in events or []:
        if isinstance(ev, dict):
            yield ev
            for body in _bodies(ev):
                yield from _walk(body)


def _some(names, limit=3):
    names = list(dict.fromkeys(names))
    more = " and %d more" % (len(names) - limit) if len(names) > limit else ""
    return ", ".join(names[:limit]) + more


def _objects(scene, world, platform):
    """The scene's pooled objects on `platform`, in load order."""
    from mosaik_scenes.filtering import _entity_platforms
    has_player = "player" in (world.get("kinds") or {})
    for ob in scene.get("object") or []:
        tags = _entity_platforms(ob)
        if (not tags or platform in tags) and not (
                has_player and ob.get("kind") == "player"):
            yield ob


def lost_scripts(world, scripts, platform, park_updates=False):
    """`[(room, number of scripts, [names of the ones that never start])]`."""
    by_name = {s.get("name"): s for s in scripts}
    scenes = world.get("scene") or []
    start = (world.get("world") or {}).get("start_scene") or (
        scenes[0].get("name") if scenes else None)
    boot = scripts[0] if scripts else None

    def does_something(name):
        return bool((by_name.get(name) or {}).get("events"))

    def loops(name):
        return bool((by_name.get(name) or {}).get("loop"))
    out = []
    for i, scene in enumerate(scenes):
        # The boot script is still waiting for its first turn in the start room.
        threads = [boot["name"]] if boot and scene.get("name") == start else []
        for ob in _objects(scene, world, platform):
            slots = ("on_init",) if park_updates else ("on_init", "on_update")
            threads += [ob[slot] for slot in slots if ob.get(slot)]
        lost = threads[CONTEXTS:]
        total = len(threads)
        init = scene.get("on_init")
        if init:
            # It is spawned after the others had one turn: only the ones that
            # run for ever still hold their context then for certain.
            total += 1
            if sum(loops(n) for n in threads[:CONTEXTS]) == CONTEXTS:
                lost = lost + [init]
        lost = [n for n in lost if does_something(n)]
        if lost:
            out.append((scene.get("name") or str(i), total, lost))
    return out


def dead_calls(scripts):
    """`[(caller, called)]` where events follow a `call` that never returns."""
    def returns(script):
        return script.get("sub") or any(
            ev.get("event") == "ret" or ev.get("event") in _ENDS
            for ev in _walk(script.get("events")))
    endless = {s.get("name") for s in scripts if not returns(s)}
    out = []

    def scan(caller, events, more):
        events = [ev for ev in events or [] if isinstance(ev, dict)]
        for i, ev in enumerate(events):
            after = more or any(e.get("event") != "stop" for e in events[i + 1:])
            if ev.get("event") == "call" and ev.get("script") in endless and after:
                out.append((caller, ev["script"]))
            for body in _bodies(ev):
                scan(caller, body, after or ev.get("event") == "while")
    for s in scripts:
        scan(s.get("name"), s.get("events"), bool(s.get("loop")))
    return list(dict.fromkeys(out))


def boxless_hits(world, scripts, studio, platforms):
    """`[(kind, [rooms])]` of the actors whose On Hit nothing can trigger."""
    if (studio.get("scenes") or {}).get("solid_actors"):
        return []
    by_name = {s.get("name"): s for s in scripts}
    everything = [ev for s in scripts for ev in _walk(s.get("events"))]
    # `rooms.generate` registers every actor's box for these two, and a box set
    # on a pool slot from outside may be any actor's.
    if any(ev.get("event") in ("projectile", "set_player_hit")
           or (ev.get("event") == "actor_set_box"
               and str(ev.get("actor", "self")).lower() != "self")
           for ev in everything):
        return []

    def sets_box(name, seen=()):
        return name in by_name and name not in seen and any(
            ev.get("event") == "actor_set_box"
            or (ev.get("event") in ("call", "start_thread")
                and sets_box(ev.get("script"), (*seen, name)))
            for ev in _walk(by_name[name].get("events")))
    out = {}
    for i, scene in enumerate(world.get("scene") or []):
        for ob in {id(o): o for p in platforms for o in _objects(scene, world, p)}.values():
            if ob.get("on_hit") and not any(
                    sets_box(ob.get(slot)) for slot in ("on_init", "on_update", "on_interact")):
                out.setdefault(ob.get("kind"), []).append(scene.get("name") or str(i))
    return sorted((k, rooms) for k, rooms in out.items())


def short_backgrounds(world, platforms):
    """`[(room, rows)]`: painted rooms taller than the SMS / Game Gear tile map.

    A shmup room streams its rows from 33 on; every other scrolling type does so
    from 29 on where one of the two is built, and a room that never scrolls down
    never shows the rows that are missing."""
    if not {"sms", "gamegear"} & set(platforms):
        return []
    default = (world.get("world") or {}).get("map_h", 32)
    out = []
    for scene in world.get("scene") or []:
        rows = int(scene.get("map_h", 0) or default)
        if scene.get("scene_type") == "shmup" and SMSGG_ROWS < rows <= 32:
            out.append((scene.get("name"), rows))
    return out


def dead_palettes(world, scripts):
    """The scripts whose `palette_set` finds no palette library in the ROM."""
    if (world.get("world") or {}).get("pal_write") and world.get("palette"):
        return []
    return [s.get("name") for s in scripts
            if any(ev.get("event") == "palette_set" for ev in _walk(s.get("events")))]


def project_warnings(root, platforms, park_updates=False):
    """The build's warning lines for the project at `root`, each once."""
    where = _find_world(root)
    folder = os.path.join(root, "scripts")
    if not (where and os.path.isdir(folder)
            and os.path.isfile(os.path.join(root, "src", "rooms.mos"))):
        return []
    import mosaik_scenes
    world = mosaik_scenes.load_world(where)[0]
    scripts = load_scripts(folder)
    path = os.path.join(root, "studio.toml")
    studio = toml.load(path) if os.path.isfile(path) else {}
    out = []
    for platform in platforms:
        for room, total, lost in lost_scripts(world, scripts, platform, park_updates):
            out.append("room '%s' starts %d scripts at once, but only %d can run: %s does "
                       "not start. Every object's On Init and On Update counts as one, the "
                       "boot script too when the game starts there"
                       % (room, total, CONTEXTS, _some(lost)))
    for caller, called in dead_calls(scripts):
        out.append("'%s' calls '%s', which has no Return (ret) at its end: the rest of "
                   "'%s' never runs" % (caller, called, caller))
    for kind, rooms in boxless_hits(world, scripts, studio, platforms):
        out.append("On Hit of '%s' never runs (in %s), because it has no collision box: turn "
                   "on [scenes] solid_actors, or use the event actor_set_box in its On Init"
                   % (kind, _some(rooms)))
    for room, rows in short_backgrounds(world, platforms):
        out.append("room '%s' is %d rows tall, but the SMS and Game Gear tile map ends after "
                   "%d: there the room's top shows again where its last rows should be. Make "
                   "it %d rows or fewer, or more than 32 (then it streams)"
                   % (room, rows, SMSGG_ROWS, SMSGG_ROWS))
    dead = dead_palettes(world, scripts)
    if dead:
        out.append("palette_set does nothing (in %s): the world has %s"
                   % (_some(dead), "no `[world] pal_write = true`, which puts its palettes "
                      "into the ROM" if world.get("palette") else "no [[palette]] to load"))
    return list(dict.fromkeys(out))
