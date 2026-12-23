"""vm-fjaum G2, trainers and the party (2026-12-15), on the reference VM.

- the whole party fights: a fainted member is replaced from a menu, SWITCH
  (the command menu's row 2) swaps the member out, the battle room is
  entered again with `bcont` (1 = after a faint, our turn; 2 = after a
  switch, the foe moves first) and the foe kept; `pick_act` opens a battle
  with the lead, else the first member that can fight; no XP for a fainted
  member; every member down = lost;
- trainer classes (`tclass`: pay, ai, ton): the prize is pay x the last
  member's level, ai 1 takes `foe_pick`'s best move 3 times in 4 (the
  element chart, a status move only while it still changes a stage), the
  tonic under 1/4 HP;
- blackout: half the gold, back to the LAST healer (`set_home`);
- the Elder's ledger: 4 places of 3 cells (`bx_a` species x 100 + level,
  `bx_b` facet x 16 + gem, `bx_x` the XP), KEEP / TAKE / LEAVE, a catch with a
  full party goes into it; `learn_moves` keeps the LATEST four;
- ITEM replaces CATCH: FIGHT / ITEM / SWITCH / RUN, ITEM = TONIC + the three
  shards.

    python tests/fjaum_g2_test.py [--project DIR]
"""
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fjaum_battle_test as bt  # noqa: E402
from fjaum_battle_test import Game, check, FAILS  # noqa: E402

PROJECT = bt.project_arg()
LYNGI, ELDI, BOLI, GRJOTI, BORRI = 0, 3, 6, 9, 16


def cont(g, vm, script="battle", heap=None, **kw):
    """Run `script` again from vm's whole heap (the battle room entered again)."""
    old = list(vm.heap)

    def setup(v):
        v.heap[:] = old
        for name, val in (heap or {}).items():
            v.heap[g.at(name)] = val & 0xFFFF
    return g.run(script, {}, setup=setup, **kw)


def party(members, **extra):
    """members: (species, level, hp); each knows RAM (0) in its first slot."""
    h = {"party_n": len(members), "lead": 0, "act": 0}
    for i, (sp, lv, hp) in enumerate(members):
        h.update({"p_sp+%d" % i: sp, "p_lv+%d" % i: lv, "p_hp+%d" % i: hp,
                  "p_mv+%d" % (i * 4): 0})
        for j in range(1, 4):
            h["p_mv+%d" % (i * 4 + j)] = 255
    for i in range(len(members), 3):
        h["p_sp+%d" % i] = 255
    h.update(extra)
    return h


def lcg(seed):
    st = [seed]

    def rnd():
        st[0] = (st[0] * 1103515245 + 12345) & 0x7FFFFFFF
        return st[0] >> 8
    return rnd


