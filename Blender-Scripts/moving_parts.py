"""Finds the parts of a warframe that hang or sway, and guesses how each one moves.

Used by avatar_prep.py, which calls write(). Every warframe shares one body skeleton,
so any other bone that carries part of the model is an attachment. What an attachment
is gets worked out from its shape: where it hangs, which way it points, how long and
how bent it is, and whether its neighbours share one sheet of cloth.

Writes moving_parts.json, which the Unity tools read, and sway_page.html, where the
guesses can be watched and overruled. Lengths are in metres in Blender's directions:
x to the warframe's left, y to the back, z up.
"""
import base64
import json
import re
from pathlib import Path

import numpy as np

import optimize

TEMPLATE = Path(__file__).resolve().with_name("sway_page_template.html")
BODY = re.compile(r"GAME_[LRC]1_(ROOT|HIP|SPINE|NECK|HEAD|JAW|CLAV|ARM|LEG|FINGER|TWIST|WEAPON|BLADE)\d*\w*"
                  r"|(ATT_|GAME_).*(ATTACH|ARMOUR|VENTARM\d)|ATT_\w+")
# The attachment moves with this part of the body.
PLACES = (("hand", r"_(FINGER|WEAPON|ARM3)"), ("foot", r"_LEG[3-5]"), ("arm", r"_(ARM|TWIST|BLADE)|VENTARM|SHOULDERARMOUR"),
          ("leg", r"_LEG"), ("head", r"_(HEAD|NECK|JAW)"), ("chest", r"CHESTARMOUR"),
          ("back", r"_(SPINE|CLAV|RIFLE)"), ("hips", r""))

# How each kind moves. Each number goes from the stiff end to the floppy end; the
# floppiness (0 to 100) picks a place between them. Approved for one warframe's ribbons and
# fins in VR; ribbon at 90 and fin at 40 are those settings.
KINDS = {
    "ribbon": {"title": "Limp ribbon", "floppiness": 90, "pull": [0.25, 0], "spring": [0.7, 0.7], "stiffness": [0, 0],
               "gravity": [0.55, 1.05], "gravityFalloff": [0.3, 0], "immobile": [0, 0], "limit": [100, 180]},
    "cape": {"title": "Cape", "floppiness": 60, "pull": [0.4, 0.03], "spring": [0.5, 0.6], "stiffness": [0.1, 0],
             "gravity": [0.2, 0.8], "gravityFalloff": [0.6, 0.1], "immobile": [0.3, 0], "limit": [35, 110]},
    "skirt": {"title": "Skirt", "floppiness": 50, "pull": [0.5, 0.05], "spring": [0.4, 0.5], "stiffness": [0.3, 0],
              "gravity": [0.1, 0.6], "gravityFalloff": [0.8, 0.2], "immobile": [0.5, 0.1], "limit": [20, 90]},
    "fin": {"title": "Springy fin", "floppiness": 40, "pull": [0.6, 0.1], "spring": [0.5, 0.5], "stiffness": [0.5, 0],
            "gravity": [0, 0], "gravityFalloff": [0, 0], "immobile": [0.6, 0.1], "limit": [4, 39]},
    "limb": {"title": "Extra limb", "floppiness": 30, "pull": [0.8, 0.3], "spring": [0.3, 0.5], "stiffness": [0.8, 0.1],
             "gravity": [0, 0], "gravityFalloff": [0, 0], "immobile": [0.8, 0.3], "limit": [3, 23]},
    "still": {"title": "Holds still", "floppiness": 0},
}
NUMBERS = ("pull", "spring", "stiffness", "gravity", "gravityFalloff", "immobile", "limit")


def physics(kind, floppiness):
    """The page has the same sum in JavaScript."""
    if kind == "still":
        return dict.fromkeys(NUMBERS, 0)
    t = floppiness / 100
    return {n: round(KINDS[kind][n][0] * (1 - t) + KINDS[kind][n][1] * t, 4) for n in NUMBERS}


def is_body(name):
    return bool(BODY.fullmatch(name))


def place_of(name):
    return next(place for place, words in PLACES if re.search(words, name))


