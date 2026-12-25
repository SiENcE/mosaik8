"""mosaik_vm.kindsheets - which sprite sheet each kind wears, resolved.

Per-room sprite residency (`studio.toml [sprites] residency = "room"`) loads a
kind's sheet from `[kind_sprites] <kind> = "<sheet file>"`. An editor's own
`[kind_sprites]` names a SPRITE, not a file, and a hand-made project has no such
table at all, so its imported art never reached the console.

`residency = "auto"` closes that: `load_studio(root)` returns the studio.toml a
generator would have wanted, worked out from what the author did say. A kind
shows, in this order (the rule an editor previews by):

  1. the first frame of its idle clip (else its default clip, else its first);
  2. the sprite its `[kind_sprites]` entry names (a sheet's file name works too);
  3. the sprite named like the kind, else the first one named `<kind>_...`.

The sheet holding that sprite is the kind's sheet, and a kind without a clip
gets a still one of that sprite, because the per-room loader draws clips. Every
other project's data comes back exactly as the file has it.
"""
import copy
import os

try:
    import toml
except ImportError:  # pragma: no cover
    toml = None

from .isa import VmError
from .projio import _find_world, _project_sprite_pngs, _read_world_kinds

AUTO = "auto"


def _frame_lists(clip):
    if clip.get("frames"):
        yield clip["frames"]
    for facing in ("down", "up", "left", "right"):
        if clip.get(facing):
            yield clip[facing]


def _clip_frames(clips):
    """Every sprite name a kind's clips use, the resting one first."""
    states = {s: c for s, c in clips.items() if isinstance(c, dict)}
    rest = (states.get("idle") or states.get(clips.get("default_state") or "")
            or next(iter(states.values()), None))
    out = []
    for clip in ([rest] if rest else []) + list(states.values()):
        for seq in _frame_lists(clip):
            out += [n for n in seq if n not in out]
    return out


def _sprite_index(root):
    """({sprite name: sheet path}, [sheet paths]) over `[assets] sprites`."""
    from mosaik_assets import sheet_cells, sprite_frame_descs
    where, sheets = {}, []
    for png in _project_sprite_pngs(root):
        if not os.path.isfile(png):
            continue
        sheets.append(png)
        for name in [d[0] for d in sheet_cells(png)] + list(sprite_frame_descs(png)):
            where.setdefault(name, png)
    return where, sheets


def _stem(root, kind, png):
    """The `[kind_sprites]` value for a sheet: a file directly in assets/."""
    if (os.path.normcase(os.path.abspath(os.path.dirname(png)))
            != os.path.normcase(os.path.abspath(os.path.join(root, "assets")))):
        raise VmError("the kind '%s' uses the sprite sheet %s: a sheet that is loaded "
                      "automatically has to lie directly in the assets folder"
                      % (kind, os.path.relpath(png, root).replace(os.sep, "/")))
    return os.path.splitext(os.path.basename(png))[0]


def resolve_auto(root, data):
    """`data` (a studio.toml dict) with `residency = "auto"` worked out; any
    other project's `data` is returned as it is."""
    if (data.get("sprites") or {}).get("residency") != AUTO:
        return data
    data = copy.deepcopy(data)
    where, sheets = _sprite_index(root)
    by_stem = {os.path.splitext(os.path.basename(p))[0]: p for p in sheets}
    links = data.get("kind_sprites") or {}
    anims = data.setdefault("animations", {})
    stems = {}
    for kind in _read_world_kinds(root):
        clips = anims.get(kind) or {}
        frames = _clip_frames(clips)
        link = links.get(kind)
        name = next((n for n in (frames[:1] + [link, kind]) if n in where), None)
        if name is None and link in by_stem:
            png = by_stem[link]
            name = next((n for n, p in where.items() if p == png), None)
        if name is None:
            name = next((n for n in sorted(where) if n.startswith(kind + "_")), None)
        if name is None:
            continue
        png = where[name]
        other = next((n for n in frames if where.get(n, png) != png), None)
        if other is not None:
            raise VmError("the animations of '%s' use two sprite sheets (%s from %s, %s "
                          "from %s): a kind loads one sheet, so put its pictures into one"
                          % (kind, name, os.path.basename(png),
                             other, os.path.basename(where[other])))
        stems[kind] = _stem(root, kind, png)
        if not frames:
            anims[kind] = {"idle": {"frames": [name], "period": 0}}
    data["sprites"] = dict(data["sprites"], residency="room")
    data["kind_sprites"] = stems
    return data


def unseen_kinds(root):
    """`[(kind, [names of the rooms it stands in])]` for the placed kinds of an
    "auto" project that no picture was found for: they run, collide and talk,
    and draw nothing."""
    path = os.path.join(root, "studio.toml")
    if not os.path.isfile(path):
        return []
    data = toml.load(path) or {}
    if (data.get("sprites") or {}).get("residency") != AUTO:
        return []
    import mosaik_scenes
    where = _find_world(root)
    if not where:
        return []
    shown = resolve_auto(root, data)["kind_sprites"]
    out = {}
    for i, scene in enumerate(mosaik_scenes.load_world(where)[0].get("scene") or []):
        room = scene.get("name") or str(i)
        for ob in scene.get("object") or []:
            kind = ob.get("kind")
            if kind not in shown and room not in out.setdefault(kind, []):
                out[kind].append(room)
    return sorted((k, rooms) for k, rooms in out.items() if rooms)


def load_studio(root):
    """studio.toml as the generators and the build read it ({} without one)."""
    path = os.path.join(root, "studio.toml")
    if not os.path.isfile(path):
        return {}
    return resolve_auto(root, toml.load(path) or {})