def whole_party(g):
    """The whole party fights."""


    print("\n[a fainted member, another stands: pick one, the foe is kept]")
    heap = party([(ELDI, 2, 1), (LYNGI, 20, 200)], f_sp=GRJOTI, f_lv=10)
    vm = g.run("battle", heap, picks=[0, 0, 1], rnd=lambda: 1, frames=3000)
    check("down: '<NAME> FAINTED!', the send-out menu, act 1, bcont 1, the battle room again",
          g.said(vm, "battle_fjaum_fainted") and g.said(vm, "battle_send_which")
          and g.h(vm, "act") == 1 and g.h(vm, "bcont") == 1 and g.h(vm, "m_sp") == LYNGI
          and vm.change_log and vm.change_log[-1][0] == 3,
          (g.h(vm, "act"), g.h(vm, "bcont"), vm.change_log[-1:]))
    check("...the fainted member is stored at 0 HP", g.h(vm, "p_hp+0") == 0)
    check("...not lost: no 'hurry home'", not g.said(vm, "battle_hurry_home"))
    fhp, ffac = g.h(vm, "f_hp"), g.h(vm, "f_fac")
    vm2 = cont(g, vm, heap={"m_sa": 2, "m_sd": -1, "f_sd": 1}, picks=[], rnd=lambda: 1, frames=400, stop=True)
    check("re-entry (bcont 1): 'GO, <NAME>!', no 'appeared', the foe's HP / facet / stages kept",
          g.said(vm2, "battle_go") and not g.said(vm2, "battle_wild_appeared")
          and g.h(vm2, "f_hp") == fhp and g.h(vm2, "f_fac") == ffac and g.h(vm2, "f_sd") == 1,
          (g.h(vm2, "f_hp"), fhp, g.h(vm2, "f_sd")))
    check("...our stages reset, bcont back to 0, the new member loaded (m_lv 20)",
          g.h(vm2, "m_sa") == 0 and g.h(vm2, "m_sd") == 0 and g.h(vm2, "bcont") == 0
          and g.h(vm2, "m_lv") == 20 and g.h(vm2, "m_sp") == LYNGI)
    check("...then the command menu (our turn, the foe has not moved)",
          g.menus == [None] and not g.said(vm2, "battle_foe_used_move"), g.menus)

    print("\n[every member down: lost]")
    heap = party([(ELDI, 2, 1)], f_sp=GRJOTI, f_lv=10, home_room=4, home_x=112, home_y=96)
    vm = g.run("battle", heap, picks=[0, 0], rnd=lambda: 1, frames=3000)
    check("one member, down: 'NO FJAUM LEFT', hurry home, healed, the home room",
          g.said(vm, "battle_none_left") and g.said(vm, "battle_hurry_home")
          and not g.said(vm, "battle_send_which") and g.h(vm, "p_hp+0") > 1
          and vm.change_log and vm.change_log[-1][0] == 4, vm.change_log[-1:])
    heap = party([(ELDI, 2, 1), (LYNGI, 20, 0)], f_sp=GRJOTI, f_lv=10, home_room=4)
    vm = g.run("battle", heap, picks=[0, 0], rnd=lambda: 1, frames=3000)
    check("two members, the other already down: lost, no menu",
          g.said(vm, "battle_none_left") and not g.said(vm, "battle_send_which"))

    print("\n[SWITCH]")
    heap = party([(ELDI, 8, 200), (LYNGI, 8, 200)], f_sp=GRJOTI, f_lv=2)
    vm = g.run("battle", heap, picks=[2, 1], rnd=lambda: 1, frames=2000)
    check("SWITCH (pick 2), member 1: 'COME BACK', act 1, bcont 2, the battle room",
          g.said(vm, "battle_come_back") and g.h(vm, "act") == 1 and g.h(vm, "bcont") == 2
          and vm.change_log and vm.change_log[-1][0] == 3)
    vm2 = cont(g, vm, picks=[0], rnd=lambda: 1, frames=800, stop=True)
    check("re-entry (bcont 2): 'GO', then the FOE moves before our menu",
          g.said(vm2, "battle_go") and g.said(vm2, "battle_foe_used_move") and g.menus[0] == 0
          and g.h(vm2, "bcont") == 0)
    vm = g.run("battle", party([(ELDI, 8, 200)], f_sp=GRJOTI, f_lv=2), picks=[2], rnd=lambda: 1, frames=600, stop=True)
    check("one member: 'NO OTHER FJAUM', back to the command menu",
          g.said(vm, "battle_no_switch") and len(g.menus) == 2 and not vm.change_log)
    vm = g.run("battle", party([(ELDI, 8, 200), (LYNGI, 8, 0), (BOLI, 8, 0)], f_sp=GRJOTI, f_lv=2),
               picks=[2], rnd=lambda: 1, frames=600, stop=True)
    check("the others down: 'NO OTHER FJAUM'", g.said(vm, "battle_no_switch"))
    heap = party([(ELDI, 8, 200), (LYNGI, 8, 0), (BOLI, 8, 200)], f_sp=GRJOTI, f_lv=2)
    vm = g.run("battle", heap, picks=[2, 0, 1, 2], rnd=lambda: 1, frames=2000)
    check("three: the one out says ALREADY OUT, a fainted one CAN'T FIGHT, then member 2",
          g.said(vm, "battle_already_out") and g.said(vm, "battle_cant_fight")
          and g.h(vm, "act") == 2 and g.menus[:4] == [2, 0, 1, 2], (g.menus, g.h(vm, "act")))
    vm = g.run("battle", party([(ELDI, 8, 200), (LYNGI, 8, 200)], f_sp=GRJOTI, f_lv=2),
               picks=[2, -1], rnd=lambda: 1, frames=600, stop=True)
    check("B in the switch menu: back to the command menu, nothing moved",
          len(g.menus) == 3 and g.h(vm, "act") == 0 and not vm.change_log
          and not g.said(vm, "battle_foe_used_move"), g.menus)
    heap = party([(ELDI, 2, 1), (LYNGI, 20, 200)], f_sp=GRJOTI, f_lv=10)
    vm = g.run("battle", heap, picks=[0, 0, -1, 1], rnd=lambda: 1, frames=3000)
    check("after a faint, B asks again (no way out), then member 1",
          g.said(vm, "battle_send_which") and len(g.said(vm, "battle_send_which")) == 2
          and g.h(vm, "act") == 1, g.menus)

    print("\n[pick_act: the field's lead, else the first that can fight]")
    vm = g.run("pick_act", party([(ELDI, 8, 200), (LYNGI, 8, 200)], lead=1, bcont=2), frames=50)
    check("lead 1 standing: act 1, bcont cleared", g.h(vm, "act") == 1 and g.h(vm, "bcont") == 0)
    vm = g.run("pick_act", party([(ELDI, 8, 0), (LYNGI, 8, 0), (BOLI, 8, 9)], lead=0), frames=50)
    check("lead 0 and 1 down: act 2", g.h(vm, "act") == 2)
    vm = g.run("pick_act", party([(ELDI, 8, 5), (LYNGI, 8, 0)], lead=1), frames=50)
    check("lead 1 down, 0 standing: act 0", g.h(vm, "act") == 0)
    vm = g.run("encounter_tick", party([(ELDI, 8, 0), (LYNGI, 8, 9)], lead=0, in_grass=1, zone=1, grace=0, lx=5),
               rnd=lambda: 0, frames=60)
    check("encounter_tick: the battle opens with the standing member (m_sp, act 1)",
          vm.change_log and g.h(vm, "act") == 1 and g.h(vm, "m_sp") == LYNGI, (vm.change_log, g.h(vm, "act")))
    vm = g.run("trainer_start", party([(ELDI, 8, 0), (LYNGI, 8, 9)], lead=0, trn=2), frames=200)
    check("trainer_start: likewise", g.h(vm, "act") == 1 and g.h(vm, "m_sp") == LYNGI)

    print("\n[both down in one turn]")
    base = party([(ELDI, 8, 1), (LYNGI, 20, 200)], f_sp=GRJOTI, f_lv=4, bcont=1,
                 f_hp=1, f_mhp=40, f_st=2, f_slp=3, f_atk=5, f_def=5, f_spd=1, f_foc=5, f_el=2, f_mn=1)
    base["p_st+0"] = 2
    base["p_mv+0"] = 7
    vm = g.run("battle", base, picks=[0, 0], rnd=lambda: 0, frames=3000)
    check("a wild foe and ours both fall to poison: won, NO XP for the fainted member",
          g.said(vm, "battle_foe_fainted") and not g.said(vm, "battle_gained_xp")
          and g.h(vm, "p_hp+0") == 0 and g.h(vm, "p_xp+0") == 0,
          (g.said(vm, "battle_gained_xp"), g.h(vm, "p_hp+0")))
    t = dict(base, trainer=2, trn=1, tslot=0)
    vm = g.run("battle", t, picks=[0, 0, 1], rnd=lambda: 0, frames=3000)
    check("...a trainer with a next member: ours picked first (act 1), then the room",
          g.said(vm, "battle_trainer_next") and g.said(vm, "battle_send_which")
          and g.h(vm, "act") == 1 and g.h(vm, "m_sp") == LYNGI and vm.change_log[-1][0] == 3,
          (g.h(vm, "act"), vm.change_log[-1:]))
    t1 = dict(t); t1["p_hp+1"] = 0
    vm = g.run("battle", t1, picks=[0, 0], rnd=lambda: 0, frames=3000)
    check("...and with nobody left: lost", g.said(vm, "battle_none_left") and vm.change_log[-1][0] != 3)