class Model:
    """Bones and skin as plain numbers."""

    def __init__(self, rig, meshes):
        bones = rig.data.bones
        self.names = [b.name for b in bones]
        self.index = {n: i for i, n in enumerate(self.names)}
        self.parent = [self.index[b.parent.name] if b.parent else -1 for b in bones]
        self.children = [[self.index[c.name] for c in b.children] for b in bones]
        self.head = np.array([rig.matrix_world @ b.head_local for b in bones], float)
        self.points, self.owners, self.shares, self.meshes = [], [], [], {}
        start = 0
        for mesh in meshes:
            index, weight = self.skin(mesh)
            spot = np.array([mesh.matrix_world @ v.co for v in mesh.data.vertices], float)
            self.meshes[mesh.name] = (index, weight)
            self.points.append(spot)
            self.owners.append(index)
            self.shares.append(weight)
            start += len(spot)
        self.points, self.owners, self.shares = map(np.concatenate, (self.points, self.owners, self.shares))
        self.carried = np.bincount(self.owners.ravel(), self.shares.ravel(), len(self.names))
        self.below = self.carried.copy()  # with everything further down the chain
        for i in sorted(range(len(bones)), key=self.depth, reverse=True):
            if self.parent[i] >= 0:
                self.below[self.parent[i]] += self.below[i]

    def depth(self, i):
        n = 0
        while self.parent[i] >= 0:
            i, n = self.parent[i], n + 1
        return n

    def skin(self, mesh):
        """The four strongest bones of every point and their shares."""
        groups = [self.index.get(g.name, -1) for g in mesh.vertex_groups]
        index, weight = np.zeros((len(mesh.data.vertices), 4), int), np.zeros((len(mesh.data.vertices), 4))
        for n, v in enumerate(mesh.data.vertices):
            held = sorted(((g.weight, groups[g.group]) for g in v.groups if g.weight > 0 and groups[g.group] >= 0),
                          reverse=True)[:4]
            for k, (share, bone) in enumerate(held):
                index[n, k], weight[n, k] = bone, share
        total = weight.sum(1, keepdims=True)
        return index, np.divide(weight, total, out=np.zeros_like(weight), where=total > 0)


def strands_of(model):
    """Every unbranched run of attachment bones: (bones, the body bone it hangs from)."""
    found = []

    def body_above(i):
        while i >= 0 and not is_body(model.names[i]):
            i = model.parent[i]
        return i

    def walk(i):
        run = [i]
        while True:
            next_ones = [c for c in model.children[run[-1]] if model.below[c] > 0.5]
            if len(next_ones) != 1:
                break
            run.append(next_ones[0])
        if model.carried[run].sum() > 0.5:
            found.append((run, body_above(i)))
        for c in next_ones:
            walk(c)

    for i, name in enumerate(model.names):
        above = model.parent[i]
        if above >= 0 and not is_body(name) and is_body(model.names[above]) and model.below[i] > 0.5:
            walk(i)
    return found


def tip_of(model, run):
    """Where the last bone's skin ends, measured along the strand."""
    last = model.head[run[-1]]
    mine = ((model.owners == run[-1]) & (model.shares > 0.3)).any(1)
    before = model.head[run[-2]] if len(run) > 1 else None
    if not mine.any():
        return last + (0 if before is None else 0.3 * (last - before))
    away = model.points[mine] - last
    if before is None or np.linalg.norm(last - before) < 1e-4:
        reach = np.linalg.norm(away, axis=1)
        return last + away[reach >= np.percentile(reach, 95)].mean(0)
    along = (last - before) / np.linalg.norm(last - before)
    return last + along * max(0.01, float(np.percentile(away @ along, 95)))


def describe(model, run, anchor):
    line = np.vstack([model.head[run], tip_of(model, run)])
    steps = np.diff(line, axis=0)
    lengths = np.linalg.norm(steps, axis=1)
    steps, lengths = steps[lengths > 0.004], lengths[lengths > 0.004]
    ways = steps / lengths[:, None] if len(steps) else np.zeros((1, 3))
    bends = [float(np.degrees(np.arccos(np.clip(a @ b, -1, 1)))) for a, b in zip(ways, ways[1:])]
    length = float(lengths.sum())
    return {"bones": run, "line": line, "anchor": anchor, "place": place_of(model.names[anchor]),
            "length": length, "drop": float(line[0, 2] - line[-1, 2]) / max(length, 1e-6),
            "bend": max(bends, default=0.0), "heavy": float(model.carried[run].max() / model.carried[run].sum()),
            "width": width_of(model, run, line)}


def width_of(model, run, line):
    """How far its outer edges lie from its middle line."""
    mine = (np.isin(model.owners, run) & (model.shares > 0.5)).any(1)
    if not mine.any():
        return 0.0
    away = np.min([to_segment(model.points[mine], a, b) for a, b in zip(line, line[1:])], 0)
    return float(np.percentile(away, 90))


