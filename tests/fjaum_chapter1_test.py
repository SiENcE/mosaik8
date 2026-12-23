#!/usr/bin/env python3
"""vm-fjaum's Chapter 1 data (C1d), run in the reference VM.

C1d is game DATA only (no opcode, no RPN token the game did not use):

- the encounter tables: `zones` (each zone's first row) and `wild` (sp, lv,
  span, w: `w` the cumulative weight out of 100); `encounter_tick` rolls
  r = rand(100) and walks the zone's rows while r >= w, the level is
  lv + rand(240) % span. Zone 1 Mosagata's grass, 2 Mosaskog's ferns, 3 the
  Hryggstig's heath grass;
- the grass is COUNTED (grass_in_N +1 and sets the zone, grass_out -1, never
  below 0): the engine spawns the next rect's enter before the last one's
  leave, so a 1 / 0 latch read "out" after a step from one rect into a
  touching one;
- the four Chapter 1 trainers (`trainers` rows 2..5, flag bits 2..5, three
  `tparty` rows each) and the Moss Keeper (row 1), each with a talk script:
  no party, the challenge and the battle, the line after a win;
- the six new species (16..21, the species art step): their rows and
  learnsets, "?????" after them in the `species` list, an 11-letter name
  spelled in the battle HUD (four packed `names` cells), and each line's
  refraction at 12, its Dex bits in the second cell.

The driver is `fjaum_battle_test.Game`.

    python tests/fjaum_chapter1_test.py [--project DIR]
"""
import re
import sys
import tomllib

import fjaum_battle_test as bt

check, FAILS = bt.check, bt.FAILS
TALKS = {1: "keeper", 2: "farmhand", 3: "forager", 4: "pilgrim", 5: "alpinist"}


def seq(*vals):
    """A PRNG that answers `vals` in order, then 0."""
    it = iter(vals)
    return lambda: next(it, 0)


def lcg(seed):
    st = [seed * 7919 + 1]

    def rnd():
        st[0] = (st[0] * 1103515245 + 12345) & 0x7FFFFFFF
        return st[0] >> 8
    return rnd


def tick(g, zone, r, lv_roll, **kw):
    """encounter_tick once: the 1-in-10 roll hits (0), then r, then the level roll."""
    heap = {"in_grass": 1, "party_n": 1, "zone": zone, "grace": 0, "lx": 1, "f_sp": 255, "f_lv": 0}
    heap.update(kw)
    return g.run("encounter_tick", heap, rnd=seq(0, r, lv_roll), frames=200)


def encounters(g):
    print("\n[encounters: the zone tables]")
    wild, zones = g.tab["wild"], g.tab["zones"]
    check("zone 0 is no zone; zones 1..3 (Mosagata, Mosaskog, the Hryggstig)",
          zones["rows"][0] == [255] and len(zones["rows"]) == 4, zones["rows"])
    for z in range(1, len(zones["rows"])):
        i, lo, seen = zones["rows"][z][0], 0, []
        while True:
            sp, lv, span, w = wild["rows"][i]
            for r in sorted({lo, w - 1}):
                for roll in sorted({0, span - 1, 239}):
                    vm = tick(g, z, r, roll)
                    want = lv + roll % span
                    ok = (g.h(vm, "f_sp") == sp and g.h(vm, "f_lv") == want
                          and vm.change_log and vm.change_log[-1][0] == 3)
                    seen.append(ok)
                    if not ok:
                        check("zone %d, r %d, level roll %d: species %d lv %d, the battle room"
                              % (z, r, roll, sp, want), False,
                              (g.h(vm, "f_sp"), g.h(vm, "f_lv"), vm.change_log))
            lo = w
            if w >= 100:
                break
            i += 1
        check("zone %d: every row's first and last r, every level of its span (%d runs)" % (z, len(seen)),
              all(seen))
    vm = tick(g, 1, 0, 0, in_grass=2)
    check("two rects at once (in_grass 2) still roll", vm.change_log and vm.change_log[-1][0] == 3)
    vm = tick(g, 1, 0, 0, in_grass=0)
    check("out of the grass (in_grass 0): nothing", not vm.change_log and g.h(vm, "f_sp") == 255)
    heap = {"in_grass": 1, "party_n": 1, "zone": 2, "grace": 0, "lx": 1}
    vm = g.run("encounter_tick", heap, rnd=seq(10), frames=200)
    check("the 1-in-10 roll missing (10): nothing", not vm.change_log)
    counts = {}
    for seed in range(300):
        vm = g.run("encounter_tick", {"in_grass": 1, "party_n": 1, "zone": 1, "grace": 0, "lx": 1},
                   rnd=lcg(seed), frames=200)
        if vm.change_log:
            counts[g.h(vm, "f_sp")] = counts.get(g.h(vm, "f_sp"), 0) + 1
    want = {wild["rows"][i][0] for i in range(zones["rows"][1][0], zones["rows"][2][0])}
    check("Mosagata draws only its own species (%s)" % sorted(counts), set(counts) <= want and counts, counts)