def classes(g):
    """Trainer classes, the AI, the tonic."""
    tab = g.tab
    cls = tab["trainers"]["columns"].index("cls")
    tc = tab["tclass"]
    print("\n[the prize: the class's pay x the last member's level]")
    for trn, want in ((0, 50), (1, 300), (2, 60), (3, 77), (4, 104), (5, 156)):
        tp = tab["trainers"]["rows"][trn][tab["trainers"]["columns"].index("tp")]
        rows = tab["tparty"]["rows"][tp:tp + 3]
        last = max(i for i, r in enumerate(rows) if r[0] != 255)
        heap = party([(0, 40, 300)], **{"p_mv+0": 10})
        heap.update(f_sp=rows[last][0] if rows[last][0] != 254 else 3, f_lv=rows[last][1],
                    trainer=trn + 1, trn=trn, tslot=last, gold=0, flags=0, rv_sp=3)
        vm = g.run("battle", heap, picks=[0, 0] * 40, rnd=lcg(7), frames=30000)
        pay = tc["rows"][tab["trainers"]["rows"][trn][cls]][0]
        check("trainer %d: %d gold (pay %d x L%d)" % (trn, want, pay, rows[last][1]),
              g.h(vm, "gold") == want == pay * rows[last][1], g.h(vm, "gold"))

    print("\n[trainer_start: the class's tonics]")
    for trn in range(6):
        vm = g.run("trainer_start", party([(0, 9, 30)], trn=trn, f_ton=9), frames=300)
        want = tc["rows"][tab["trainers"]["rows"][trn][cls]][2]
        check("trn %d: f_ton %d" % (trn, want), g.h(vm, "f_ton") == want)

    print("\n[the foe's pick]")
    # foe BOLKRANS? use a foe with a strong-vs-us move: GRJOTI (crag) knows RAM, GRJOTKAST(3), HERDA(7)...
    def pick_of(fmv, m_el, ai_trn, seed=3, **extra):
        heap = {"f_mv+%d" % i: v for i, v in enumerate(fmv)}
        heap.update(f_mn=len(fmv), m_el=m_el, trainer=ai_trn + 1 if ai_trn is not None else 0,
                    trn=ai_trn or 0, f_slp=0, f_ton=0, f_hp=50, f_mhp=50, m_hp=200, m_mhp=200,
                    f_atk=10, f_foc=10, m_def=10, m_foc=10, side=1)
        heap.update(extra)
        vm = g.run("foe_act", heap, rnd=lcg(seed), frames=1500)
        return g.h(vm, "mv")
    # moves: 0 RAM (4,12), 1 TEINSLAG (leaf 16), 2 SKVETTA (tide 16), 3 GRJOTKAST (crag 16), 4 NEISTI (flame 16)
    # eltab: LEAF > TIDE > CRAG > FLAME > LEAF.  Ours is FLAME (3): TIDE? no: CRAG > FLAME doubles.
    picks = [pick_of([0, 3, 2], 3, 1, seed=s) for s in range(40)]
    check("ai 1 (the Keeper) vs a FLAME member: GRJOTKAST (crag, double) at least 3 in 4 (%d / 40)" % picks.count(3),
          picks.count(3) >= 28, picks)
    picks = [pick_of([0, 3, 2], 3, 2, seed=s) for s in range(40)]
    check("ai 0 (farmhand): random, GRJOTKAST about 1 in 3 (%d / 40)" % picks.count(3), 6 <= picks.count(3) <= 22, picks)
    picks = [pick_of([0, 3, 2], 3, None, seed=s) for s in range(40)]
    check("a wild foe: random (%d / 40)" % picks.count(3), 6 <= picks.count(3) <= 22)
    vm = g.run("foe_pick", {"f_mv+0": 3, "f_mv+1": 0, "f_mn": 2, "m_el": 1}, frames=200)
    check("foe_pick vs TIDE: RAM 12x2=24 beats GRJOTKAST halved 16x1=16", g.h(vm, "mv") == 0, g.h(vm, "mv"))
    vm = g.run("foe_pick", {"f_mv+0": 0, "f_mv+1": 2, "f_mn": 2, "m_el": 1}, frames=200)
    check("foe_pick vs TIDE: SKVETTA neutral 32 beats RAM 24", g.h(vm, "mv") == 2, g.h(vm, "mv"))
    vm = g.run("foe_pick", {"f_mv+0": 0, "f_mv+1": 7, "f_mn": 2, "m_el": 2, "f_sd": 0}, frames=200)
    check("foe_pick: a neutral RAM (24) beats HERDA (20)", g.h(vm, "mv") == 0)
    vm = g.run("foe_pick", {"f_mv+0": 3, "f_mv+1": 7, "f_mn": 2, "m_el": 1, "f_sd": 0}, frames=200)
    check("foe_pick vs TIDE: GRJOTKAST halved (16) loses to HERDA (20)", g.h(vm, "mv") == 7, g.h(vm, "mv"))
    vm = g.run("foe_pick", {"f_mv+0": 3, "f_mv+1": 7, "f_mn": 2, "m_el": 1, "f_sd": 2}, frames=200)
    check("...HERDA at +2 scores 0: GRJOTKAST", g.h(vm, "mv") == 3, g.h(vm, "mv"))
    vm = g.run("foe_pick", {"f_mv+0": 3, "f_mv+1": 6, "f_mn": 2, "m_el": 1, "m_sa": 65534}, frames=200)
    check("...GLAPA with our power at -2 scores 0: GRJOTKAST", g.h(vm, "mv") == 3, g.h(vm, "mv"))
    vm = g.run("foe_pick", {"f_mv+0": 3, "f_mv+1": 6, "f_mn": 2, "m_el": 1, "m_sa": 65535}, frames=200)
    check("...at -1 GLAPA still pays: GLAPA", g.h(vm, "mv") == 6, g.h(vm, "mv"))

    print("\n[the tonic]")
    base = dict(f_mv=0, f_mn=1, f_hp=10, f_mhp=50, f_ton=2, trainer=2, trn=1, f_slp=0, m_hp=200, m_mhp=200,
                f_atk=5, f_foc=5, m_def=5, m_foc=5)
    base["f_mv+0"] = 0
    vm = g.run("foe_act", base, rnd=lcg(1), frames=900)
    check("under 1/4: a tonic (+20), one less, no move", g.h(vm, "f_hp") == 30 and g.h(vm, "f_ton") == 1
          and g.said(vm, "battle_foe_tonic") and not g.said(vm, "battle_foe_used_move"))
    vm = g.run("foe_act", dict(base, f_hp=13), rnd=lcg(1), frames=900)
    check("at 13 / 50 (over 1/4): no tonic", not g.said(vm, "battle_foe_tonic") and g.said(vm, "battle_foe_used_move"))
    vm = g.run("foe_act", dict(base, f_ton=0), rnd=lcg(1), frames=900)
    check("none left: no tonic", not g.said(vm, "battle_foe_tonic"))
    vm = g.run("foe_act", dict(base, trainer=0), rnd=lcg(1), frames=900)
    check("a wild foe: never", not g.said(vm, "battle_foe_tonic"))
    vm = g.run("foe_act", dict(base, f_slp=2), rnd=lcg(1), frames=900)
    check("asleep: no tonic", not g.said(vm, "battle_foe_tonic") and g.h(vm, "f_ton") == 2)
    vm = g.run("foe_act", dict(base, f_hp=45, f_mhp=200), rnd=lcg(1), frames=900)
    check("capped at max HP? (45 + 20 = 65 under 200)", g.h(vm, "f_hp") == 65)
    vm = g.run("foe_act", dict(base, f_hp=1, f_mhp=10), rnd=lcg(1), frames=900)
    check("...and at max (1 + 20 -> 10)", g.h(vm, "f_hp") == 10)


