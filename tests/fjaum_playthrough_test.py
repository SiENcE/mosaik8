#!/usr/bin/env python3
"""vm-fjaum: Chapter 1 played through in the reference VM, once per starter
(C1g, the ship check).

The game's own scripts are run in story order on ONE heap carried from each
to the next (the reference VM has no map, so the walking between them is left
out; `verify.py` and `fjaum_collision_test.py` walk the rooms on a ROM):

  NEW GAME (the title), the Elder's starter, Wren, the farmhand (Mossway),
  the forager and the pilgrim (Mosswood), the Moss Keeper (the MOSS badge),
  the alpinist (the Ridgeway), then HEW at the thorn bush, the way to the
  Ridgeway top.

A player who loses goes home healed (the battle's own loss path) and trains
in the tall grass: `encounter_tick` until it starts a wild battle, then the
battle, in the highest zone whose wild levels the lead can take. Before each
trainer the party is healed at home (`mom_talk`). A starter that is not a
LEAF kind buys SHARDs at the shop (`shop_talk`) with the gold it won and
CATCHES a leaf one in the grass, because HEW needs a leaf member. The battle
menus are answered by the battle's own order (the command, then the move or
the shard tier): FIGHT with the move that hits hardest (power x the element
table x accuracy, a move with uses left), CATCH a leaf foe while one is
wanted.

Each starter plays five seeds. Every run must end with every trainer's
flag, the MOSS badge and the bush hewn (flag bit 6), without a "forget
which?" (every Chapter 1 kind knows four moves at most) and with no level
past the chapter's cap; the MEDIAN run of each starter must need at most
WILD_MEDIAN wild battles (one seed's spread hides a doubled grind: a third
of the XP still finished within the worst seed's count). The numbers each
run needed are printed: they are the chapter's balance, read off the game
itself.

    python tests/fjaum_playthrough_test.py [--project DIR] [--seed N (one seed only)]
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fjaum_battle_test as bt  # noqa: E402
from mosaik_vm.refvm import RefVM  # noqa: E402

check, FAILS = bt.check, bt.FAILS
PROJECT = bt.project_arg()

TITLE, MOSSWAY, BATTLE, HOME, SHOP, RIDGE, MOSSWOOD, HALL = 0, 2, 3, 4, 6, 7, 8, 9
STARTERS = (("MOSSLING", 0), ("EMBERKIT", 1), ("BUBBUN", 2))   # the Elder's menu rows
LEAF = 0                                   # the element HEW needs
# story order: (talk script, trainer row, its room)
STORY = (("rival_talk", 0, MOSSWAY), ("farmhand_talk", 2, MOSSWAY),
         ("forager_talk", 3, MOSSWOOD), ("pilgrim_talk", 4, MOSSWOOD),
         ("keeper_talk", 1, HALL), ("alpinist_talk", 5, RIDGE))
ZONES = ((1, MOSSWAY), (2, MOSSWOOD), (3, RIDGE))   # encounter zone, its room
SHARD_WARE, SHARD_PRICE = 1, 50           # `shops` row 1: the SHARD (row 0 is the TONIC)
HEW_X, BUSH = 360, 1                       # the bush's gate (fjaum_chapter1_test.at)
SEEDS = (1, 2, 3, 4, 5)                    # each starter plays all five
WILD_MEDIAN = 60                           # wild battles a run, the median of the five (2026-12-01: 35 / 41 / 42)
TRIES = 12                                 # attempts at one trainer


def lcg(seed):
    st = [seed * 7919 + 1]

    def rnd():
        st[0] = (st[0] * 1103515245 + 12345) & 0x7FFFFFFF
        return st[0] >> 8
    return rnd


class Run:
    """One playthrough: the heap carried between script runs."""

    def __init__(self, g, seed):
        self.g = g
        self.heap = [0] * g.n
        self.rnd = lcg(seed)
        self.said = []                     # every text said, by def name
        self.inv = {v: k for k, v in g.sid.items()}
        t = g.tab
        self.moves, self.species = t["moves"], t["species"]
        self.eltab = [r[0] for r in t["eltab"]["rows"]]
        self.wild = t["wild"]
        self.zfirst = [r[0] for r in t["zones"]["rows"]]
        self.max_lv = 0
        self.catch_want = False
        self.throws = 0

    def c(self, name):
        return bt.s16(self.heap[self.g.at(name)])

    def put(self, name, v):
        self.heap[self.g.at(name)] = v & 0xFFFF

    def col(self, table, name):
        return table["columns"].index(name)

    def play(self, script, scene, pick=None, frames=60000, setup=None):
        """Run `script` in room `scene` from the carried heap; `pick(vm)` answers
        each new menu (None: the first option). Returns the VM; the heap is
        carried on."""
        g = self.g
        vm = RefVM(g.prog.code, entry=g.prog.offsets[script], heap=g.n, tables=g.prog.tables_blob)
        vm.random = self.rnd
        vm.heap[:] = self.heap
        vm.cur_scene = scene
        if setup:
            setup(vm)
        menu_id, target = None, 0
        for f in range(frames):
            if vm.menu_open and menu_id != len(vm.menu_log):
                menu_id = len(vm.menu_log)
                target = pick(vm) if pick else 0
            a = down = b = False
            if vm.menu_open:
                if f % 2 == 0:
                    if target < 0:
                        b = True
                    elif vm.m_cursor < target:
                        down = True
                    else:
                        a = True
            elif vm.box_open:
                a = f % 2 == 0
            vm.frame(a_pressed=a, down=down, b_pressed=b)
            for lv_k in range(3):
                self.max_lv = max(self.max_lv, bt.s16(vm.heap[g.at("p_lv+%d" % lv_k)]))
            if not vm.any_active_threads():
                break
        self.said += [self.inv.get(s, s) for s in vm.text_log]
        self.heap = list(vm.heap)
        self.ended = not vm.any_active_threads()
        return vm

    # --- the battle's menus, in its own order: command, then move or tier
    def battle_picker(self):
        state = {"next": "cmd"}
        mv = self.moves
        pow_, el_, acc_ = self.col(mv, "pow"), self.col(mv, "el"), self.col(mv, "acc")
        sel = self.col(self.species, "el")

        def pick(vm):
            h = lambda n: bt.s16(vm.heap[self.g.at(n)])   # noqa: E731
            kind = state["next"]
            foe_el = self.species["rows"][h("f_sp")][sel]
            wanted = self.catch_want and h("trainer") == 0 and foe_el == LEAF
            if kind == "cmd":
                # a player weakens a leaf foe below half its HP, then throws
                if wanted and h("it_shard") > 0 and 2 * h("f_hp") < h("f_mhp"):
                    state["next"] = "tier"
                    self.throws += 1
                    return 1                                # CATCH
                state["next"] = "move"
                return 0                                    # FIGHT
            state["next"] = "cmd"
            if kind == "tier":
                return 0                                    # SHARD
            lead = h("lead")
            best, score = 0, -1
            for k in range(4):
                m = h("p_mv+%d" % (lead * 4 + k))
                if m < 0 or m >= len(mv["rows"]) or h("p_pu+%d" % (lead * 4 + k)) <= 0:
                    continue
                r = mv["rows"][m]
                s = r[pow_] * self.eltab[r[el_] * 8 + foe_el] * r[acc_]
                if wanted and s > 0:
                    s = 10 ** 6 - s                         # the gentlest hit
                if s > score:
                    best, score = k, s
            return best
        return pick

    def battle(self):
        """The battle room's On Init until it ends; True when it was won
        (it returned to the room it came from, not home)."""
        ret = self.c("ret_room")
        vm = self.play("battle", BATTLE, pick=self.battle_picker(), frames=120000)
        lost = "battle_hurry_home" in [self.inv.get(s) for s in vm.text_log]
        self.battles += 1
        return self.ended and not lost and (not vm.change_log or vm.change_log[-1][0] == ret)

    def heal(self):
        self.play("mom_talk", HOME)

    def lead_lv(self):
        return self.c("p_lv+%d" % self.c("lead"))

    def wild_battle(self):
        """Walk in the best grass until a wild battle starts, then fight it."""
        lv = self.lead_lv()
        zone, room = ZONES[0]
        rows = self.wild["rows"]
        lvc, spc = self.col(self.wild, "lv"), self.col(self.wild, "span")
        for z, r in ZONES:
            last = self.zfirst[z + 1] if z + 1 < len(self.zfirst) else len(rows)
            top = max(rows[i][lvc] + rows[i][spc] - 1 for i in range(self.zfirst[z], last))
            if top <= lv + 1:
                zone, room = z, r
        if self.catch_want:
            zone, room = ZONES[0]          # Mossway: Mossling and Burrbit are leaf kinds
        for step in range(400):
            self.put("in_grass", 1)
            self.put("zone", zone)
            self.put("grace", 0)
            self.put("lx", step + 1)       # the player moved since the last tick
            vm = self.play("encounter_tick", room, frames=600,
                           setup=lambda vm: (setattr(vm, "player_x", 0), setattr(vm, "player_y", 0)))
            if vm.change_log and vm.change_log[-1][0] == BATTLE:
                self.wilds += 1
                won = self.battle()
                if not won:
                    self.losses += 1
                self.heal()                # home is near: every fight starts healed
                return won
        return False

    def has_leaf(self):
        sel = self.col(self.species, "el")
        return any(self.species["rows"][self.c("p_sp+%d" % k)][sel] == LEAF
                   for k in range(self.c("party_n")))

    def get_leaf(self):
        """Buy shards with what was won, then catch a leaf kind in Mossway."""
        self.catch_want = True
        for _ in range(60):
            if self.has_leaf():
                break
            if self.c("it_shard") == 0:
                if self.c("gold") < SHARD_PRICE:
                    return False
                self.play("shop_talk", SHOP, pick=lambda vm: SHARD_WARE
                          if bt.s16(vm.heap[self.g.at("gold")]) >= SHARD_PRICE else 4)
                if self.c("it_shard") == 0:
                    return False
            self.wild_battle()
        self.catch_want = False
        return self.has_leaf()

    def trainer(self, talk, row, room):
        bit = 1 << row
        for _ in range(TRIES):
            if self.c("flags") & bit:
                return True
            self.heal()
            vm = self.play(talk, room)
            if not (vm.change_log and vm.change_log[-1][0] == BATTLE):
                return False
            self.attempts[talk] = self.attempts.get(talk, 0) + 1
            self.levels_at[talk] = self.lead_lv()
            if not self.battle():
                self.losses += 1
                self.heal()
                for _ in range(5):          # train, then try again
                    if self.wilds >= 4 * WILD_MEDIAN:   # hopeless: stop the run
                        return False
                    self.wild_battle()
        return bool(self.c("flags") & bit)

    def hew(self):
        def at(vm):
            vm.player_x, vm.player_y = HEW_X, 80
            vm.actors[BUSH].active = 1
        vm = self.play("hew_gate", RIDGE, pick=lambda vm: 0, frames=3000, setup=at)
        return bool(self.c("flags") & 64) and vm.actors[BUSH].active == 0

    def story(self, starter_row):
        self.battles = self.wilds = self.losses = 0
        self.attempts, self.levels_at = {}, {}
        vm = self.play("title", TITLE)
        steps = {"new game: the home": bool(vm.change_log) and vm.change_log[-1][0] == HOME}
        self.play("elder_talk", 5, pick=lambda vm: starter_row)
        steps["the Elder's starter"] = self.c("party_n") == 1
        for talk, row, room in STORY:
            if row == 1 and not self.has_leaf():
                steps["a leaf fjaum caught"] = self.get_leaf()
            steps[talk] = self.trainer(talk, row, room)
            if not steps[talk]:
                break
        steps["the MOSS badge"] = bool(self.c("badges") & 1)
        if not self.has_leaf():
            steps["a leaf fjaum caught"] = self.get_leaf()
        steps["HEW: the bush is cut (the way to the Ridgeway top)"] = self.hew()
        return steps


def main():
    g = bt.Game(PROJECT)
    seeds = ([int(sys.argv[sys.argv.index("--seed") + 1])] if "--seed" in sys.argv else SEEDS)
    cap = g.tab["chapter"]["rows"][0][0]
    for name, row in STARTERS:
        print("\n[Chapter 1 played through with %s, seeds %s]" % (name, seeds))
        wilds, bad, top, forget = [], {}, 0, 0
        for seed in seeds:
            r = Run(g, seed)
            steps = r.story(row)
            steps["every trainer's flag (bits 0..5) and the bush (bit 6)"] = r.c("flags") & 0x7F == 0x7F
            for label, ok in steps.items():
                if not ok:
                    bad.setdefault(label, []).append(seed)
            wilds.append(r.wilds)
            top = max(top, r.max_lv)
            forget += "battle_forget_ask" in r.said
            party = [(g.tab["species"]["row_names"][r.c("p_sp+%d" % k)], r.c("p_lv+%d" % k))
                     for k in range(r.c("party_n"))]
            print("  seed %d: %d battles (%d wild), %d lost; tries %s; the lead's level at "
                  "each trainer %s; the party at the end %s; gold %d; %d shards thrown"
                  % (seed, r.battles, r.wilds, r.losses, r.attempts, r.levels_at, party,
                     r.c("gold"), r.throws))
        for label in steps:
            check("%s: %s" % (name, label), label not in bad, "failed on seeds %s" % bad.get(label))
        med = sorted(wilds)[len(wilds) // 2]
        check("%s: a median of %d wild battles a run (%s), within the budget of %d"
              % (name, med, wilds, WILD_MEDIAN), med <= WILD_MEDIAN)
        check("%s: no level past the chapter's cap (L%d; the highest was L%d)" % (name, cap, top),
              top <= cap)
        check("%s: no \"forget which?\" (four moves at most in Chapter 1)" % name, forget == 0)
    print("\n%s" % ("ALL PASS" if not FAILS else "%d FAILED" % len(FAILS)))
    for f in FAILS:
        print("  - " + f)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