def grass(g):
    print("\n[the grass is counted]")
    for z in (1, 2, 3):
        vm = g.run("grass_in_%d" % z, {"in_grass": 0, "zone": 0}, frames=20)
        a = (g.h(vm, "in_grass"), g.h(vm, "zone"))
        vm = g.run("grass_in_%d" % z, {"in_grass": 1, "zone": 0}, frames=20)
        check("grass_in_%d: in (0 -> 1, 1 -> 2), zone %d" % (z, z),
              a == (1, z) and (g.h(vm, "in_grass"), g.h(vm, "zone")) == (2, z), (a, g.h(vm, "in_grass")))
    vm = g.run("grass_in_3", {"in_grass": 1, "zone": 2}, frames=20)
    check("the next rect's enter first: 2, zone 3", g.h(vm, "in_grass") == 2 and g.h(vm, "zone") == 3)
    vm = g.run("grass_out", {"in_grass": 2}, frames=20)
    check("...then the last one's leave: still in (1)", g.h(vm, "in_grass") == 1)
    vm = g.run("grass_out", {"in_grass": 0}, frames=20)
    check("a leave with nothing in never goes below 0", g.h(vm, "in_grass") == 0)


def trainers(g):
    print("\n[the Chapter 1 trainers and the Keeper]")
    tr, tp = g.tab["trainers"], g.tab["tparty"]
    names = tr["row_names"]
    check("rows: wren, moss_keeper, farmhand, forager, pilgrim, alpinist",
          names == ["wren", "moss_keeper", "farmhand", "forager", "pilgrim", "alpinist"], names)
    col = {c: i for i, c in enumerate(tr["columns"])}
    flags = [tr["rows"][k][col["flag"]] for k in range(len(names))]
    check("each its own flag bit (%s)" % flags, flags == list(range(len(names))))
    for k in range(2, len(names)):
        first = tp["rows"][tr["rows"][k][col["tp"]]]
        vm = g.run("trainer_start", {"trn": k}, frames=300)
        check("%s (row %d): first %s, trainer %d, the battle room" % (names[k], k, first, k + 1),
              [g.h(vm, "f_sp"), g.h(vm, "f_lv")] == first and g.h(vm, "trainer") == k + 1
              and vm.change_log and vm.change_log[-1][0] == 3, (g.h(vm, "f_sp"), g.h(vm, "f_lv")))
    for k, n in TALKS.items():
        bit = 1 << tr["rows"][k][col["flag"]]
        vm = g.run(n + "_talk", {"party_n": 1, "flags": 0}, frames=900)
        check("%s_talk: the challenge, then the battle (trainer %d)" % (n, k + 1),
              g.said(vm, n + "_hi") and g.h(vm, "trainer") == k + 1 and vm.change_log
              and vm.change_log[-1][0] == 3 and g.h(vm, "flags") == 0)
        vm = g.run(n + "_talk", {"party_n": 1, "flags": bit}, frames=900)
        check("...beaten: the after line, no battle", g.said(vm, n + "_after") and not vm.change_log)
        vm = g.run(n + "_talk", {"party_n": 0, "flags": 0}, frames=900)
        check("...no party: come back", g.said(vm, "trainer_no_party") and not vm.change_log)
    # a won battle against the farmhand's last member: gold, the flag, no badge
    last = [r for r in tp["rows"][tr["rows"][2][col["tp"]]:][:3] if r[0] != 255]
    heap = {"p_sp+0": 2, "p_lv+0": 30, "p_hp+0": 200, "party_n": 1, "lead": 0,
            "p_mv+0": 2, "p_mv+1": 255, "p_mv+2": 255, "p_mv+3": 255,
            "f_sp": last[-1][0], "f_lv": last[-1][1], "trainer": 3, "trn": 2,
            "tslot": len(last) - 1, "gold": 0, "flags": 0, "badges": 0}
    vm = g.run("battle", heap, picks=[0, 0] * 40, rnd=lcg(5), frames=30000)
    # since G2 the prize is the class's pay x the last member's level
    tc = g.tab["tclass"]
    pay = tc["rows"][tr["rows"][2][col["cls"]]][tc["columns"].index("pay")]
    gold = pay * last[-1][1]
    check("the farmhand's last falls: %d gold, flag bit 2, no badge" % gold,
          g.h(vm, "gold") == gold and g.h(vm, "flags") == 4 and g.h(vm, "badges") == 0
          and g.said(vm, "battle_trainer_paid"), (g.h(vm, "gold"), g.h(vm, "flags")))


