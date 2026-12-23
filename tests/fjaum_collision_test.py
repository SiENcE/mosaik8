#!/usr/bin/env python3
"""vm-fjaum: every room's collision, checked on a Game Boy ROM (C1f).

Three pairs, measured on the ROM (a `--debug` build of a temp copy, driven by
PyBoy in a CHILD process with verify.py's own Machine / Game), never read
off the picture:

1. The player against the environment. In each top-down room the body
   walks a breadth-first search over 8-px box positions: from every
   position the ROM reached, it holds each direction until it moved 8 px or
   stopped. The search is predicted from the room's `collision` (the 16 x 16
   body is refused when a cell it overlaps is solid; out of bounds is
   solid) and the ROM must agree probe for probe: every open step arrives,
   every refused one does not move at all, the same positions are reached.
   Doors and every trigger but the grass fields are never stepped into
   (they change the room). Actors are pair 3, so the player's actor block
   is off for this walk (`vm.player`'s per-room `no_ablock`).
   The Hryggstig is the one SIDE-SCROLLING room: the body crosses it east and
   back, jumping in bursts, with the thorn bush already cut; it must reach
   both ends, never overlap a solid cell, and stand only on solid ground.
2. The NPCs against the environment: every live actor's box, read off the
   ROM after the room loads, lies on clear cells (the Hryggstig's figures
   stand on the cell row under their feet), and the kid's walk in Flisby,
   sampled every frame over two loops, never enters a solid cell.
3. The NPCs against the player (`[scenes] solid_actors`, and `collide_with`
   walls + actors on every NPC walk): in every top-down room the player
   starts 8 px from each NPC on each side it can stand on and holds towards
   it; the boxes never overlap and a standing NPC stops the body flush. The
   kid, walking into a player who stands on its path, never overlaps it.
   (On the Hryggstig a figure does not block: the engine's platform rule.)

Two checks keep the ROM's answer honest about the PICTURE, without reading
pixels: each room's collision rows are pinned by digest (an edit to the
collision is deliberate: re-run this, look at the room, re-pin), and no tile
the room draws under a solid cell is also under a cell the body can cover,
except each room's listed STAND-OFF tiles (plain ground left solid on
purpose). A tree, wall, roof or water cell cleared by mistake shows up as its
tile under the body.

    python tests/fjaum_collision_test.py [--project DIR]
"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import tomllib

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SAMPLE = os.path.join(ROOT, "projects", "vm-fjaum")
sys.path.insert(0, ROOT)
sys.path.insert(0, SAMPLE)          # verify.py: Machine, Game, symbols, debug_build
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

BOX = 16                            # the player's body (16 x 16, the sprite)
STEPS = {"left": (-8, 0), "right": (8, 0), "up": (0, -8), "down": (0, 8)}
STALL = 30                          # LCD frames without a pixel of movement = stopped
POOL = 8                            # vm.actor's slots in this game
RIDGE = "ridge"
RIDGE_START, RIDGE_EAST = (16, 104), 470   # its west entry; short of the east exit
HEW_CUT = 1 << 6                    # flag bit 6: the thorn bush is hewn
KID_ROOM, KID_STAND = "tessel", (176, 104)  # a spot on the kid's walk

#: Each room's collision rows (sha256 of their JSON, first 16 hex digits).
#: Re-pin only after looking at the room: a changed digest means the walls
#: moved.
COLLISION = {
    "tessel": "295787ac02339cbf", "mossway": "a09b013cf5eb1a57",
    "home": "6838d14a5bd6f25b", "elder_house": "73bca7f4c6dfe012",
    "shop": "d11b08a62eadb27f", "ridge": "ddff7a0a60ca6800",
    "mosswood": "ceab3cdfbec21606", "shrine_hall": "1cff2c130a8cc22c",
    "ridge_top": "b108f36b39a1265f",
}
#: Plain ground left solid on purpose, so its tile is both under a solid cell
#: and under the body: Mosagata's grass row in front of its two ledges (walls
#: until top-down ledges exist) and beside the lone tree's trunk; Mosaskog's
#: grass behind the shrine roof's corners (in the tree belt); the Hryggstig
#: top's grass under the mountain's edge and under the tree.
STANDOFF = {"mossway": {5}, "mosswood": {17}, "ridge_top": {25, 34}}

#: A kind whose drawing leaves empty rows under its feet stands that many
#: px lower, its box into the ground (Hew places the bush at y 82).
FEET_LIFT = {"thorns": 2}
#: The NPC that walks (pair 3 meets it on its path, never by a warp beside
#: its placed spot, which it has long left).
WALKER = ("tessel", "kid")

FAILS = []


def check(label, cond, detail=""):
    print("  [%s] %s" % ("PASS" if cond else "FAIL", label))
    if not cond:
        FAILS.append(label + ((" -- " + str(detail)) if detail else ""))


def project_arg():
    if "--project" in sys.argv:
        return os.path.abspath(sys.argv[sys.argv.index("--project") + 1])
    return SAMPLE


# ---------------------------------------------------------------------------
# The rooms, as world.toml has them.

class Room:
    def __init__(self, world, idx):
        sc = world["scene"][idx]
        self.idx, self.name, self.sc = idx, sc["name"], sc
        # the engine's default (Mosagata carries no scene_type: a filter on the
        # key alone skipped the whole room, found by a mutant)
        self.type = str(sc.get("scene_type", "topdown"))
        self.coll = sc.get("collision") or []
        self.h = len(self.coll)
        self.w = len(self.coll[0]) if self.h else 0
        self.avoid = []                    # cell rects the walk never enters
        for d in world.get("door", []):
            if d["from"] == self.name:     # vm.door: 8 x 16 px from the cell
                self.avoid.append((d["tx"], d["ty"], 1, 2))
        for t in world.get("trigger", []):
            if t["from"] == self.name and not t.get("on_enter", "").startswith("grass_in"):
                self.avoid.append((t["tx"], t["ty"], t.get("tw", 1), t.get("th", 1)))
        self.entries = sorted({(d["ex"], d["ey"]) for d in world.get("door", [])
                               if d["to"] == self.name})
        self.npcs = [o for o in sc.get("object", []) if o["kind"] != "player"]

    def solid_cell(self, cx, cy):
        return cx < 0 or cy < 0 or cx >= self.w or cy >= self.h or bool(self.coll[cy][cx])

    def solid(self, x, y, w=BOX, h=BOX):
        return any(self.solid_cell(cx, cy) for cx, cy in cells(x, y, w, h))

    def blocked_by_exit(self, x, y):
        return any(ax <= cx < ax + aw and ay <= cy < ay + ah
                   for cx, cy in cells(x, y) for ax, ay, aw, ah in self.avoid)

    def reach(self):
        """The predicted search from every entry: (positions, {(p, dir): verdict})."""
        seen, edges = set(self.entries), {}
        todo = list(self.entries)
        while todo:
            p = todo.pop()
            for d, (dx, dy) in STEPS.items():
                q = (p[0] + dx, p[1] + dy)
                if q[0] < 0 or q[1] < 0 or self.solid(*q):
                    edges[(p, d)] = "blocked"
                elif self.blocked_by_exit(*q):
                    edges[(p, d)] = "exit"
                else:
                    edges[(p, d)] = "open"
                    if q not in seen:
                        seen.add(q)
                        todo.append(q)
        return seen, edges


def cells(x, y, w=BOX, h=BOX):
    return [(cx, cy) for cy in range(y // 8, (y + h - 1) // 8 + 1)
            for cx in range(x // 8, (x + w - 1) // 8 + 1)]


def overlap(a, b):
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return ax < bx + bw and bx < ax + aw and ay < by + bh and by < ay + ah


def rooms_of(project):
    with open(os.path.join(project, "world.toml"), "rb") as f:
        world = tomllib.load(f)
    return [Room(world, i) for i in range(len(world["scene"]))]


def digest(rows):
    return hashlib.sha256(json.dumps(rows).encode()).hexdigest()[:16]


# ---------------------------------------------------------------------------
# The data half: the collision pinned, the picture agreeing with it.

def data_checks(rooms):
    print("\n[the collision pinned, and drawn the way it blocks]")
    walked = sorted(r.name for r in rooms if r.type == "topdown")
    check("every room with a walking player is checked: %s and the Hryggstig" % ", ".join(walked),
          set(walked) | {RIDGE} == set(COLLISION)
          and [r.type for r in rooms if r.name == RIDGE] == ["platform"],
          sorted(set(COLLISION) ^ (set(walked) | {RIDGE})))
    for r in rooms:
        if r.name in COLLISION:
            check("%s: the collision rows are the pinned ones" % r.name,
                  digest(r.coll) == COLLISION[r.name], digest(r.coll))
    for r in rooms:
        if r.type != "topdown":
            continue
        seen, _ = r.reach()
        covered = set()
        for p in seen:
            covered.update(cells(*p))
        under_solid, under_body = {}, {}
        for cy in range(r.h):
            for cx in range(r.w):
                t = r.sc["map"][cy][cx]
                if r.coll[cy][cx]:
                    under_solid.setdefault(t, (cx, cy))
                elif (cx, cy) in covered:
                    under_body.setdefault(t, (cx, cy))
        both = {t: (under_solid[t], under_body[t]) for t in set(under_solid) & set(under_body)
                if t not in STANDOFF.get(r.name, set())}
        check("%s: no tile drawn under a wall is also under the body (%d tiles walked)"
              % (r.name, len(under_body)), not both,
              "tile: (solid cell, walked cell) %s" % both)
        stale = STANDOFF.get(r.name, set()) - (set(under_solid) & set(under_body))
        check("%s: every listed stand-off tile is still one" % r.name, not stale, stale)


# ---------------------------------------------------------------------------
# The ROM half (runs in a CHILD: PyBoy's tick can hang a whole process).

def child(rom, noi, plan_path, out):
    import verify as V
    with open(plan_path) as f:
        plan = json.load(f)
    sym = V.symbols(noi)
    g = V.Game(V.Machine("gameboy", rom), sym, dict(V.program().variables))
    g.title()

    def u8(name, k=0):
        return g.m.read(sym[name] + k)

    def u16(name, k=0):
        a = sym[name] + 2 * k
        return g.m.read(a) | g.m.read(a + 1) << 8

    def put(x, y, settle=2):
        """The body warped to (x, y). A far warp in a scrolling room takes
        the camera a while (the body did not move for 26 frames once): an
        approach settles 60 frames first."""
        for name, v in (("_vm_player_px", x), ("_vm_player_py", y)):
            g.m.write(sym[name], v & 0xFF)
            g.m.write(sym[name] + 1, v >> 8)
        g.m.run(settle)

    def actors():
        return [[k, u16("_vm_actor_a_x", k), u16("_vm_actor_a_y", k), u8("_vm_actor_a_bw", k),
                 u8("_vm_actor_a_bh", k), u8("_vm_actor_a_box_x", k), u8("_vm_actor_a_box_y", k)]
                for k in range(POOL) if u8("_vm_actor_a_active", k)]

    def enter(room, at, actors_block):
        g.goto(room, *at)
        if not actors_block:
            g.m.write(sym["_vm_player_no_ablock"], 1)

    def hold(button, until, limit=160):
        """Hold `button` until `until(x, y)`, the room changes or the body
        stalls; the frames as (room, x, y, actors)."""
        g.m.press(button)
        track, last, still = [], None, 0
        for _ in range(limit):
            g.m.run(1)
            r, x, y = g.where()
            track.append([r, x, y, actors()])
            if r != plan["room_now"] or until(x, y):
                break
            still = still + 1 if (x, y) == last else 0
            last = (x, y)
            if still >= STALL:
                break
        g.m.press()
        g.m.run(1)
        return track

    res = {"walk": {}, "actors": {}, "approach": [], "kid": [], "kid_meets": [], "ridge": []}
    for room in plan["topdown"]:
        idx, start = room["idx"], tuple(room["start"])
        plan["room_now"] = idx
        enter(idx, start, False)
        res["actors"][str(idx)] = actors()
        exits = {tuple(p) for p in room["exit_steps"]}
        probes, seen, todo = [], {start}, [start]
        while todo:
            p = todo.pop()
            for d, (dx, dy) in STEPS.items():
                q = (p[0] + dx, p[1] + dy)
                if q[0] < 0 or q[1] < 0 or (p[0], p[1], d) in exits:
                    continue
                put(*p)
                t = hold(d, lambda x, y, q=q: (x, y) == q)
                r, x, y = t[-1][:3] if t else (idx, p[0], p[1])
                probes.append([p[0], p[1], d, r, x, y])
                if r != idx:
                    enter(idx, start, False)
                elif (x, y) == q and q not in seen:
                    seen.add(q)
                    todo.append(q)
        res["walk"][str(idx)] = {"probes": probes, "reached": sorted(seen)}
        # pair 3: the actor block back on, each NPC approached
        enter(idx, start, True)
        for k, side, sx, sy, button in room["approaches"]:
            put(sx, sy, settle=60)
            t = hold(button, lambda x, y: False, limit=90)
            res["approach"].append([idx, k, side, sx, sy, t])
            if g.where()[0] != idx:
                enter(idx, start, True)
    # pair 2: the kid's walk, the player parked away from it
    kid = plan["kid"]
    plan["room_now"] = kid["idx"]
    enter(kid["idx"], tuple(kid["park"]), True)
    for _ in range(1200):
        g.m.run(1)
        res["kid"].append(actors())
    # pair 3: the kid walks into a player standing on its path
    put(*kid["stand"])
    for _ in range(900):
        g.m.run(1)
        r, x, y = g.where()
        res["kid_meets"].append([x, y, actors()])
    # the Hryggstig: east and back, the bush hewn
    rg = plan["ridge"]
    plan["room_now"] = rg["idx"]
    g.goto(rg["idx"], *rg["start"])
    res["ridge_actors"] = actors()
    g.set_cell("flags", g.cell("flags") | HEW_CUT)
    g.goto(rg["idx"], *rg["start"])
    back = {"right": "left", "left": "right"}
    for way, done in (("right", lambda x: x >= rg["east"]), ("left", lambda x: x <= rg["start"][0])):
        f, stall, last = 0, 0, None
        while f < 3000:
            held = (way, "a") if f % 40 < 12 else (way,)
            if stall >= 40:
                # stuck at a step: back off and take it with a running jump
                # (A beside a figure TALKS instead of jumping: the interact gate)
                stall = 0
                for b in range(48):
                    g.m.press(back[way]) if b < 24 else g.m.press(way, "a") if b < 36 else g.m.press(way)
                    g.m.run(1)
                    f += 1
                    r, x, y = g.where()
                    res["ridge"].append([r, x, y, g.box()])
                continue
            if g.m.held != held:
                g.m.press(*held)
            g.m.run(1)
            f += 1
            r, x, y = g.where()
            res["ridge"].append([r, x, y, g.box()])
            stall = stall + 1 if (x, y) == last else 0
            last = (x, y)
            if r != rg["idx"] or done(x):
                break
        g.m.press()
        for _ in range(12):            # close a box a talk opened
            if g.box() is None:
                break
            g.tap("a", settle=20)
        g.m.run(30)
    with open(out, "w") as f:
        json.dump(res, f)


def rom_checks(rooms, project):
    from mosaik8_build import gbdk_available
    if not gbdk_available():
        print("SKIP the ROM checks: GBDK is not installed")
        return
    try:
        import pyboy  # noqa: F401
    except ImportError:
        print("SKIP the ROM checks: PyBoy is not installed")
        return
    os.environ["FJAUM_VERIFY_PROJECT"] = project
    import verify as V
    tmp = tempfile.mkdtemp(prefix="fjaum_coll_")
    built = V.debug_build("gameboy", tmp)
    if not built:
        check("the --debug Game Boy build links", False)
        return
    rom, noi = built
    by = {r.name: r for r in rooms}
    topdown = [r for r in rooms if r.type == "topdown"]
    plan = {"topdown": [], "kid": {}, "ridge": {}}
    pred = {}
    for r in topdown:
        seen, edges = r.reach()
        pred[r.idx] = (seen, edges)
        exit_steps = [[p[0], p[1], d] for (p, d), v in edges.items() if v == "exit"]
        aps = []
        for k, o in enumerate(r.npcs):
            if (r.name, o["kind"]) == WALKER:
                continue
            for side, (sx, sy, b) in (("left", (o["x"] - 24, o["y"], "right")),
                                      ("right", (o["x"] + 24, o["y"], "left")),
                                      ("above", (o["x"], o["y"] - 24, "down")),
                                      ("below", (o["x"], o["y"] + 24, "up"))):
                if (sx, sy) in seen:
                    aps.append([k, side, sx, sy, b])
        plan["topdown"].append({"idx": r.idx, "start": list(r.entries[0]),
                                "exit_steps": exit_steps, "approaches": aps})
    kid_room = by[KID_ROOM]
    plan["kid"] = {"idx": kid_room.idx, "park": list(kid_room.entries[0]), "stand": list(KID_STAND)}
    plan["ridge"] = {"idx": by[RIDGE].idx, "start": list(RIDGE_START), "east": RIDGE_EAST}
    plan_path = os.path.join(tmp, "plan.json")
    with open(plan_path, "w") as f:
        json.dump(plan, f)
    out = os.path.join(tmp, "rom.json")
    try:
        p = subprocess.run([sys.executable, "-B", os.path.abspath(__file__), "--child",
                            rom, noi, plan_path, out], env=os.environ,
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=900)
        ok = p.returncode == 0 and os.path.isfile(out)
        detail = ((p.stdout or "") + (p.stderr or ""))[-1500:]
    except subprocess.TimeoutExpired:
        ok, detail = False, "timed out (900 s)"
    check("the ROM run finished", ok, detail)
    if not ok:
        return
    with open(out) as f:
        res = json.load(f)

    print("\n[1. the player against the environment, top-down rooms]")
    for r in topdown:
        seen, edges = pred[r.idx]
        rec = res["walk"][str(r.idx)]
        wrong = []
        for px, py, d, rr, x, y in rec["probes"]:
            p, (dx, dy) = (px, py), STEPS[d]
            want = edges.get((p, d))
            if rr != r.idx:
                wrong.append("%s %s left the room (to %d)" % (p, d, rr))
            elif want == "open" and (x, y) != (px + dx, py + dy):
                wrong.append("%s %s should step 8 px, stopped at %s" % (p, d, (x, y)))
            elif want == "blocked" and (x, y) != p:
                wrong.append("%s %s should not move, went to %s" % (p, d, (x, y)))
            elif want is None:
                wrong.append("%s: a position the collision does not reach" % (p,))
        reached = {tuple(p) for p in rec["reached"]}
        check("%s: %d probes from %d positions, each as the collision says"
              % (r.name, len(rec["probes"]), len(reached)), not wrong, wrong[:6])
        check("%s: the same %d positions reached as the collision predicts" % (r.name, len(seen)),
              reached == seen, "rom only %s, predicted only %s"
              % (sorted(reached - seen)[:6], sorted(seen - reached)[:6]))

    print("\n[1. the Hryggstig: east and back, jumping]")
    rg = by[RIDGE]
    track = [t[:3] for t in res["ridge"] if t[0] == rg.idx]
    xs = [t[1] for t in track]
    talks = sorted({t[3] for t in res["ridge"] if t[3] is not None})
    print("  (boxes opened on the way: %s)" % (talks or "none"))
    check("the Hryggstig: the body crosses to x %d and back to x %d" % (RIDGE_EAST, RIDGE_START[0]),
          len(track) == len(res["ridge"]) and xs and max(xs) >= RIDGE_EAST
          and xs[-1] <= RIDGE_START[0], (min(xs or [0]), max(xs or [0]), len(res["ridge"]) - len(track)))
    inside = [(x, y) for _, x, y in track if rg.solid(x, y)]
    check("the Hryggstig: the body never overlaps a solid cell (%d frames)" % len(track),
          not inside, inside[:6])
    floating = []
    for a, b, c in zip(track, track[1:], track[2:]):
        if a[1:] == b[1:] or not (a[2] == b[2] == c[2] and (b[2] + BOX) % 8 == 0):
            continue
        if not any(rg.solid_cell(cx, (b[2] + BOX) // 8) for cx in range(b[1] // 8, (b[1] + BOX - 1) // 8 + 1)):
            floating.append(tuple(b[1:]))
    check("the Hryggstig: every frame it walks level, solid ground is under its feet",
          not floating, floating[:6])

    print("\n[2. the NPCs against the environment]")
    for r in topdown + [rg]:
        acts = res["ridge_actors"] if r is rg else res["actors"][str(r.idx)]
        check("%s: %d NPCs live, as placed" % (r.name, len(r.npcs)), len(acts) == len(r.npcs), acts)
        for k, x, y, bw, bh, bx, by_ in acts:
            lift = FEET_LIFT.get(r.npcs[k]["kind"], 0) if k < len(r.npcs) else 0
            box = (x + bx, y + by_, bw or BOX, (bh or BOX) - lift)
            check("%s: slot %d at (%d, %d) stands on clear cells" % (r.name, k, x, y),
                  not r.solid(*box))
            if r is rg:
                feet = (box[1] + box[3]) // 8
                check("the Hryggstig: slot %d stands on the ground" % k,
                      any(r.solid_cell(cx, feet) for cx in range(box[0] // 8, (box[0] + box[2] - 1) // 8 + 1)))
    kid_pos = {(x, y) for frame in res["kid"] for k, x, y, *_ in frame}
    moves = len(kid_pos)
    bad = sorted(p for p in kid_pos if kid_room.solid(*p))
    check("tessel: the kid walks (%d positions) and never onto a solid cell" % moves,
          moves > 16 and not bad, bad[:6])

    print("\n[3. the NPCs against the player]")
    for idx, k, side, _sx, _sy, t in res["approach"]:
        r = [x for x in topdown if x.idx == idx][0]
        hits = 0
        for rr, x, y, acts in t:
            for a in acts:
                if a[0] == k and rr == idx and overlap((x, y, BOX, BOX), (a[1], a[2], BOX, BOX)):
                    hits += 1
        rr, x, y, acts = t[-1]
        npc = [a for a in acts if a[0] == k]
        label = "%s: the player from the %s never walks into slot %d" % (r.name, side, k)
        check(label, hits == 0, "%d frames overlapping" % hits)
        if npc:
            ax, ay = npc[0][1], npc[0][2]
            gap = {"left": ax - (x + BOX), "right": x - (ax + BOX),
                   "above": ay - (y + BOX), "below": y - (ay + BOX)}[side]
            check("%s: ...and comes to rest flush against it (gap %d px)" % (r.name, gap), gap == 0)
    hits = sum(1 for x, y, acts in res["kid_meets"] for a in acts
               if overlap((x, y, BOX, BOX), (a[1], a[2], BOX, BOX)))
    check("tessel: the kid walking into a player on its path never overlaps it",
          hits == 0, "%d frames overlapping" % hits)


def main():
    if "--child" in sys.argv:
        i = sys.argv.index("--child")
        return child(*sys.argv[i + 1:i + 5])
    project = project_arg()
    rooms = rooms_of(project)
    data_checks(rooms)
    rom_checks(rooms, project)
    print("\n%s" % ("ALL PASS" if not FAILS else "%d FAILED" % len(FAILS)))
    for f in FAILS:
        print("  - " + f)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
