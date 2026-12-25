#!/usr/bin/env python3
"""`studio.toml [sprites] residency = "auto"`: a kind finds its own sheet.

Without it an imported sheet reached the console only when the shell uploaded
it by hand. Pinned: the order of the rule (resting clip frame, link, name,
`<kind>_...`), a still clip for a kind without one, what is refused and why,
that every other project's data comes back untouched, and that the generated
modules of an auto project are the ones the same project gets written out by
hand with `residency = "room"`.
"""
import contextlib
import copy
import io
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

import toml                                                     # noqa: E402

import mosaik_assets                                            # noqa: E402
import mosaik_vm                                                # noqa: E402
from mosaik_vm.isa import VmError                               # noqa: E402
from mosaik_vm.kindsheets import load_studio, resolve_auto, unseen_kinds      # noqa: E402

FAILS = []
GREY = [(255, 255, 255), (170, 170, 170), (85, 85, 85), (0, 0, 0)]


def check(label, cond, note=""):
    print("[%s] %s%s" % ("PASS" if cond else "FAIL", label,
                         ("  -- %s" % note) if note else ""))
    if not cond:
        FAILS.append(label)


def sheet(root, path, names, w=8, h=8, manifest=True):
    png = os.path.join(root, path)
    os.makedirs(os.path.dirname(png), exist_ok=True)
    mosaik_assets.write_png_indexed(
        png, w * len(names), h,
        [[(x + y + i) % 4 for i in range(len(names)) for x in range(w)] for y in range(h)],
        GREY)
    if manifest:
        mosaik_assets.write_sprite_manifest(
            png, [(n, [i * w, 0, w, h]) for i, n in enumerate(names)])


def project(tmp, name, kinds, sheets, studio):
    root = os.path.join(tmp, name)
    os.makedirs(os.path.join(root, "src"))
    for path, names, kw in sheets:
        sheet(root, path, names, **kw)
    with open(os.path.join(root, "mosaik.toml"), "w", encoding="utf-8") as f:
        toml.dump({"project": {"name": name, "target_platforms": ["gameboy", "sms"]},
                   "assets": {"sprites": [p for p, _n, _k in sheets]}}, f)
    room = [[0] * 20 for _ in range(18)]
    with open(os.path.join(root, "assets", "world.toml"), "w", encoding="utf-8") as f:
        toml.dump({"world": {"module": "scenes", "map_w": 20, "map_h": 18, "vm": True},
                   "tileset": {"pngs": [os.path.basename(sheets[0][0])]},
                   "kinds": {k: i for i, k in enumerate(kinds)},
                   "scene": [{"name": "a", "map": room, "object": [
                       {"kind": k, "x": 16 + 16 * i, "y": 16, "id": i}
                       for i, k in enumerate(kinds)]}]}, f)
    with open(os.path.join(root, "studio.toml"), "w", encoding="utf-8") as f:
        toml.dump(studio, f)
    return root


def refused(root):
    try:
        load_studio(root)
    except VmError as exc:
        return str(exc)
    return ""


def main():
    tmp = tempfile.mkdtemp(prefix="autospr_")
    try:
        kinds = ["player", "cat", "dog", "owl", "rat", "bat", "ghost"]
        sheets = [("assets/hero.png", ["hero_a", "hero_b"], {}),
                  ("assets/pets.png", ["cat_0", "cat_1", "dog"], {}),
                  ("assets/owl.png", ["owl"], {"w": 16, "h": 16, "manifest": False}),
                  ("assets/vermin.png", ["flea", "louse"], {}),
                  ("assets/night.png", ["bat_1", "bat_0"], {})]
        studio = {"sprites": {"residency": "auto"},
                  "kind_sprites": {"player": "hero_b", "cat": "louse", "dog": "no_such", "rat": "vermin"},
                  "animations": {"cat": {
                      "default_state": "walk",
                      "walk": {"period": 8, "down": ["cat_1"], "right": ["cat_0"]}}}}
        root = project(tmp, "auto", kinds, sheets, studio)
        got = load_studio(root)
        check("each kind's sheet", got["kind_sprites"] == {
            "player": "hero", "cat": "pets", "dog": "pets", "owl": "owl",
            "rat": "vermin", "bat": "night"}, repr(got["kind_sprites"]))
        check("it is per-room residency from there on",
              got["sprites"]["residency"] == "room")
        still = {k: got["animations"][k]["idle"]["frames"]
                 for k in ("player", "dog", "owl", "rat", "bat")}
        check("a kind without clips stands still as its sprite", still == {
            "player": ["hero_b"], "dog": ["dog"], "owl": ["owl"], "rat": ["flea"],
            "bat": ["bat_0"]}, repr(still))
        check("an authored clip is untouched",
              got["animations"]["cat"] == studio["animations"]["cat"])
        check("a kind with no picture is left out", "ghost" not in got["animations"])
        with open(os.path.join(root, "studio.toml"), encoding="utf-8") as f:
            check("the file itself is not written", toml.load(f) == studio)
        given = copy.deepcopy(studio)
        resolve_auto(root, given)
        check("the caller's data is not changed", given == studio)

        check("a placed kind with no picture is named, with its room",
              unseen_kinds(root) == [("ghost", ["a"])], repr(unseen_kinds(root)))
        import mosaik8_build as mb
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            mb.MosaikBuilder._report_unseen_kinds(root)
        check("... and the build warns of it",
              "⚠️ 'ghost' has no picture" in out.getvalue() and "(in a)" in out.getvalue()
              and out.getvalue().count("\n") == 1, out.getvalue().strip())

        for data in ({}, {"sprites": {"residency": "room"}, "kind_sprites": {"a": "b"}},
                     {"kind_sprites": {"player": "hero_b"}}):
            check("no auto, no change: %r" % data, resolve_auto(root, data) is data)

        # the generated modules are the hand-written residency project's
        hand = os.path.join(tmp, "hand")
        shutil.copytree(root, hand)
        with open(os.path.join(hand, "studio.toml"), "w", encoding="utf-8") as f:
            toml.dump(got, f)
        check("a project that is not on auto is told nothing", unseen_kinds(hand) == [])
        texts = []
        for r in (root, hand):
            mosaik_vm.generate_clips(r)
            mosaik_vm.generate_rooms(r)
            texts.append([open(os.path.join(r, "src", m), encoding="utf-8").read()
                          for m in ("clips.mos", "rooms.mos")])
        check("the same modules as written out by hand", texts[0] == texts[1])
        check("... that upload each sheet", all(
            "sprite.set_data(vb, %s_tile_count" % s in texts[0][1]
            for s in ("hero", "pets", "owl", "vermin", "night")))

        two = project(tmp, "two", ["cat"], sheets, {
            "sprites": {"residency": "auto"},
            "animations": {"cat": {"idle": {"frames": ["cat_0", "flea"]}}}})
        why = refused(two)
        check("two sheets for one kind are refused, by name",
              "cat" in why and "pets.png" in why and "vermin.png" in why, why)
        deep = project(tmp, "deep", ["cat"], [
            ("assets/hero.png", ["hero"], {}), ("assets/sub/cat.png", ["cat"], {})],
            {"sprites": {"residency": "auto"}})
        check("a sheet in a subfolder is refused, by name",
              "assets/sub/cat.png" in refused(deep), refused(deep))
        check("... and stops the build with the reason",
              mb.MosaikBuilder._auto_sprites_problem(deep) == refused(deep)
              and mb.MosaikBuilder._auto_sprites_problem(root) == "")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("\n%s" % ("All tests passed." if not FAILS else "FAILED: %s" % FAILS))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