NEW = ["borri", "borrhar", "blomi", "blomkragi", "skridla", "skridfot"]
LETTERS = " ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def new_species(g):
    print("\n[the six new species]")
    sp, ls = g.tab["species"], g.tab["learnset"]
    col = {c: i for i, c in enumerate(sp["columns"])}
    check("22 species, the new six at 16..21 in line order",
          len(sp["rows"]) == 22 and sp["row_names"][16:] == NEW, sp["row_names"][16:])
    for i in range(16, 22):
        at = sp["rows"][i][col["ls"]]
        rows = ls["rows"][at:at + 4]
        check("%s: learnset rows %d.. are its own (RAM at 1, its element at 1, a 3rd at 4, a 4th at 10)"
              % (NEW[i - 16], at),
              [r[0] for r in rows] == [i] * 4 and [r[1] for r in rows] == [1, 1, 4, 10] and rows[0][2] == 0, rows)
    with open(bt.os.path.join(bt.project_arg(), "scripts", "battle.evt.toml"), "rb") as f:
        walks = [s for s in tomllib.load(f)["script"] if s["name"] in ("learn_moves", "learn_new")]
    bounds = set(re.findall(r"'cond': 'lr < (\d+)'", repr(walks)))
    check("the learnset ends with the last species' rows, and both walks read to its length (%d)"
          % len(ls["rows"]),
          max(r[0] for r in ls["rows"]) == 21 and bounds == {str(len(ls["rows"]))}, bounds)
    # a foe's moves (learn_moves, k = 3 -> f_mv): the walk past a species'
    # rows jumps to the table's end, so it must END for every species
    for q, want in ((0, [0, 1, 7, 255]), (15, [0, 5, 7, 255]), (21, [0, 3, 7, 255])):
        vm = g.run("learn_moves", {"q_sp": q, "q_lv": 5, "k": 3}, frames=600)
        got = [g.h(vm, "f_mv+%d" % j) & 0xFF for j in range(4)]
        check("learn_moves ends for species %d at lv 5: f_mv %s" % (q, want), g.done and got == want, (g.done, got))
    with open(bt.os.path.join(bt.project_arg(), "scripts", "dialogue.toml"), "rb") as f:
        items = tomllib.load(f)["lists"]["species"]["items"]
    check("the species list: the names in id order, then ????? (the Dex's unknown entry, 22)",
          [x.lower() for x in items[16:22]] == NEW and items.index("?????") == 22, items[14:])
    vm = g.run("draw_names", {"f_sp": 21, "m_sp": 17}, frames=200)
    cells = list(vm.bkg_tiles.values())
    base = cells[10]                    # SKRIDFOT is 8 letters: its 11th cell is the blank
    spell = lambda vs: "".join(LETTERS[v - base] if 0 <= v - base < len(LETTERS) else "#" for v in vs)  # noqa: E731
    check("the HUD spells the foe SKRIDFOT and the lead BORRHAR (11 cells each)",
          len(cells) == 22 and spell(cells[:11]) == "SKRIDFOT   " and spell(cells[11:]) == "BORRHAR    ",
          (spell(cells[:11]), spell(cells[11:])))
    for a in (16, 18, 20):
        b = sp["rows"][a][col["evo_to"]]
        lv = sp["rows"][a][col["evo_lv"]]
        vm = g.run("refract", {"m_sp": a, "m_lv": 12, "m_hp": 10, "m_mhp": 50, "p_sp+0": a}, frames=900)
        check("%s refracts at %d into %s, owned and seen (Dex cell 1, bit %d)"
              % (NEW[a - 16].upper(), lv, (sp["row_names"][b] if b < len(sp["row_names"]) else str(b)).upper(), b & 15),
              lv == 12 and g.h(vm, "m_sp") == b and g.h(vm, "dex_own+1") & (1 << (b & 15))
              and g.h(vm, "dex_seen+1") & (1 << (b & 15)), (g.h(vm, "m_sp"), g.h(vm, "dex_own+1")))
    check("the stage 2s refract with Chapter 2 (evo_lv 0, evo_to 255)",
          all(sp["rows"][i][col["evo_lv"]] == 0 and sp["rows"][i][col["evo_to"]] == 255 for i in (17, 19, 21)))