def linked(model, strands):
    """Pairs of strands that share points, as two strips of one sheet do."""
    strand_of = np.full(len(model.names), -1)
    for n, s in enumerate(strands):
        strand_of[s["bones"]] = n
    held = np.where(model.shares > 0.05, strand_of[model.owners], -1)
    pairs = {}
    for a in range(4):
        for b in range(a + 1, 4):
            both = (held[:, a] >= 0) & (held[:, b] >= 0) & (held[:, a] != held[:, b])
            for x, y in np.sort(held[both][:, [a, b]], 1):
                pairs[x, y] = pairs.get((x, y), 0) + 1
    return [p for p, count in pairs.items() if count >= 3]


def guess(strand, neighbours, ring):
    """The kind of movement, and why, in words for the page."""
    place, down = strand["place"], strand["drop"] > 0.6
    if place in ("hand", "foot"):
        return "still", f"It sits on a {place}, so it stays put instead of getting in the way."
    if strand["length"] < 0.08 or len(strand["bones"]) < 2:
        return "still", "It is one solid piece, too short or too simple to bend."
    if strand["heavy"] > 0.95:
        return "still", "Almost all of it follows a single bone, so it can't bend. It can still swing as one piece."
    if len(strand["bones"]) == 2 and strand["drop"] < 0.6:
        return "still", "It is a short, stiff piece, so swaying would look wrong on it."
    if strand["bend"] > 45 and strand["length"] > 0.35 and len(strand["bones"]) <= 8 and not neighbours:
        return "limb", "It is long and has a sharp joint, like a leg or an arm."
    if strand["length"] > 1.5 and not down:
        return "limb", "It is longer than the body and doesn't hang, so it gets a limb's stiffness."
    if place == "hips" and down:
        if neighbours or ring:
            return "skirt", "It hangs from the hips beside others, the way the panels of a skirt do."
        return ("skirt", "It is a wide panel that hangs from the hips.") if strand["width"] > 0.045 else \
            ("ribbon", "It hangs from the hips by itself.")
    if place == "chest" and down:
        return ("skirt", "It is a wide panel that hangs from the chest.") if strand["width"] > 0.045 else \
            ("ribbon", "It hangs from the chest by itself.")
    if place == "back" and down:
        return ("cape", "It hangs from the back as one sheet, so it moves together.") if neighbours else \
            ("ribbon", "It hangs from the back by itself.")
    if down and strand["drop"] > 0.75:
        return "ribbon", "It hangs straight down, so it can trail behind when you walk or turn."
    return "fin", "It sticks out instead of hanging down, so it bends a little and springs back."


def find_parts(model, extras={}):
    strands = [describe(model, run, anchor) for run, anchor in strands_of(model)]
    added = {}  # extra parts, each one by itself with its own menu button
    for s in strands:
        title = extras.get(model.names[s["bones"][0]])
        if title:
            added.setdefault(title, []).append(s)
    strands = [s for s in strands if model.names[s["bones"][0]] not in extras]
    links = linked(model, strands)
    # A ring of separate flaps is a skirt too, but jointed limbs don't count.
    hips = [n for n, s in enumerate(strands) if s["place"] == "hips" and s["drop"] > 0.6 and len(s["bones"]) > 1
            and (s["bend"] <= 45 or len(s["bones"]) > 8)]
    groups = {}
    for n, s in enumerate(strands):
        neighbours = [x for pair in links if n in pair for x in pair if x != n and strands[x]["place"] == s["place"]]
        s["kind"], s["why"] = guess(s, neighbours, n in hips and len(hips) >= 4)
        # Big limbs apart from small ones, so that they can be hidden by themselves.
        size = "big " if s["kind"] == "limb" and s["length"] > 1.5 else ""
        groups.setdefault((s["place"], s["kind"], size), []).append(s)
    named = {"hand": "Hands", "foot": "Feet", "arm": "Arms", "leg": "Legs", "head": "Head", "chest": "Chest", "back": "Back", "hips": "Hips"}
    what = {"ribbon": "ribbons", "cape": "cape", "skirt": "skirt", "fin": "fins", "limb": "extra limbs", "still": "solid pieces"}
    parts = []
    for (place, kind, size), members in groups.items():
        kept = sorted(members, key=lambda s: (-round(s["line"][0, 0], 2), -s["line"][0, 2]))
        floppiness = KINDS[kind]["floppiness"]
        parts.append({
            "name": f"{named[place]}: {size}{what[kind]}", "place": place, "kind": kind, "guess": kind,
            # Limbs this long that stick out are left off until someone turns them on.
            "show": first_show(kind, kept),
            "why": kept[0]["why"], "floppiness": floppiness, **physics(kind, floppiness),
            "strands": [strand_out(model, s) for s in kept]})
    for title, members in added.items():
        main = max(members, key=lambda s: s["length"])
        kind, why = guess(main, [], False)
        floppiness = KINDS[kind]["floppiness"]
        parts.append({
            "name": f"Extra: {title}", "place": main["place"], "kind": kind, "guess": kind, "show": "button",
            "why": "It is an extra part, so it starts hidden behind a menu button. " + why,
            "floppiness": floppiness, **physics(kind, floppiness), "strands": [strand_out(model, s) for s in members]})
    order = list(named)
    return sorted(parts, key=lambda p: (p["kind"] == "still", order.index(p["place"]), p["kind"]))