def blackout_and_ledger(g):
    """Blackout and the ledger."""

    print("\n[blackout]")
    heap = party([(ELDI, 2, 1)], f_sp=GRJOTI, f_lv=10, gold=301, home_room=5, home_x=80, home_y=80)
    vm = g.run("battle", heap, picks=[0, 0], rnd=lambda: 1, frames=3000)
    check("lost: half the gold (301 -> 151), 'DROPPED 150', back to the last healer's room and spot",
          g.h(vm, "gold") == 151 and g.said(vm, "battle_lost_gold") and vm.change_log[-1] == (5, 80, 80),
          (g.h(vm, "gold"), vm.change_log[-1:]))
    vm = g.run("battle", dict(heap, gold=1), picks=[0, 0], rnd=lambda: 1, frames=3000)
    check("1 gold: nothing to drop, no line", g.h(vm, "gold") == 1 and not g.said(vm, "battle_lost_gold"))
    for who, room, x, y in (("mom_talk", 4, 88, 80), ("elder_talk", 5, 80, 72)):
        def setup(v, room=room, x=x, y=y):
            v.cur_scene, v.player_x, v.player_y = room, x, y
        vm = g.run(who, party([(ELDI, 5, 3)], home_room=0, home_x=0, home_y=0), frames=3000, setup=setup)
        check("%s heals and makes this the place a loss returns to (%d, %d, %d)" % (who, room, x, y),
              g.h(vm, "p_hp+0") > 3 and (g.h(vm, "home_room"), g.h(vm, "home_x"), g.h(vm, "home_y")) == (room, x, y),
              (g.h(vm, "home_room"), g.h(vm, "home_x"), g.h(vm, "home_y")))
    vm = g.run("elder_talk", {"party_n": 0, "home_room": 4, "home_x": 112, "home_y": 96}, picks=[0], frames=3000,
               setup=lambda v: setattr(v, "cur_scene", 5))
    check("...the starter (no party) does not move it", g.h(vm, "home_room") == 4 and g.h(vm, "party_n") == 1)

    print("\n[the ledger]")
    def bx(vm):
        return [g.h(vm, "bx_a+%d" % i) for i in range(4)], [g.h(vm, "bx_b+%d" % i) for i in range(4)]
    three = party([(ELDI, 7, 5), (LYNGI, 9, 30), (BOLI, 11, 40)], lead=2)
    three.update({"p_fac+1": 3, "p_gem+1": 5, "p_xp+1": 20, "p_mv+4": 1, "p_mv+5": 7, "p_mv+8": 2})
    vm = g.run("ledger", dict(three), picks=[0, 1, 2], frames=3000)
    a, bb = bx(vm)
    check("KEEP member 1 (LYNGI L9, facet 3, gem 5): place 0 = 0 * 100 + 9, 3 * 16 + 5",
          a[0] == 9 and bb[0] == 53 and a[1:] == [0] * 3, (a, bb))
    check("...its XP is kept (bx_x 20)", g.h(vm, "bx_x+0") == 20, g.h(vm, "bx_x+0"))
    check("...the party closed up: [ELDI, BOLI], 2 members, slot 2 empty (255)",
          [g.h(vm, "p_sp+%d" % i) for i in range(3)] == [ELDI, BOLI, 255] and g.h(vm, "party_n") == 2)
    check("...BOLI's level, HP, moves moved with it (lv 11, hp 40, mv 2 at slot 4)",
          g.h(vm, "p_lv+1") == 11 and g.h(vm, "p_hp+1") == 40 and g.h(vm, "p_mv+4") == 2)
    check("...the lead (was 2, BOLI) follows it to 1", g.h(vm, "lead") == 1)
    check("...'RESTS IN THE KEYSTONE', then LEAVE", g.said(vm, "ledger_kept") and g.done)
    heap = dict(three); heap["bx_a+0"] = 9; heap["bx_a+3"] = 1612; heap["bx_b+3"] = 2 * 16 + 1
    heap = party([(ELDI, 7, 5)], **{"bx_a+0": 9, "bx_a+3": 1612, "bx_b+3": 33, "bx_x+3": 77})
    heap.update({"p_mv+%d" % i: 255 for i in range(4, 8)})
    vm = g.run("ledger", heap, picks=[1, 3, 2], frames=3000)
    check("TAKE: the menu shows the places (d0 = LYNGI, d3 = BORRI 16, the empty ones '-' = 23)",
          [g.h(vm, v) for v in ("d0", "d1", "d2", "d3")] == [0, 23, 23, 16],
          [g.h(vm, v) for v in ("d0", "d1", "d2", "d3")])
    check("...place 3 joins as slot 1: BORRI L12, facet 2, gem 1, full HP, its XP (77) back",
          g.h(vm, "p_sp+1") == 16 and g.h(vm, "p_lv+1") == 12 and g.h(vm, "p_fac+1") == 2
          and g.h(vm, "p_gem+1") == 1 and g.h(vm, "p_xp+1") == 77 and g.h(vm, "bx_x+3") == 0 and g.h(vm, "p_hp+1") > 30
          and g.h(vm, "party_n") == 2, [g.h(vm, x) for x in ("p_sp+1", "p_lv+1", "p_fac+1", "p_gem+1", "p_hp+1")])
    want = [r[2] for r in g.tab["learnset"]["rows"] if r[0] == 16 and r[1] <= 12][-4:]
    check("...it re-learned its moves (BORRI's rows under L12: %s) and the place is empty" % want,
          sorted(g.h(vm, "p_mv+%d" % i) for i in range(4, 8)) == sorted(want + [255] * (4 - len(want))) and g.h(vm, "bx_a+3") == 0 and g.h(vm, "bx_b+3") == 0 and g.h(vm, "bx_a+0") == 9)
    vm = g.run("ledger", party([(ELDI, 7, 5)], **{"bx_a+0": 9}), picks=[1, 1, 2], frames=3000)
    check("TAKE an empty place: nothing moves, the menu again", g.h(vm, "party_n") == 1 and g.h(vm, "bx_a+0") == 9)
    vm = g.run("ledger", party([(ELDI, 7, 5)]), picks=[0, 2], frames=3000)
    check("KEEP the last member: refused", g.said(vm, "ledger_last") and g.h(vm, "party_n") == 1)
    vm = g.run("ledger", party([(ELDI, 7, 5)]), picks=[1, 2], frames=3000)
    check("TAKE from an empty ledger: 'NO FJAUM REST'", g.said(vm, "ledger_empty"))
    full = {"bx_a+%d" % i: 105 for i in range(4)}
    vm = g.run("ledger", dict(three, **full), picks=[0, 2], frames=3000)
    check("KEEP with every place used: 'FULL'", g.said(vm, "ledger_full") and g.h(vm, "party_n") == 3)
    vm = g.run("ledger", dict(three, **{"bx_a+2": 105}), picks=[1, 2], frames=3000)
    check("TAKE with a full party: 'YOUR PARTY IS FULL'", g.said(vm, "ledger_party_full"))
    vm = g.run("ledger", dict(three, **{"bx_a+2": 105}), picks=[], frames=3000, stop=True)
    check("the intro counts the places used ($i$ = 1)", g.h(vm, "i") == 1 and g.said(vm, "ledger_intro"))
    vm = g.run("ledger", {"party_n": 0}, frames=300)
    check("no party: the desk says nothing", not g.said(vm, "ledger_intro"))
    vm = g.run("ledger", dict(three), picks=[0, -1, -1], frames=3000)
    check("B backs out of the member menu, then out of the ledger, nothing moved",
          g.h(vm, "party_n") == 3 and bx(vm)[0] == [0] * 4 and g.done)

    print("\n[a catch with a full party]")
    heap = dict(three, f_sp=GRJOTI, f_lv=4, f_fac=6)
    heap["bx_a+0"] = 105
    vm = g.run("add_caught", heap, frames=600)
    check("goes to the first free place (1): 9 * 100 + 4, facet 6 * 16",
          g.h(vm, "bx_a+1") == 904 and g.h(vm, "bx_b+1") == 96 and g.said(vm, "battle_caught_box"))
    vm = g.run("add_caught", dict(heap, **full), frames=600)
    check("...every place used: let go (the old line)", g.said(vm, "battle_party_full") and bx(vm)[0] == [105] * 4)
    vm = g.run("add_caught", party([(ELDI, 7, 5)], f_sp=GRJOTI, f_lv=4), frames=600)
    check("...a party with room: the party, as before", g.h(vm, "party_n") == 2 and bx(vm)[0] == [0] * 4)

    print("\n[learn_moves keeps the LATEST four]")
    vm = g.run("learn_moves", {"k": 0, "q_sp": 0, "q_lv": 15}, frames=600)
    check("Chapter 1 (four rows, 1/1/4/10): unchanged order", [g.h(vm, "p_mv+%d" % i) for i in range(4)]
          == [r[2] for r in g.tab["learnset"]["rows"] if r[0] == 0], [g.h(vm, "p_mv+%d" % i) for i in range(4)])
    tmp = tempfile.mkdtemp()
    shutil.copytree(os.path.join(PROJECT, "scripts"), os.path.join(tmp, "scripts"))
    for fn in ("mosaik.toml", "studio.toml", "world.toml"):
        shutil.copy(os.path.join(PROJECT, fn), tmp)
    tp = os.path.join(tmp, "scripts", "tables.toml")
    t = open(tp, encoding="utf-8").read()
    # LYNGBAK's first learnset row (index 4) becomes LYNGI's fifth: L12, THYRNIR (8)
    rows = g.tab["learnset"]["rows"]
    assert rows[4][0] == 1 and rows[3][0] == 0
    t = t.replace("[ %d, %d, %d,], [ %d, %d, %d,]" % (tuple(rows[3]) + tuple(rows[4])),
                  "[ %d, %d, %d,], [ 0, 12, 9,]" % tuple(rows[3]), 1)
    open(tp, "w", encoding="utf-8").write(t)
    g5 = Game(tmp)
    vm = g5.run("learn_moves", {"k": 0, "q_sp": 0, "q_lv": 15}, frames=600)
    got = [g5.h(vm, "p_mv+%d" % i) for i in range(4)]
    want = [r[2] for r in rows[:4]]
    check("five rows under the level: the LATEST four (the oldest row's slot takes SOGALDA)",
          sorted(got) == sorted(want[1:] + [9]) and got[0] == 9, (got, want))
    vm = g5.run("learn_moves", {"k": 3, "q_sp": 0, "q_lv": 15}, frames=600)
    check("...the foe's too (f_mv), and f_mn sees at most 4 (mv %d)" % g5.h(vm, "mv"),
          sorted(g5.h(vm, "f_mv+%d" % i) for i in range(4)) == sorted(want[1:] + [9]) and g5.h(vm, "mv") == 4)
    vm = g5.run("learn_moves", {"k": 0, "q_sp": 0, "q_lv": 11}, frames=600)
    check("...under L12 the four old ones", [g5.h(vm, "p_mv+%d" % i) for i in range(4)] == want)
    shutil.rmtree(tmp, ignore_errors=True)