LYNGI, ELDI, GRJOTI = 0, 3, 9


def party(sp, **kw):
    d = {"party_n": len(sp), "lead": 0}
    for k, s in enumerate(sp):
        d.update({"p_sp+%d" % k: s, "p_lv+%d" % k: 5, "p_hp+%d" % k: 20})
    d.update(kw)
    return d


def party_order(g):
    print("\n[the party order (C1e): any member leads]")
    vm = g.run("party_card", party([ELDI, LYNGI], k=1, q_sp=LYNGI), picks=[2], frames=900)
    check("the card's LEAD makes member k the lead (lead 0 -> 1) and says so",
          g.h(vm, "lead") == 1 and g.said(vm, "menu_leads"), (g.h(vm, "lead"), g.menus))
    vm = g.run("party_card", party([ELDI, LYNGI], k=1, q_sp=LYNGI), picks=[0], frames=900)
    check("...NEXT leaves the lead alone", g.h(vm, "lead") == 0 and not g.said(vm, "menu_leads"))
    g.run("menu_party", party([ELDI, LYNGI, GRJOTI], lead=1), picks=[0, 0, 0],
          frames=3000, snap=["menu_card"])
    seen = [g.hs(sn, "q_sp") for sn in g.snaps]
    check("the party list starts at the lead (lead 1: LYNGI, GRJOTI, ELDI)",
          seen == [LYNGI, GRJOTI, ELDI], seen)
    g.run("menu_party", party([ELDI, LYNGI, GRJOTI], lead=1), picks=[0, 0, 0],
          frames=3000, snap=["menu_card2", "menu_card2_lead"])
    pages = [(g.hs(sn, "q_sp"), sn_ref) for sn, sn_ref in zip(g.snaps, g.snap_refs)]
    check("the lead's card says LEAD (its second page), the others' do not",
          pages == [(LYNGI, "menu_card2_lead"), (GRJOTI, "menu_card2"), (ELDI, "menu_card2")], pages)
    lead_text = g.defs["menu_card2_lead"]["text"]
    width = max(len(ln.replace("$facet[q_fac]$", "STEADY").replace("$q_spd$", "99")
                    .replace("$q_foc$", "99").replace("$gemn[q_gem]$", "STONE GEM"))
                for ln in lead_text.split("\n"))
    check("...and its longest line fits the box's 18 columns (the longest facet)",
          lead_text.startswith("LEAD  ") and lead_text.count("\n") == 2 and width <= 18, (width, lead_text))
    for name, extra in (("encounter_tick", {"in_grass": 1, "zone": 1, "grace": 0, "lx": 1}),
                        ("trainer_start", {"trn": 2})):
        vm = g.run(name, party([ELDI, LYNGI], lead=1, m_sp=GRJOTI, **extra),
                   rnd=lambda: 0, frames=300)
        check("%s: m_sp is the LEAD's species when the battle room is asked for "
              "(the back view is [kind_variants.ally] on m_sp, resolved at the room load)" % name,
              vm.change_log and vm.change_log[-1][0] == 3 and g.h(vm, "m_sp") == LYNGI,
              (vm.change_log, g.h(vm, "m_sp")))
    # since G2 the battle reads `act` (`pick_act` copies `lead` before it starts)
    heap = party([ELDI, LYNGI], lead=1, act=1, f_sp=GRJOTI, f_lv=2)
    heap.update({"p_lv+1": 8, "p_hp+1": 50, "p_mv+4": 0, "p_mv+5": 255, "p_mv+6": 255, "p_mv+7": 255,
                 "p_mv+0": 0, "p_mv+1": 255, "p_mv+2": 255, "p_mv+3": 255})
    vm = g.run("battle", heap, picks=[0, 0] * 40, rnd=lcg(3), frames=20000)
    check("a battle with lead 1 (act 1): slot 1 fights and is stored (XP up, HP its m_hp), slot 0 untouched",
          g.h(vm, "f_hp") == 0 and g.h(vm, "p_xp+1") > 0 and g.h(vm, "p_hp+1") == g.h(vm, "m_hp")
          and g.h(vm, "p_xp+0") == 0 and g.h(vm, "p_hp+0") == 20,
          (g.h(vm, "f_hp"), g.h(vm, "p_xp+1"), g.h(vm, "p_hp+1"), g.h(vm, "m_hp"), g.h(vm, "p_xp+0")))


