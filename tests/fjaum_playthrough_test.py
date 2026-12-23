#!/usr/bin/env python3
"""vm-fjaum: Chapter 1 played through in the reference VM, once per starter
(C1g, the ship check).

The game's own scripts are run in story order on ONE heap carried from each
to the next (the reference VM has no map, so the walking between them is left
out; `verify.py` and `fjaum_collision_test.py` walk the rooms on a ROM):

  NEW GAME (the title), the Elder's starter, Rindil, the farmhand (Mosagata),
  the forager and the pilgrim (Mosaskog), the Moss Keeper (the MOSS badge),
  the alpinist (the Hryggstig), then HEW at the thorn bush, the way to the
  Utsyn.

A player who loses goes home healed (the battle's own loss path) and trains
in the tall grass: `encounter_tick` until it starts a wild battle, then the
battle, in the highest zone whose wild levels the lead can take. After Rindil
it builds a TEAM of three (G2: the whole party fights): a LEAF kind first
when the starter is not one (HEW needs one), then kinds of elements the
party lacks (any kind after 15 looks), with SHARDs from the shop
(`shop_talk`). Before each trainer it drills the weakest member (as the
LEAD, so the XP goes to it) towards the trainer's strongest level, DRILL wild
battles at most, heals at home (`mom_talk`), buys up to five TONICs and makes
the strongest member the lead. The battle menus are answered by the battle's
own order: FIGHT with the move that hits hardest (power x the element table
x accuracy, a move with uses left), ITEM > TONIC under a third of its HP,
ITEM > SHARD at a foe it wants, SWITCH away from a trainer's foe that
doubles on the member out, and after a faint the member standing with the
best match-up. A battle that enters its room again (a trainer's next member,
a send-out, a switch) runs the room's On Init again on the carried heap, as
the game does. (Until 2026-12-15 the bot counted that re-entry as a lost
battle and healed between a trainer's members; one L15 Fjaum does NOT beat
the Moss Keeper.)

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

TITLE, MOSAGATA, BATTLE, HOME, SHOP, RIDGE, MOSASKOG, HALL = 0, 2, 3, 4, 6, 7, 8, 9
STARTERS = (("LYNGI", 0), ("ELDI", 1), ("BOLI", 2))   # the Elder's menu rows
LEAF = 0                                   # the element HEW needs
# story order: (talk script, trainer row, its room)
STORY = (("rival_talk", 0, MOSAGATA), ("farmhand_talk", 2, MOSAGATA),
         ("forager_talk", 3, MOSASKOG), ("pilgrim_talk", 4, MOSASKOG),
         ("keeper_talk", 1, HALL), ("alpinist_talk", 5, RIDGE))
ZONES = ((1, MOSAGATA), (2, MOSASKOG), (3, RIDGE))   # encounter zone, its room
SHARD_WARE, SHARD_PRICE = 1, 50           # `shops` row 1: the SHARD (row 0 is the TONIC)
TONIC_WARE, TONIC_PRICE, TONIC_STOCK = 0, 30, 5   # bought up to 5 before each trainer
HEW_X, BUSH = 360, 1                       # the bush's gate (fjaum_chapter1_test.at)
SEEDS = (1, 2, 3, 4, 5)                    # each starter plays all five
WILD_MEDIAN = 70                           # wild battles a run, the median of the five (2026-12-15, G2 with a raised team: 58 / 61 / 55)
TRIES = 12                                 # attempts at one trainer
TEAM = 3                                   # G2: a full party, caught after Rindil
DRILL = 12                                 # wild battles before a trainer, at most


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
        self.catch_want = False            # False, "leaf" (HEW) or "team" (a new element)
        self.throws = 0
        self.tonics = 0
        self.team_looks = 0                # wild battles spent looking for a team member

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
            said = self.inv.get(vm.text_log[-1]) if vm.text_log else None
            foe_el = self.species["rows"][h("f_sp")][sel]
            if said == "battle_send_which":
                # G2's send-out (after a faint) and SWITCH menu: the member
                # standing with the best match-up against the foe
                best = self.best_member(h, foe_el)
                return 0 if best is None else best
            kind = state["next"]
            wanted = self.wants(h, foe_el)
            if kind == "cmd":
                # G2: a trainer's foe that doubles on the member out, and a
                # member standing that it does not: SWITCH (row 2)
                if h("trainer") > 0 and self.switch_to(h, foe_el) is not None:
                    return 2
                # a player drinks a tonic under a third of its HP
                if h("it_tonic") > 0 and 3 * h("m_hp") < h("m_mhp"):
                    state["next"] = "tonic"
                    self.tonics += 1
                    return 1                                # ITEM (the tonic)
                # a player weakens a leaf foe below half its HP, then throws
                if wanted and h("it_shard") > 0 and 2 * h("f_hp") < h("f_mhp"):
                    state["next"] = "tier"
                    self.throws += 1
                    return 1                                # ITEM
                state["next"] = "move"
                return 0                                    # FIGHT
            state["next"] = "cmd"
            if kind == "tonic":
                return 0                                    # ITEM > TONIC
            if kind == "tier":
                return 1                                    # ITEM > SHARD
            lead = h("act")                                 # the member out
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

    def matchup(self, el, foe_el):
        """Our element against the foe's: + when ours doubles, - when theirs does."""
        return self.eltab[el * 8 + foe_el] - self.eltab[foe_el * 8 + el]

    def best_member(self, h, foe_el, exclude_act=True):
        sel = self.col(self.species, "el")
        best, key = None, None
        for k in range(h("party_n")):
            if (exclude_act and k == h("act")) or h("p_hp+%d" % k) <= 0:
                continue
            el = self.species["rows"][h("p_sp+%d" % k)][sel]
            kk = (self.matchup(el, foe_el) * 4 + h("p_lv+%d" % k), -k)
            if key is None or kk > key:
                best, key = k, kk
        return best

    def switch_to(self, h, foe_el):
        """A member to switch to: only away from a bad match-up, to a better one."""
        sel = self.col(self.species, "el")
        mine = self.matchup(self.species["rows"][h("m_sp")][sel], foe_el)
        if mine >= 0:
            return None
        k = self.best_member(h, foe_el)
        if k is None or h("p_lv+%d" % k) < h("m_lv") - 3:
            return None
        el = self.species["rows"][h("p_sp+%d" % k)][sel]
        return k if self.matchup(el, foe_el) > mine else None

    def wants(self, h, foe_el):
        """Is this wild foe one to catch?"""
        if h("trainer") != 0 or not self.catch_want:
            return False
        if self.catch_want == "leaf":
            return foe_el == LEAF
        sel = self.col(self.species, "el")
        have = {self.species["rows"][h("p_sp+%d" % k)][sel] for k in range(h("party_n"))}
        # a new element first; after 15 looks any Fjaum will do (Chapter 1's
        # grass has no FLAME kind and few TIDE ones)
        return h("party_n") < TEAM and (foe_el not in have or self.team_looks > 15)

    def battle(self):
        """The battle room's On Init until it ends; True when it was won
        (it returned to the room it came from, not home)."""
        ret = self.c("ret_room")
        vm = self.play("battle", BATTLE, pick=self.battle_picker(), frames=120000)
        # the battle room entered again (a trainer's next member, G2's
        # send-out after a faint, a SWITCH): its On Init runs once more, on
        # the carried heap, as the room load does in the game
        while (self.ended and vm.change_log and vm.change_log[-1][0] == BATTLE
               and "battle_hurry_home" not in [self.inv.get(s) for s in vm.text_log]):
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
        if self.catch_want == "leaf":
            zone, room = ZONES[0]          # Mosagata: Lyngi and Borri are leaf kinds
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
        """Buy shards with what was won, then catch a leaf kind in Mosagata."""
        self.catch_want = "leaf"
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

    def buy_shard(self):
        if self.c("it_shard") == 0 and self.c("gold") >= SHARD_PRICE:
            self.play("shop_talk", SHOP, pick=lambda vm: SHARD_WARE
                      if bt.s16(vm.heap[self.g.at("gold")]) >= SHARD_PRICE else 4)
        return self.c("it_shard") > 0

    def build_team(self):
        """G2: catch members of elements the party lacks, up to TEAM."""
        self.catch_want = "team"
        for _ in range(60):
            if self.c("party_n") >= TEAM or not self.buy_shard():
                break
            self.team_looks += 1
            self.wild_battle()
        self.catch_want = False
        return self.c("party_n") >= TEAM

    def trainer_top(self, row):
        """The level of a trainer's strongest member (`tparty`)."""
        tr, tp = self.g.tab["trainers"], self.g.tab["tparty"]
        first = tr["rows"][row][tr["columns"].index("tp")]
        return max(r[1] for r in tp["rows"][first:first + 3] if r[0] != 255)

    def drill(self, row):
        """Before a trainer: raise the weakest member towards the trainer's
        strongest level, DRILL wild battles at most."""
        cap = self.g.tab["chapter"]["rows"][0][0]
        want = min(cap, self.trainer_top(row))
        for _ in range(DRILL):
            n = self.c("party_n")
            if min(self.c("p_lv+%d" % k) for k in range(n)) >= want and n >= TEAM:
                break
            # the team is still short: catch on the way, shards first
            self.catch_want = "team" if n < TEAM and self.buy_shard() else False
            self.team_looks += bool(self.catch_want)
            self.set_lead(True)
            self.wild_battle()
        self.catch_want = False
        self.set_lead(False)

    def set_lead(self, weakest):
        """The pause menu's LEAD: the strongest member for a trainer, the
        weakest one (the XP goes to the member out) for training."""
        n = self.c("party_n")
        lv = [self.c("p_lv+%d" % k) for k in range(n)]
        self.put("lead", lv.index(min(lv) if weakest else max(lv)))

    def stock_tonics(self):
        """Up to TONIC_STOCK tonics from the shop, as far as the gold goes."""
        if self.c("it_tonic") >= TONIC_STOCK or self.c("gold") < TONIC_PRICE:
            return
        self.play("shop_talk", SHOP, pick=lambda vm: TONIC_WARE
                  if bt.s16(vm.heap[self.g.at("gold")]) >= TONIC_PRICE
                  and bt.s16(vm.heap[self.g.at("it_tonic")]) < TONIC_STOCK else 4)

    def trainer(self, talk, row, room):
        bit = 1 << row
        for _ in range(TRIES):
            if self.c("flags") & bit:
                return True
            self.drill(row)
            self.heal()
            self.stock_tonics()
            self.set_lead(False)
            vm = self.play(talk, room)
            if not (vm.change_log and vm.change_log[-1][0] == BATTLE):
                return False
            self.attempts[talk] = self.attempts.get(talk, 0) + 1
            self.levels_at[talk] = self.lead_lv()
            if not self.battle():
                self.losses += 1
                self.heal()
                for _ in range(5):          # train the team's weakest, then try again
                    if self.wilds >= 4 * WILD_MEDIAN:   # hopeless: stop the run
                        return False
                    self.set_lead(True)
                    self.wild_battle()
                self.set_lead(False)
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
            if row == 2:                    # after Rindil: the shop is open, shards first
                if not self.has_leaf():     # HEW's LEAF member before the team fills
                    steps["a leaf fjaum caught"] = self.get_leaf()
                self.build_team()
            if row == 1:
                steps["a team of %d before the Keeper" % TEAM] = self.c("party_n") >= TEAM
            steps[talk] = self.trainer(talk, row, room)
            if not steps[talk]:
                break
        steps["the MOSS badge"] = bool(self.c("badges") & 1)
        if not self.has_leaf():
            steps["a leaf fjaum caught"] = self.get_leaf()
        steps["HEW: the bush is cut (the way to the Utsyn)"] = self.hew()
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
                  "each trainer %s; the party at the end %s; gold %d; %d shards thrown; "
                  "%d tonics drunk"
                  % (seed, r.battles, r.wilds, r.losses, r.attempts, r.levels_at, party,
                     r.c("gold"), r.throws, r.tonics))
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
