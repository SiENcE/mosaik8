#!/usr/bin/env python3
"""A box close on SMS / Game Gear keeps script-written background tiles.

On these consoles a dialogue box or menu is plotted INTO the scene tilemap,
and its close repairs the room (rooms.mos `redraw_rows`). For a room small
enough to paint that was `scenes.paint`, which uploads the whole TILESET as
well as the map - so every tile a script had rewritten (`bkg_tile`, the
`[[replace_tile]]` bank) went back to its room art at the first close.
vm-fjaum's battle HUD (names, level digits, HP bars) vanished on the SMS the
moment the first box closed; the Game Boy keeps its box on the window and
never repaints. The upload also stopped the picture for up to a second.

The close now writes the box's ROWS of the map and nothing else, in every
world. This checks, on copies of vm-fjaum (with and without glyph_text, with
and without a replacement bank), that the generated close calls neither
`scenes.paint` nor a tileset upload, and that a room LOAD still paints. The
ROM side (the HUD's ink survives the close, GB and SMS) is
`projects/vm-fjaum/verify.py`, run by `project_verify_test`; the picture after
the close is `box_close_restores_test`.

    python tests/smsgg_box_repaint_test.py
"""
import io
import os
import re
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

import regen_generated  # noqa: E402

PROJECT = os.path.join(ROOT, "projects", "vm-fjaum")
FAILS = []


def check(label, cond, detail=""):
    print("  [%s] %s" % ("PASS" if cond else "FAIL", label))
    if not cond:
        FAILS.append(label + ((" -- " + str(detail)[:400]) if detail else ""))


def generate(tmp, arm, glyph=True, repl=True):
    """(scenes.mos text, rooms.mos text) of a copy with the two facts set."""
    root = os.path.join(tmp, arm)
    shutil.copytree(PROJECT, root, ignore=shutil.ignore_patterns("build"))
    sp = os.path.join(root, "studio.toml")
    s = io.open(sp, encoding="utf-8").read()
    assert re.search(r"(?m)^glyph_text = true$", s), "vm-fjaum sets glyph_text"
    if not glyph:
        s = re.sub(r"(?m)^glyph_text = true$", "glyph_text = false", s)
        io.open(sp, "w", encoding="utf-8", newline="\n").write(s)
    if not repl:
        wp = os.path.join(root, "world.toml")
        w = io.open(wp, encoding="utf-8").read()
        n = len(re.findall(r"(?m)^\[\[replace_tile\]\]$", w))
        assert n, "vm-fjaum has a replacement bank"
        # drop every [[replace_tile]] table (each runs to the next header)
        w = re.sub(r"(?ms)^\[\[replace_tile\]\]\n.*?(?=^\[|\Z)", "", w)
        io.open(wp, "w", encoding="utf-8", newline="\n").write(w)
    out = {}
    for mod in ("scenes", "rooms"):
        path = os.path.join(root, "src", mod + ".mos")
        out[mod] = regen_generated._new_text(root, path, mod)
    return out["scenes"], out["rooms"]


def fn(src, name):
    """The body of `function name(` up to the next function."""
    m = re.search(r"function %s\(.*?(?=\n    (?:local )?function |\n    export )" % name,
                  src, re.S)
    return m.group(0) if m else ""


def main():
    print("=== smsgg_box_repaint_test ===")
    tmp = tempfile.mkdtemp(prefix="repaint_")
    try:
        for arm, kw, what in (("both", {}, "a replacement bank AND glyph_text"),
                              ("noglyph", {"glyph": False}, "glyph_text off"),
                              ("norepl", {"repl": False}, "no replacement bank")):
            print("[%s]" % what)
            scenes, rooms = generate(tmp, arm, **kw)
            close = fn(rooms, "redraw_rows")
            check("the close writes rows of the map",
                  "bkg.set_tiles" in close or "refill_band" in close, close)
            check("...and neither paints the room nor uploads its tileset",
                  close and not re.search(r"scenes\.(re)?paint\(|ts_upload|set_data", close),
                  close)
            check("it is the one close the shell registers",
                  "core.set_redraw_rows(redraw_rows)" in rooms
                  and "core.set_redraw(" not in rooms
                  and "core.set_redraw_cols(" not in rooms)
            check("a room LOAD still paints", "scenes.paint(" in rooms)
            check("paint() uploads the tileset with no flag around it",
                  "ts_keep" not in scenes and "function repaint(" not in scenes)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("\n%s" % ("ALL PASS" if not FAILS else "%d FAILED" % len(FAILS)))
    for f in FAILS:
        print("  - " + f)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