def forget(g):
    print("\n[forget which? (C1e): a fifth move]")
    # LYNGI reaching lv 4 meets HERDA (7) holding RAM, TEINSLAG, SKVETTA, GRJOTKAST
    # (member 1 out: `act`, since G2)
    full = {"m_sp": LYNGI, "m_lv": 4, "lead": 1, "act": 1,
            "p_mv+4": 0, "p_mv+5": 1, "p_mv+6": 2, "p_mv+7": 3,
            "p_pu+4": 5, "p_pu+5": 5, "p_pu+6": 5, "p_pu+7": 5}
    for slot in range(4):
        vm = g.run("learn_new", full, picks=[slot], frames=2000, snap=["battle_forgot"])
        mv = [g.h(vm, "p_mv+%d" % (4 + j)) for j in range(4)]
        want = [0, 1, 2, 3]
        want[slot] = 7
        check("a full set asks; slot %d forgotten -> %s (its uses 0), the others kept, "
              "'IT FORGOT' names the old move" % (slot, want),
              g.said(vm, "battle_forget_ask") and mv == want and g.h(vm, "p_pu+%d" % (4 + slot)) == 0
              and len(g.snaps) == 1 and g.hs(g.snaps[0], "r") == slot, (mv, g.menus))
    vm = g.run("learn_new", full, picks=[-1], frames=2000)
    check("...B keeps all four and says it did not learn",
          [g.h(vm, "p_mv+%d" % (4 + j)) for j in range(4)] == [0, 1, 2, 3]
          and g.said(vm, "battle_cant_learn") and not g.said(vm, "battle_forgot"))
    vm = g.run("learn_new", dict(full, **{"p_mv+7": 255}), frames=2000)
    check("a free slot still learns without asking",
          g.h(vm, "p_mv+7") == 7 and g.said(vm, "battle_learned") and not g.said(vm, "battle_forget_ask"))
    vm = g.run("learn_new", dict(full, m_lv=5), frames=2000)
    check("no move at this level: nothing asked", not g.said(vm, "battle_forget_ask")
          and not g.said(vm, "battle_learned"))


BLOMI = 18
#: the gate (fjaum_ridge.hew_rect: cells 45..48) and the two spots just
#: outside it a refused player is walked back to; the bush is actor slot 1
THORN_X, BACK_W, BACK_E, BUSH = 23 * 16, 344, 392, 1


def at(x, bush=1):
    """setup: the player at (x, 80) on the ledge, the bush active or not."""
    def f(vm):
        vm.player_x, vm.player_y = x, 80
        vm.actors[BUSH].active = bush
    return f