def first_show(kind, strands):
    if kind != "limb" or max(s["length"] for s in strands) <= 1.5:
        return "always"
    return "button" if any(s["drop"] > 0.6 for s in strands) else "never"


def strand_out(model, s):
    near = np.isin(model.owners, s["bones"]) & (model.shares > 0.5)
    points = model.points[near.any(1)]
    line, thick = s["line"], 0.01
    if len(points):
        away = np.min([to_segment(points, a, b) for a, b in zip(line, line[1:])], 0)
        thick = float(np.clip(np.percentile(away, 30), 0.008, 0.03))
    return {"root": model.names[s["bones"][0]], "bones": [model.names[b] for b in s["bones"]],
            "hangsFrom": model.names[model.parent[s["bones"][0]]],
            "end": rounded(line[-1]), "radius": round(thick, 4), "length": round(s["length"], 3)}


def to_segment(points, a, b):
    along = b - a
    t = np.clip((points - a) @ along / max(along @ along, 1e-9), 0, 1)
    return np.linalg.norm(points - a - t[:, None] * along, axis=1)


def rounded(values):
    return [round(float(v), 5) for v in values]


# Shapes that keep cloth out of the body: name, the bone they follow, from bone, to bone.
SHAPES = [("torso", "GAME_C1_SPINE4", "GAME_C1_SPINE2", "GAME_C1_NECK1"), ("hips", "GAME_C1_HIP1", "GAME_L1_LEG1", "GAME_R1_LEG1"),
          ("head", "GAME_C1_HEAD1", "GAME_C1_NECK2", "GAME_C1_HEAD1")]
for _s in "LR":
    SHAPES += [(f"upper arm {_s}", f"GAME_{_s}1_ARM1", f"GAME_{_s}1_ARM1", f"GAME_{_s}1_ARM2"),
               (f"forearm {_s}", f"GAME_{_s}1_ARM2", f"GAME_{_s}1_ARM2", f"GAME_{_s}1_ARM3"),
               (f"thigh {_s}", f"GAME_{_s}1_LEG1", f"GAME_{_s}1_LEG1", f"GAME_{_s}1_LEG2"),
               (f"shin {_s}", f"GAME_{_s}1_LEG2", f"GAME_{_s}1_LEG2", f"GAME_{_s}1_LEG3")]
TOUCHES = {"head": ["torso", "head"], "back": ["torso", "hips", "thigh L", "thigh R"],
           "chest": ["torso", "hips", "thigh L", "thigh R"],
           "hips": ["hips", "thigh L", "thigh R", "shin L", "shin R"],
           "arm L": ["torso", "hips", "upper arm L", "forearm L"], "arm R": ["torso", "hips", "upper arm R", "forearm R"],
           "leg L": ["thigh L", "shin L"], "leg R": ["thigh R", "shin R"]}


def body_shapes(model):
    shapes = []
    for name, bone, low, high in SHAPES:
        if bone == "GAME_C1_SPINE4" and bone not in model.index:
            bone = "GAME_C1_SPINE5"  # a shorter spine
        if not {bone, low, high} <= model.index.keys():
            continue
        a, b = model.head[model.index[low]].copy(), model.head[model.index[high]].copy()
        if name == "head":
            b[2] += 0.08
        family = {"torso": "_(SPINE|CLAV)", "hips": "_HIP|_LEG1", "head": "_HEAD"}.get(name, re.escape(bone[4:]) + "$|"
                  + bone[4:7] + "_TWIST" + bone[-1] + r"\w?$")
        own = [i for i, n in enumerate(model.names) if is_body(n) and re.search(family, n)]
        mine = np.where(np.isin(model.owners, own), model.shares, 0).sum(1) > 0.6
        away = to_segment(model.points[mine], a, b)
        # The middle of the skin, not its outermost plates: cloth should rest on it, not float.
        limits = {"torso": (0.08, 0.13), "hips": (0.08, 0.125), "head": (0.07, 0.11)}.get(name, (0.035, 0.085))
        radius = float(np.clip(np.median(away) if len(away) else 0, *limits))
        shapes.append({"name": name, "bone": bone, "a": rounded(a), "b": rounded(b), "radius": round(radius, 4)})
    return shapes


