#!/usr/bin/env python3
"""A room's animated background tiles, several clips at once, on a real ROM; and
the shared tileset of a world in which every room has its own.

The clips of every room are rows of one table (`SAN_*`), walked over the range
of the room that is loaded. The game starts in the SECOND room, so a wrong range
shows the first room's clip. Read off the Game Boy's tile table on every display
frame: each clip shows its pictures in its own order, whole, at its own pace.

    python tests/anim_clips_test.py
"""
import os
import shutil
import subprocess
import sys
import tempfile

import toml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]

import mosaik8_build  # noqa: E402
import mosaik_scenes  # noqa: E402
from anim_frames_bank_test import N, build, fixture, tile  # noqa: E402

FAILS = []
#: (first tile, tiles, period, the picture of each step). None changes every
#: frame: that one would walk the clips on every call and hide a wrong wait.
CLIPS = [(1, 4, 7, [0, 1, 2, 3, 4]), (10, 1, 30, [5, 6]), (20, 3, 12, [0, 1, 0, 2]),
         (30, 1, 5, [3, 4, 5]), (31, 1, 255, [6, 7])]


def check(cond, what, detail=""):
    print(("  ok   " if cond else "  FAIL ") + what
          + ("" if cond or not detail else "  [%s]" % (detail,)), flush=True)
    if not cond:
        FAILS.append(what)
    return cond


def world_of(dst):
    path = os.path.join(dst, "assets", "world.toml")
    return path, toml.load(path)


def transpile(dst, world, path):
    with open(path, "w", encoding="utf-8") as f:
        f.write(toml.dumps(world))
    data, base = mosaik_scenes.load_world(path)
    text = mosaik_scenes.core.transpile(data, base)
    with open(os.path.join(dst, "src", "scenes.mos"), "w", encoding="utf-8") as f:
        f.write(text)
    return text


def tile_bytes(k, t):
    out = bytearray()
    for row in tile(k, t):
        out += bytes([sum((v & 1) << (7 - x) for x, v in enumerate(row)),
                      sum((v >> 1) << (7 - x) for x, v in enumerate(row))])
    return bytes(out)


def the_clips(tmp):
    print("[five clips in the second room]")
    dst = fixture(tmp, 8)
    path, world = world_of(dst)
    first = world["scene"][0]
    second = dict(first, name="second")
    clip = {"png": "frames.png"}
    first["animated_tile"] = [dict(clip, name="other", tile=1, count=4, period=3,
                                   frames=[6 * N, 7 * N])]
    second["animated_tile"] = [
        dict(clip, name="c%d" % n, tile=t, count=c, period=p, frames=[k * N for k in ks])
        for n, (t, c, p, ks) in enumerate(CLIPS)]
    world["scene"].append(second)
    world.setdefault("world", {})["start_scene"] = "second"
    transpile(dst, world, path)
    import mosaik_vm
    mosaik_vm.generate_rooms(dst)
    rom, log, _src = build(dst, "gameboy")
    if not check(rom, "it builds", log[-400:]):
        return
    code = ("from pyboy import PyBoy\np = PyBoy(%r, window='null')\np.tick(200, False)\n"
            "for i in range(1300):\n    p.tick(1, False)\n"
            "    print(bytes(p.memory[0x9000:0x9200]).hex())\np.stop(save=False)" % rom)
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=300)
    seen = [bytes.fromhex(ln) for ln in r.stdout.split()]
    if not check(len(seen) == 1300, "it runs", r.stderr[-400:]):
        return
    for first_tile, count, period, order in CLIPS:
        want = {b"".join(tile_bytes(k, t) for t in range(count)): k for k in order}
        shown = [want.get(v[first_tile * 16:(first_tile + count) * 16]) for v in seen]
        torn = shown.count(None)
        # A copy may be caught half way: a frame here and there, never a lasting one.
        check(torn < len(seen) // 20, "tile %d: whole pictures" % first_tile, torn)
        steps = []
        for i, k in enumerate(shown):
            if k is not None and (not steps or steps[-1][1] != k):
                steps.append((i, k))
        got = [k for _i, k in steps]
        ring = order * (len(got) // len(order) + 2)
        check(any(ring[s:s + len(got)] == got for s in range(len(order))),
              "tile %d: pictures in order %s" % (first_tile, order), got[:12])
        if not check(len(steps) > 2, "tile %d: it moves" % first_tile, steps):
            continue
        # From the first CHANGE on: the picture found at the start may be half gone.
        pace = (steps[-1][0] - steps[1][0]) / max(1, len(steps) - 2)
        check(abs(pace - period) < 0.05 * period + 0.2,
              "tile %d: one every %d frames" % (first_tile, period), "%.2f" % pace)


def the_shared_tileset(tmp):
    print("[no room uses the shared tileset]")
    dst = fixture(tmp, 2)
    path, world = world_of(dst)
    shared = world["tileset"].get("png") or world["tileset"]["pngs"][0]
    count = transpile(dst, world, path).split("const TILE_COUNT: u8 = ")[1].split()[0]
    check(int(count) > 1, "a room without its own keeps it", count)
    world["scene"].append(dict(world["scene"][0], name="second", tileset=shared))
    check("const TILE_COUNT: u8 = %s\n" % count in transpile(dst, world, path),
          "...one such room is enough")
    world["scene"][0]["tileset"] = shared
    for table in (False, True):
        world.setdefault("world", {})["paint_table"] = table
        text = transpile(dst, world, path)
        check("const TILE_COUNT: u8 = 1\n" in text and "const TILESET: array[u8, 16]" in text,
              "every room has its own: one blank tile (paint_table %s)" % table)
    rom, log, _src = build(dst, "gameboy")
    check(rom, "it builds with the shell's boot upload", log[-400:])


def main():
    print("=== anim_clips_test ===")
    try:
        import pyboy  # noqa: F401
    except ImportError:
        print("  (skip: no PyBoy)")
        return 0
    if not mosaik8_build.gbdk_available():
        print("  (skip: no GBDK)")
        return 0
    for part in (the_clips, the_shared_tileset):
        tmp = tempfile.mkdtemp(prefix="animclips_")
        try:
            part(tmp)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    print("ALL PASS" if not FAILS else "%d FAILURE(S)" % len(FAILS))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