def item_menu(g):
    """ITEM replaces CATCH."""
    base = party([(ELDI, 8, 10)], f_sp=GRJOTI, f_lv=2, it_tonic=2, it_shard=3, it_shard2=1, it_shard3=1)
    vm = g.run("battle", base, picks=[1, 0], rnd=lambda: 1, frames=1500, stop=False)
    check("ITEM > TONIC: one tonic used, +20 HP", g.h(vm, "it_tonic") == 1 and g.said(vm, "battle_healed_hp"))
    for row, cell in ((1, "it_shard"), (2, "it_shard2"), (3, "it_shard3")):
        vm = g.run("battle", base, picks=[1, row], rnd=lambda: 99, frames=1500)
        check("ITEM > row %d throws one %s (tier %d)" % (row, cell, row - 1),
              g.h(vm, cell) == base[cell] - 1 and g.said(vm, "battle_raise_keystone"), g.h(vm, cell))
    vm = g.run("battle", base, picks=[1, -1], rnd=lambda: 1, frames=600, stop=True)
    check("ITEM, B: back to the command menu, nothing used",
          len(g.menus) == 3 and g.h(vm, "it_tonic") == 2 and g.h(vm, "it_shard") == 3)
    vm = g.run("battle", dict(base, trainer=1, trn=0), picks=[1, 1], rnd=lambda: 1, frames=600, stop=True)
    check("a shard against a trainer: refused, nothing thrown", g.said(vm, "battle_cant_catch_rival") and g.h(vm, "it_shard") == 3)
    vm = g.run("battle", base, picks=[3], rnd=lambda: 0, frames=900)
    check("RUN is row 3", g.said(vm, "battle_got_away_safely") or g.said(vm, "battle_couldnt_escape"))


def main():
    g = Game(PROJECT)
    for part in (whole_party, classes, blackout_and_ledger, item_menu):
        part(g)
    print("\n%s" % ("ALL PASS" if not FAILS else "%d FAILED" % len(FAILS)))
    for f in FAILS:
        print("  - " + f)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