def touching(model, parts, shapes):
    """Which body shapes each strand rests on. Cloth that starts inside a shape would be
    pushed out of place, so shapes shrink a little to fit and what still doesn't fit is let go."""
    have = {s["name"]: s for s in shapes}
    gaps = {}
    for part in parts:
        for strand in part["strands"]:
            place = part["place"]
            if place in ("arm", "leg"):
                place += " L" if strand["end"][0] > 0 else " R"
            joints = np.array([model.head[model.index[b]] for b in strand["bones"][1:]] + [strand["end"]])
            strand["touches"] = []
            for name in TOUCHES.get(place, []) if part["kind"] != "still" else []:
                if name in have:
                    a, b = np.array(have[name]["a"]), np.array(have[name]["b"])
                    gap = float(to_segment(joints, a, b).min()) - strand["radius"]
                    gaps.setdefault(name, []).append((gap, strand))
    for name, near in gaps.items():
        shape = have[name]
        close = [g for g, _ in near if g < shape["radius"]]
        shape["radius"] = round(max(0.7 * shape["radius"], min([shape["radius"], *close])), 4)
        for gap, strand in near:
            if gap >= shape["radius"] - 0.003:
                strand["touches"].append(name)


def pack(values, kind):
    return base64.b64encode(np.ascontiguousarray(values).astype(kind).tobytes()).decode()


def page_shape(model, meshes, mat):
    """The triangles of one material with their bones, as buffers for the page."""
    chunks = []
    for mesh in meshes:
        data = mesh.data
        total = len(data.loops)
        corner, normals, uvs = np.empty(total, np.int32), np.empty(total * 3, np.float32), np.empty(total * 2, np.float32)
        points = np.empty(len(data.vertices) * 3, np.float32)
        material = np.empty(len(data.polygons), np.int32)
        data.loops.foreach_get("vertex_index", corner)
        data.vertices.foreach_get("co", points)
        data.loops.foreach_get("normal", normals)
        data.uv_layers[0].data.foreach_get("uv", uvs)
        data.polygons.foreach_get("material_index", material)
        slots = [i for i, s in enumerate(mesh.material_slots) if s.material == mat]
        keep = np.repeat(np.isin(material, slots), 3)
        index, weight = model.meshes[mesh.name]
        chunks.append(np.concatenate((points.reshape(-1, 3)[corner], normals.reshape(-1, 3), uvs.reshape(-1, 2),
                                      index[corner], np.round(weight[corner], 3)), 1)[keep])
    corners = np.round(np.concatenate(chunks), 4).astype("<f4")
    unique, order = np.unique(corners, axis=0, return_inverse=True)
    return {"p": pack(unique[:, :3], "<f4"), "n": pack(unique[:, 3:6], "<f4"), "t": pack(unique[:, 6:8], "<f4"),
            "b": pack(unique[:, 8:12], "<u2"), "w": pack(unique[:, 12:16], "<f4"),
            "i": pack(order.reshape(-1), "<u4"), "count": len(corners)}


def fit_rank(rig, meshes, model, parts):
    """Brings bones and swaying parts within VRChat's Good limits, changing parts in place."""
    skinned = {model.names[i] for i in np.flatnonzero(model.carried > 0)}
    parents = {n: model.names[p] for n, p in zip(model.names, model.parent) if p >= 0}
    plan = optimize.Plan(parts, parents, dict(zip(model.names, model.head.tolist())), skinned,
                         own_materials(meshes, model, parts))
    before = plan.now()
    plan.run()
    toggles = [{"name": p["name"], "materials": p["materials"]} for p in parts if p.get("materials")]
    parts[:] = [p for p in parts if not p.get("materials")]
    for part in parts:
        for strand in part["strands"]:
            strand.pop("carries", None)
    if plan.folded:
        import bpy
        optimize.apply(bpy, rig, meshes, plan)
        model = Model(rig, meshes)
    after = plan.now()
    print(f"RANK before: {before}")
    print(f"RANK after: {after}")
    for note in plan.notes:
        print(f"Optimized: {note}")
    return model, toggles, {"before": before, "after": after, "limits": optimize.GOOD, "notes": plan.notes,
                            "fixedBones": after["bones"]}