def hew(g):
    print("\n[Hew (C1e): the thorn bush on the Hryggstig]")
    for label, heap, said in (("no MOSS badge", party([LYNGI]), "hew_bar"),
                              ("the badge, no leaf member", party([ELDI, GRJOTI], badges=1),
                               "hew_need_leaf")):
        vm = g.run("hew_gate", dict(heap, flags=0), frames=1500, setup=at(360))
        check("%s: '%s', walked back west out of the gate (x %d), the flag clear, the bush stays"
              % (label, said, BACK_W), g.said(vm, said) and vm.player_x == BACK_W
              and g.h(vm, "flags") == 0 and vm.actors[BUSH].active == 1,
              (vm.text_log, vm.player_x, g.h(vm, "flags")))
    vm = g.run("hew_gate", dict(party([LYNGI]), flags=0), frames=1500, setup=at(376))
    check("...from the east side it walks back east (x %d)" % BACK_E, vm.player_x == BACK_E, vm.player_x)
    for slot in (0, 1, 2):
        sp = [ELDI, GRJOTI, ELDI]
        sp[slot] = BLOMI
        vm = g.run("hew_gate", dict(party(sp, badges=1), flags=5), picks=[0], frames=1500, setup=at(360))
        check("the badge + BLOMI (leaf) in slot %d: asked, HEW: flag bit 6 (the others kept), "
              "the bush retires, the player stays, the text names BLOMI" % slot,
              g.said(vm, "hew_ask") and g.said(vm, "hew_done") and g.h(vm, "flags") == 5 | 64
              and vm.actors[BUSH].active == 0 and vm.player_x == 360 and g.h(vm, "q_sp") == BLOMI,
              (vm.text_log, g.h(vm, "flags"), vm.actors[BUSH].active, vm.player_x))
    vm = g.run("hew_gate", dict(party([LYNGI], badges=1), flags=0), picks=[1], frames=1500, setup=at(360))
    check("...LEAVE: walked back, nothing hewn", vm.player_x == BACK_W and g.h(vm, "flags") == 0
          and vm.actors[BUSH].active == 1)
    vm = g.run("hew_gate", dict(party([ELDI]), flags=64), frames=600, setup=at(360))
    check("hewn already (flag bit 6): nothing said, nobody moved", not vm.text_log and vm.player_x == 360)
    # the world the script's numbers belong to (fjaum_ridge.py writes it)
    import os
    import tomllib
    with open(os.path.join(bt.project_arg(), "world.toml"), "rb") as f:
        world = tomllib.load(f)
    ridge = next(s for s in world["scene"] if s["name"] == "ridge")
    actors = [o for o in ridge["object"] if o["kind"] != "player"]
    bush = [k for k, o in enumerate(actors) if o["kind"] == "thorns"]
    gate = [t for t in world["trigger"] if t.get("from") == "ridge" and t.get("on_enter") == "hew_gate"]
    ok = len(bush) == 1 and len(gate) == 1
    if ok:
        o, t = actors[bush[0]], gate[0]
        x0, x1, y1 = t["tx"] * 8, (t["tx"] + t["tw"]) * 8, (t["ty"] + t["th"]) * 8
        ok = (bush[0] == BUSH and o["x"] == THORN_X and o.get("on_init") == "thorns_init"
              and x0 < o["x"] and o["x"] + 16 < x1 and y1 >= o["y"] + 14
              and t["ty"] * 8 <= o["y"] - 21 + 16
              and BACK_W + 16 <= x0 and BACK_E >= x1
              and world["kind_palettes"]["thorns"] < 4
              and ridge["spr_palettes"][world["kind_palettes"]["thorns"]]
              == next(i for i, p in enumerate(world["palette"]) if p["name"] == "spr_thorns"))
    check("the world: the bush is the Hryggstig's actor %d at x %d with its On Init, the gate covers it "
          "and the air a 21 px jump clears above it, the walk-back spots lie outside the gate, its "
          "palette is loaded at its slot" % (BUSH, THORN_X), ok, (bush, gate))


def pause_again(g):
    """The pause watcher survives a closed menu (found 2026-11-20): menu_watch
    CALLs pause_menu, and a called script that ends without `ret` ends its
    caller too, so START did nothing after the first closed menu until a room
    load restarted the watcher."""
    print("\n[the pause menu opens again in the same room]")
    vm = bt.RefVM(g.prog.code, entry=g.prog.offsets["menu_watch"], heap=g.n, tables=g.prog.tables_blob)
    opens, was = 0, False
    for f in range(3 * 150):
        phase = f % 150
        vm.frame(held=("start",) if phase < 10 else (), b_pressed=40 <= phase < 50)
        opens += vm.menu_open and not was
        was = vm.menu_open
    check("START, B, three times over: the menu opens each time and the watcher lives on",
          opens == 3 and vm.any_active_threads(), (opens, vm.any_active_threads()))


def main():
    print("=== fjaum_chapter1_test ===")
    g = bt.Game(bt.project_arg())
    for fn in (encounters, grass, trainers, new_species, party_order, forget, hew, pause_again):
        fn(g)
    print("\n%s" % ("ALL PASS" if not FAILS else "%d FAILED" % len(FAILS)))
    for f in FAILS:
        print("  - " + f)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