def own_materials(meshes, model, parts):
    """For each part with a menu button, its materials, if no other part of the model uses them."""
    owner = {model.index[b]: p["name"] for p in parts if p["show"] == "button" for s in p["strands"] for b in s["bones"]}
    users = {}
    for mesh in meshes:
        index, _ = model.meshes[mesh.name]
        for polygon in mesh.data.polygons:
            held = [owner.get(int(index[v][0])) for v in polygon.vertices]
            material = mesh.material_slots[polygon.material_index].material.name
            users.setdefault(material, set()).add(max(set(held), key=held.count))
    found = {}
    for part in parts:
        if part["show"] != "button":
            continue
        mine = [m for m, who in users.items() if part["name"] in who]
        if mine and all(users[m] == {part["name"]} for m in mine):
            found[part["name"]] = sorted(mine)
    return found


def eye_point(model, meshes):
    """Where the eyes would be, from the shape of the head. Horns and crests are left out."""
    head = model.index["GAME_C1_HEAD1"]
    base = model.head[head]
    found = []
    for mesh in meshes:
        index, _ = model.meshes[mesh.name]
        world = mesh.matrix_world
        found += [tuple(world @ v.co) for v in mesh.data.vertices if int(index[v.index][0]) == head]
    if len(found) < 50:
        return rounded(base + np.array((0, -0.11, 0.05)))
    points = np.array(found) - base
    skull = points[np.hypot(points[:, 0], points[:, 1]) < 0.09]
    crown = np.percentile(skull[:, 2], 96) if len(skull) else 0.16
    up = float(np.clip(0.28 * crown, 0.04, 0.065))  # crests make heads look taller than they are
    face = points[(np.abs(points[:, 0]) < 0.045) & (np.abs(points[:, 2] - up) < 0.02)]
    ahead = float(np.clip(-face[:, 1].min() if len(face) else 0.11, 0.06, 0.15))
    return rounded(base + np.array((0, -ahead, up)))


def write(rig, meshes, picked, out, chosen, name, smaller, extras={}):
    """picked: material to what the colour picker knows about it. smaller halves one of its pictures."""
    model = Model(rig, meshes)
    parts, shapes = find_parts(model, extras), body_shapes(model)
    touching(model, parts, shapes)
    model, toggles, rank = fit_rank(rig, meshes, model, parts)
    result = {"version": 1, "name": name, "bodyBones": [n for n in model.names if is_body(n)],
              "headAt": rounded(model.head[model.index["GAME_C1_HEAD1"]]), "parts": parts, "shapes": shapes,
              "toggles": toggles, "rank": rank, "view": eye_point(model, meshes),
              "pieces": [{"name": m.name.replace("_", " ").capitalize(), "mesh": m.name, "button": False}
                         for m in meshes if m.name not in ("body", "extras")],
              "glow": sorted(mat.name for mat, picker in picked.items()
                             if "energy_1" in (picker.get("slots") or {}).values())}
    (out / "moving_parts.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
    for part in parts:
        print(f"Moving part: {part['name']}, {len(part['strands'])} strands, {KINDS[part['kind']]['title'].lower()}")
    if not TEMPLATE.is_file():
        print(f"No {TEMPLATE.name} beside the script, so no page to review the moving parts was made.")
        return result
    page, marker = TEMPLATE.read_text(encoding="utf-8"), "/*MODEL*/null"
    if page.count(marker) != 1:
        raise ValueError(f"{TEMPLATE.name} is damaged.")
    looks = []
    for mat, picker in picked.items():
        shape = page_shape(model, meshes, mat)
        if shape["count"]:
            looks.append({**picker, "maps": [smaller(m) for m in picker["maps"]], **shape})
    page_model = {"result": result, "kinds": KINDS, "chosen": chosen, "looks": looks,
                  "bones": [{"name": n, "parent": p, "at": rounded(h)}
                            for n, p, h in zip(model.names, model.parent, model.head)]}
    (out / "sway_page.html").write_text(page.replace(marker, json.dumps(page_model)), encoding="utf-8")
    print("Moving parts page written.")
    return result
