"""Put exported Warframe parts together as one rigged, coloured avatar.

Run:  blender --background --python avatar_prep.py -- --job "C:\\path\\job.json" ["C:\\output"]
  or  blender --background --python avatar_prep.py -- "C:\\path\\to\\parts" ["C:\\output"]

A job file lists the parts, the bone each one hangs from, the colours, the
triangle budget and which parts to simplify first (see README). Add
--picker-only to write just the colour picker page.
A folder is one skin as Warframe-Exporter wrote it; subfolders are searched too.
Its body file is the one with "body" but not "cloth" in its name.
The body's skeleton is the one that is kept, and other parts' bones are added.
Colours are built from the exported material .txt files, the part's own masks
and the shared tiling textures they name, all found under the same Export.
Output: <name>_avatar.blend, <name>_avatar.fbx and a textures folder.
If colour_picker_template.html is beside this script, colour_picker.html is
written too: a page for choosing colours, which saves them as my_colours.json.
With a folder, put that file beside this script and run again to use them.
Lines starting STEP: tell how far it is. Any failure ends with one line
starting PROBLEM: and a non-zero exit code.
"""
import base64
import heapq
import itertools
import json
import math
import re
import struct
import sys
import tempfile
import traceback
import zlib
from pathlib import Path

import bpy
import bmesh
import numpy as np
from mathutils import Matrix, Quaternion, Vector
from mathutils.bvhtree import BVHTree

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import moving_parts  # finds what hangs or sways, for Unity
except ImportError:
    moving_parts = None
try:
    import live_recipe  # names the game pictures Unity draws fine patterns from
except ImportError:
    live_recipe = None
import nebula  # skin like glass with stars inside

TARGET_TRIS = 69500  # just under VRChat's PC "Very Poor" line of 70,000

# Cloth whose top bone is the generic GAME_C1_ROOT does not say what it hangs
# from. For the Deluxe back ribbons the upper spine fits best (measured).
ROOT_BONE = "GAME_C1_ROOT"
ROOT_CLOTH_ANCHOR = "GAME_C1_SPINE5"

# From the game's directions to Blender's: y up to z up, and sideways mirrored, because the
# models come out mirrored against the game's numbers. Without the mirror, offsets go to the
# wrong side and armor turns the wrong way (measured on Naktavyre legs, Naimore and Techrot shoulders).
GAME_TO_BLENDER = Matrix.Rotation(math.radians(90), 4, "X") @ Matrix.Scale(-1, 4, (1, 0, 0))


def tris(obj):
    return sum(len(p.vertices) - 2 for p in obj.data.polygons)


def is_cloth(path):
    return "cloth" in path.name.lower()


def is_body(path):
    return "body" in path.name.lower() and not is_cloth(path)


def find_parts(folder):
    files = [
        f for f in folder.rglob("*")
        if f.suffix.lower() in (".gltf", ".glb")
        and "referencemesh" not in f.name.lower()  # physics helpers, not visible
    ]
    bodies = [f for f in files if is_body(f)]
    if len(bodies) != 1:
        sys.exit(f"Need exactly one body file, found {len(bodies)}: "
                 f"{[f.name for f in bodies]}")
    return bodies + sorted(f for f in files if f not in bodies)


def select_only(active, *others):
    bpy.ops.object.select_all(action="DESELECT")
    for obj in (active, *others):
        obj.select_set(True)
    bpy.context.view_layer.objects.active = active


def weighted_groups(mesh):
    names = {g.index: g.name for g in mesh.vertex_groups}
    return {names[g.group] for v in mesh.data.vertices
            for g in v.groups if g.weight > 0}


def own_offset(model):
    """Position, rotation (x, y, z, w) and scale are the game's own numbers."""
    x, y, z, w = model.get("rotation", (0, 0, 0, 1))
    return (Matrix.Translation(model.get("position", (0, 0, 0)))
            @ Quaternion((w, x, y, z)).to_matrix().to_4x4()
            @ Matrix.Scale(model.get("scale", 1), 4))


def placement(rig, model):
    """Where a part stored relative to a bone goes."""
    bone = model["bone"]
    if bone not in rig.data.bones:
        sys.exit(f"{model['id']} hangs from {bone}, which the skeleton does not have.")
    local = model["local"]
    return (rig.data.bones[bone].matrix_local
            @ rig.data.bones[ROOT_BONE].matrix_local.inverted()
            @ GAME_TO_BLENDER @ local @ GAME_TO_BLENDER.inverted())


def top_bone(rig):
    return max((b for b in rig.data.bones if b.parent is None),
               key=lambda b: len(b.children_recursive))


def merge_cloth_rig(rig, cloth_rig, meshes, model):
    """Hang a part's own skeleton from the body skeleton and join the two."""
    top = top_bone(cloth_rig)
    anchor = model["bone"]

    # Cloth is stored relative to its anchor bone, so move it there.
    move = placement(rig, model)
    cloth_rig.matrix_world = (rig.matrix_world @ move
                              @ rig.data.bones[ROOT_BONE].matrix_local
                              @ top.matrix_local.inverted())
    bpy.context.view_layer.update()

    # Apply the move to the meshes, then attach them to the body skeleton.
    for mesh in meshes:
        world = mesh.matrix_world.copy()
        mesh.parent = None
        mesh.data.transform(world)
        mesh.matrix_world.identity()

    def rename(bone, new, group):
        """Rename a bone; its vertex groups end up as `group`."""
        old = bone.name
        bone.name = new
        for mesh in meshes:  # Blender may or may not have renamed them already
            for name in (old, bone.name):
                if name != group and name in mesh.vertex_groups:
                    mesh.vertex_groups[name].name = group
        return bone.name

    # Left and right pieces can use the same bone names; keep them apart.
    for bone in cloth_rig.data.bones:
        if bone != top and bone.name in rig.data.bones:
            old, new = bone.name, f"{model['id']}_{bone.name}"
            model["renamed"][old] = new
            rename(bone, new, new)
    rename(top, "CLOTH_TOP", anchor)
    used = set().union(*(weighted_groups(m) for m in meshes))
    kept_bones = {model["renamed"].get(n, n) for n in model.get("keep_bones", [])}  # other parts hang from these
    cloth_names = [b.name for b in cloth_rig.data.bones if b.name != "CLOTH_TOP"]

    select_only(rig, cloth_rig)
    bpy.ops.object.join()

    bpy.ops.object.mode_set(mode="EDIT")
    bones = rig.data.edit_bones
    for child in list(bones["CLOTH_TOP"].children):
        child.use_connect = False
        child.parent = bones[anchor]
    bones.remove(bones["CLOTH_TOP"])
    # Drop cloth bones that move nothing and lead to nothing.
    changed = True
    while changed:
        changed = False
        for name in list(cloth_names):
            bone = bones[name]
            if name not in used and not bone.children and name not in kept_bones:
                bones.remove(bone)
                cloth_names.remove(name)
                changed = True
    bpy.ops.object.mode_set(mode="OBJECT")
    print(f"Cloth attached to {anchor} with {len(cloth_names)} bones.")


def hang_down(rig, meshes, bone_name, direction):
    """Swing a loose strap, exported sticking out, so that it hangs.

    bone_name is the first bone of the strap. The rest pose itself is changed.
    """
    if bone_name not in rig.data.bones:
        sys.exit(f"Nothing can hang from {bone_name}: there is no such bone.")
    first = rig.data.bones[bone_name]
    chain = [first, *first.children_recursive]
    start = first.head_local.copy()
    end = max((b.head_local for b in chain), key=lambda h: (h - start).length)
    if (end - start).length < 1e-4:
        sys.exit(f"Nothing can hang from {bone_name}: it is a single bone.")
    swing = (Matrix.Translation(start)
             @ (end - start).rotation_difference(Vector(direction)).to_matrix().to_4x4()
             @ Matrix.Translation(-start))
    names = {b.name for b in chain}
    # The game keeps the first stretch stiff. Hand it to the strap's first bone,
    # more with distance, so the strap bends where it leaves the armour.
    along = (end - start).normalized()
    second = min(((b.head_local - start).length for b in chain[1:]), default=0)
    for mesh in meshes:
        stiff = mesh.vertex_groups.get(first.parent.name) if first.parent else None
        if not stiff:
            continue
        loose = mesh.vertex_groups.get(bone_name) or mesh.vertex_groups.new(name=bone_name)
        for v in mesh.data.vertices:
            held = sum(g.weight for g in v.groups if g.group == stiff.index)
            far = (v.co - start).dot(along)
            if held and far > 0 and (v.co - start - along * far).length < second * 0.4:
                moved = held * min(1, far / (second * 0.5))
                loose.add([v.index], moved, "ADD")
                stiff.add([v.index], held - moved, "REPLACE")
    for mesh in meshes:
        groups = {g.index for g in mesh.vertex_groups if g.name in names}
        for v in mesh.data.vertices:
            total = sum(g.weight for g in v.groups)
            share = sum(g.weight for g in v.groups if g.group in groups)
            if share:
                v.co = v.co.lerp(swing @ v.co, share / total)
    select_only(rig)
    bpy.ops.object.mode_set(mode="EDIT")
    for name in names:
        rig.data.edit_bones[name].use_connect = False
    for name in names:
        rig.data.edit_bones[name].transform(swing)
    bpy.ops.object.mode_set(mode="OBJECT")


def hang_rigid(rig, mesh, model, skinned):
    """Fix a stiff piece to one body bone."""
    mesh.data.transform(mesh.matrix_world)
    mesh.parent = None
    mesh.matrix_world.identity()
    if not skinned:
        # Files without a skeleton come out facing backwards (measured on the
        # Naimore leg plates and a chest plate).
        mesh.data.transform(Matrix.Rotation(math.pi, 4, "Z"))
    mesh.data.transform(placement(rig, model))
    mesh.modifiers.clear()
    mesh.vertex_groups.clear()
    mesh.vertex_groups.new(name=model["bone"]).add(
        range(len(mesh.data.vertices)), 1, "REPLACE")


def match_pose(rig, part_rig, mesh):
    """Move a part from its own rest pose to the body's (the helmet's differs)."""
    names = {g.index: g.name for g in mesh.vertex_groups}
    shift = {name: rig.data.bones[name].matrix_local
             @ part_rig.data.bones[name].matrix_local.inverted()
             for name in weighted_groups(mesh) if name in rig.data.bones}
    for v in mesh.data.vertices:
        pairs = [(shift[names[g.group]], g.weight) for g in v.groups
                 if names[g.group] in shift]
        total = sum(w for _, w in pairs)
        if total:
            v.co = sum(((m @ v.co) * w for m, w in pairs), Vector()) / total


def attach(mesh, rig):
    world = mesh.matrix_world.copy()
    mesh.parent = rig
    mesh.matrix_world = world
    mods = [m for m in mesh.modifiers if m.type == "ARMATURE"]
    for m in mods:
        m.object = rig
    if not mods:
        mesh.modifiers.new("Armature", "ARMATURE").object = rig
    used = weighted_groups(mesh)
    for group in list(mesh.vertex_groups):
        if group.name not in rig.data.bones:
            if group.name in used:
                print(f"CHECK {mesh.name}: weighted bone missing: {group.name}")
            else:
                mesh.vertex_groups.remove(group)


def calm_armpits(meshes):
    """Hold the trim behind the armpits to the chest.

    Some of its points follow the arm far more than their neighbours and stand up
    as spikes when the arm is raised. The arm's share is held to a limit that
    grows with height, so neighbouring points move alike. The skin itself, which
    is the largest connected piece of the body, stays as it is.
    """
    skin = max(meshes, key=lambda m: len(m.data.vertices))
    arm = {g.index for g in skin.vertex_groups if re.fullmatch(r"GAME_[LR]1_(ARM1|TWIST1)", g.name)}
    chest = skin.vertex_groups["GAME_C1_SPINE5"]
    # Points split along texture seams share a place.
    owner = [tuple(round(c, 5) for c in v.co) for v in skin.data.vertices]
    near = {}
    for a, b in ((owner[e.vertices[0]], owner[e.vertices[1]]) for e in skin.data.edges):
        near.setdefault(a, set()).add(b)
        near.setdefault(b, set()).add(a)
    main, left = set(), set(near)
    while len(left) > len(main):
        piece, todo = set(), [left.pop()]
        while todo:
            spot = todo.pop()
            piece.add(spot)
            fresh = near[spot] - piece
            left -= fresh
            piece |= fresh
            todo.extend(fresh)
        main = max(main, piece, key=len)
    fixed = 0
    for v in skin.data.vertices:
        out, back, up = abs(v.co.x), v.co.y, v.co.z  # metres
        inside = min(1, max(0, (back - 0.04) / 0.03))  # fades in from the side to the back
        if owner[v.index] in main or not inside or not (0.1 < out < 0.23 and 1.25 < up < 1.42):
            continue
        held = [(g.group, g.weight) for g in v.groups if g.group in arm]
        share = sum(w for _, w in held)
        limit = min(0.6, max(0.05, 0.1 + 5 * (up - 1.32)))
        if share <= limit:
            continue
        kept = 1 - inside * (1 - limit / share)
        for group, weight in held:
            skin.vertex_groups[group].add([v.index], weight * kept, "REPLACE")
        chest.add([v.index], share * (1 - kept), "ADD")
        fixed += 1
    print(f"Armpit points steadied: {fixed}")


def limbs_first(rig):
    """List the forearm and hand before the twist bones, as VRChat needs.

    Blender keeps bones in the order they were made, so the twist bones are
    made again at the end of the list.
    """
    late = [b.name for b in rig.data.bones if re.fullmatch(r"GAME_[LR]1_TWIST[12]", b.name)]
    if not late:
        return
    select_only(rig)
    bpy.ops.object.mode_set(mode="EDIT")
    bones = rig.data.edit_bones
    for name in late:
        old = bones[name]
        place = old.matrix.copy()
        length, parent, children = old.length, old.parent, list(old.children)
        joined = [c.use_connect for c in children]
        deform, groups = old.use_deform, list(old.collections)
        # Not the other way round: renaming a bone renames its weights too.
        new = bones.new(name + "_new")
        new.head, new.tail = (0, 0, 0), (0, length, 0)
        new.matrix = place
        new.length = length
        new.parent, new.use_deform = parent, deform
        for child, was_joined in zip(children, joined):
            child.parent, child.use_connect = new, was_joined
        for group in groups:
            group.assign(new)
        bones.remove(old)
        new.name = name
    bpy.ops.object.mode_set(mode="OBJECT")
    for side in "LR":
        for upper, lower in (("ARM1", "ARM2"), ("ARM2", "ARM3")):
            upper, lower = f"GAME_{side}1_{upper}", f"GAME_{side}1_{lower}"
            if upper in rig.data.bones and lower in rig.data.bones:
                first = rig.data.bones[upper].children[0].name
                if first != lower:
                    sys.exit(f"{first} still comes before {lower} in the skeleton.")


def join_all(meshes, decals):
    """One mesh for the whole avatar, and one material where two would be the same."""
    seen = {}
    for decal in decals:
        look = json.dumps({k: v for k, v in decal.items()
                           if k not in ("name", "centre", "facing", "width", "bone", "depth")},
                          sort_keys=True)
        mesh = next(m for m in meshes if m.name == decal["name"])
        mat = seen.setdefault(look, mesh.material_slots[0].material)
        mesh.material_slots[0].material = mat
    for mesh in meshes:  # the game's second texture layout is not used
        layers = mesh.data.uv_layers
        for name in [layer.name for layer in layers][1:]:
            layers.remove(layers[name])
        layers[0].name = "UVMap"
    whole = join_piece("Body", sorted(meshes, key=lambda m: m.name != "body"))
    select_only(whole)
    bpy.ops.object.material_slot_remove_unused()
    limit_bones()
    for mat in list(bpy.data.materials):
        if not mat.users:
            bpy.data.materials.remove(mat)
    return whole


def clear_creases(data, spots, shift, near, rounds=40):
    """Even out the push further, only where it folds the surface sharply."""
    faces, sides = [[spots[i] for i in p.vertices] for p in data.polygons], {}
    for number, face in enumerate(faces):
        if any(shift[spot].length > 1e-5 for spot in face):
            for a, b in zip(face, face[1:] + face[:1]):
                sides.setdefault((min(a, b), max(a, b)), []).append(number)
    sides = {edge: pair for edge, pair in sides.items() if len(pair) == 2}
    used = {number for pair in sides.values() for number in pair}

    def bends(place):
        normals = {}
        for number in used:
            a, b, c = (place(spot) for spot in faces[number][:3])
            normals[number] = (b - a).cross(c - a)
        return {edge: normals[m].angle(normals[n], 0) for edge, (m, n) in sides.items()}

    before = bends(Vector)
    for _ in range(rounds):
        now = bends(lambda spot: Vector(spot) + shift[spot])
        sharp = {spot for edge, bend in now.items()
                 if bend > 1.05 and bend - before[edge] > 0.45 for spot in edge}
        if not sharp:
            break
        sharp |= {n for spot in sharp for n in near[spot]}
        shift.update({spot: (shift[spot] + sum((shift[n] for n in near[spot]), Vector())
                             / len(near[spot])) / 2 for spot in sharp})


def fill_scale(percent):
    """How much of the job's fill_out to use: none at 0, all of it at 45, more above."""
    if percent <= FILL_AS_WRITTEN:
        return percent / FILL_AS_WRITTEN
    return 1 + (percent - FILL_AS_WRITTEN) * FILL_STEP


def fill_mix(percent):
    """The slider stop below a setting, the one above, and how far between them it is."""
    above = next(i for i, stop in enumerate(FILL_STOPS) if stop >= percent and i)
    low, high = FILL_STOPS[above - 1], FILL_STOPS[above]
    return above - 1, above, (percent - low) / (high - low)


def read_shape():
    """The slider setting saved from shape_slider.html, 0 to 200."""
    if not SHAPE_FILE.is_file():
        return FILL_AS_WRITTEN
    try:
        percent = json.loads(SHAPE_FILE.read_text(encoding="utf-8-sig"))["fill"]
    except (ValueError, KeyError, TypeError):
        sys.exit(f"{SHAPE_FILE.name} does not hold a saved shape. Save it again from the slider page.")
    if isinstance(percent, bool) or not isinstance(percent, (int, float)) or not 0 <= percent <= FILL_STOPS[-1]:
        sys.exit(f"{SHAPE_FILE.name}: fill must be a number from 0 to {FILL_STOPS[-1]}.")
    print(f"Using your shape from {SHAPE_FILE.name}: {percent}%")
    return percent


def settle(spots, push, faces, skin, rounds=160):
    """Let a swollen shape come to rest, standing upright, and return the new push.

    Each point is drawn to its place in the shape, a little lower the further it
    stands out. Meanwhile the skin resists stretching, each side keeps its volume,
    and neither side crosses the middle or sinks into the body (skin, a BVHTree).
    """
    start = np.array(spots)
    goal = start + push
    out = np.linalg.norm(push, axis=1)
    if out.max() < 1e-5:
        return push
    free = np.clip(out / 0.012, 0, 1)[:, None]  # 0 where the swelling ends
    goal[:, 2] -= FILL_SAG * out ** 2
    side = np.sign(start[:, 0])
    gap = np.minimum(np.abs(start[:, 0]), 0.004)
    edges = np.unique(np.sort(np.concatenate((faces[:, :2], faces[:, 1:], faces[:, ::2])), 1), axis=0)
    a, b = edges.T
    rest = np.linalg.norm(goal[a] - goal[b], axis=1)
    links = np.maximum(np.bincount(np.concatenate((a, b)), minlength=len(start)), 1)[:, None]
    halves = [faces[(side[faces] == s).any(1)] for s in (-1, 1)]
    anchor = np.array([0, start[:, 1].max(), start[:, 2].mean()])

    def gather(where, values):
        return np.stack([np.bincount(where, values[:, k], len(start)) for k in range(3)], 1)

    def volume(place, half):
        x, y, z = (place[half[:, k]] - anchor for k in range(3))
        return (np.cross(x, y) * z).sum() / 6

    full = [volume(goal, half) for half in halves]
    now = goal.copy()
    for turn in range(rounds):
        now += 0.04 * (goal - now) * free
        along = now[b] - now[a]
        long = np.linalg.norm(along, axis=1)
        fix = along * (0.5 * (long - rest) / np.maximum(long, 1e-9))[:, None]
        now += 0.6 * (gather(a, fix) - gather(b, fix)) / links * free
        for half, wanted in zip(halves, full):
            x, y, z = (now[half[:, k]] for k in range(3))
            lean = np.cross(y - x, z - x) / 6
            slope = sum(gather(half[:, k], lean) for k in range(3)) * free
            now += slope * 0.5 * (wanted - volume(now, half)) / max((slope ** 2).sum(), 1e-12)
        now[:, 0] = np.where(np.abs(start[:, 0]) > 1e-4, side * np.maximum(side * now[:, 0], gap), now[:, 0])
        if turn % 20 == 19:
            for i in np.flatnonzero(out > 0.002):
                near, normal, _, _ = skin.find_nearest(Vector(now[i]), 0.02)
                if near is not None and (deep := (Vector(now[i]) - near).dot(normal)) < 0:
                    now[i] += np.array(normal) * -deep * free[i]
    return now - start


def fill_out(meshes, swell, percent):
    """Swell places on the body into rounded forms that blend into the skin around.

    Each form is egg-shaped around a centre inside the body. Points inside it move
    out towards its surface and keep a share of their relief; points beyond the
    blend stay as they are, and so do the texture, the bone weights and the arms.
    size is metres from the centre sideways, front to back, above and below; slope
    from 0 to 1 thins the top, for a longer line down from the collar.
    """
    centres, (wide, deep, above, below) = [Vector(c) for c in swell["centres"]], swell["size"]
    blend, relief, (back, front) = swell["blend"], swell["relief"], swell["fade_behind"]
    if min(swell["size"]) <= 0 or blend <= 0 or not 0 <= relief < 1 or back <= front:
        sys.exit("A fill_out entry needs size and blend above 0, relief from 0 to 1, "
                 "and fade_behind as back, front.")
    limbs = ("_ARM", "_HAND", "_TWIST", "_FING", "_THUMB")

    def in_reach(place):
        return place.y < back and any(
            Vector(((place.x - c.x) / wide, (place.y - c.y) / deep, (place.z - c.z)
                    / (above if place.z > c.z else below))).length < 1 + blend for c in centres)

    moved = 0
    for mesh in meshes:
        # The game's triangles are too large to look round once they are swollen.
        # The rule goes by position, so both sides of a texture seam split alike.
        work = bmesh.new()
        work.from_mesh(mesh.data)
        for _ in range(3):
            long = [e for e in work.edges if e.calc_length() > 0.014
                    and in_reach((e.verts[0].co + e.verts[1].co) / 2)]
            if not long:
                break
            bmesh.ops.subdivide_edges(work, edges=long, cuts=1)
            bmesh.ops.triangulate(work, faces=[f for f in work.faces if len(f.verts) > 3])
        work.to_mesh(mesh.data)
        work.free()
        groups = {g.index for g in mesh.vertex_groups if any(k in g.name for k in limbs)}
        spots, shift = [tuple(round(c, 5) for c in v.co) for v in mesh.data.vertices], {}
        for v in mesh.data.vertices:
            place = v.co.copy()
            if spots[v.index] in shift:
                continue  # the other side of a texture seam
            shift[spots[v.index]] = Vector()
            held = min(1, sum(g.weight for g in v.groups if g.group in groups))
            fade = min(1, max(0, (back - place.y) / (back - front)))
            amount = fade * fade * (3 - 2 * fade) * (1 - held)
            if "sides" in swell:
                inner, outer = swell["sides"]
                fade = min(1, max(0, (outer - abs(place.x)) / (outer - inner)))
                amount *= fade * fade * (3 - 2 * fade)
            if not amount:
                continue
            for centre in centres:
                off = place - centre
                far = Vector((off.x / wide, off.y / deep,
                              off.z / (above if off.z > 0 else below))).length
                inside = 1 - far  # 0 on the surface of the egg
                if inside <= -blend or far < 0.05:
                    continue
                grow = inside if inside > blend else (inside + blend) ** 2 / (4 * blend)
                height = min(1, max(0, off.z / above))
                push = off * (grow * (1 - relief) / far * amount * (1 - swell["slope"] * height))
                # The further it stands out, the lower it hangs, over a fold that stays put.
                push.z -= swell.get("droop", 0) * amount * max(0, 1 - far * far) ** 0.5 * min(
                    1, max(0, inside + blend))
                shift[spots[v.index]] = shift[spots[v.index]] + push
        # Even out the push between neighbours, so no crease is left at the edges.
        near = {}
        for edge in mesh.data.edges:
            a, b = (spots[i] for i in edge.vertices)
            if a != b:
                near.setdefault(a, set()).add(b)
                near.setdefault(b, set()).add(a)
        for _ in range(swell.get("soften", 0)):
            shift = {spot: (push + sum((shift[n] for n in near[spot]), Vector()) / len(near[spot])) / 2
                     if spot in near else push for spot, push in shift.items()}
        if swell.get("soften"):
            clear_creases(mesh.data, spots, shift, near)
        # The shape at rest for each slider stop. Kept until saving, for the slider page.
        place = list(shift)
        number = {spot: i for i, spot in enumerate(place)}
        faces = np.array([[number[spots[i]] for i in p.vertices] for p in mesh.data.polygons])
        full = np.array([shift[spot][:] for spot in place])
        moves = np.linalg.norm(full, axis=1) > 1e-5
        faces = faces[moves[faces].any(1)]
        skin = BVHTree.FromPolygons([v.co for v in mesh.data.vertices],
                                    [tuple(p.vertices) for p in mesh.data.polygons])
        used = np.unique(faces)  # settle only what moves, and the rim around it
        inside = np.full(len(place), -1)
        inside[used] = np.arange(len(used))
        rests = []
        for stop in FILL_STOPS:
            push = full * fill_scale(stop)
            if len(used):
                push[used] = settle([place[i] for i in used], push[used], inside[faces], skin)
            rests.append(push)
        rows = np.array([number[spot] for spot in spots])
        for stop, push in zip(FILL_STOPS, rests):
            name = f"{PUSH}{stop}"
            kept = mesh.data.attributes.get(name) or mesh.data.attributes.new(name, "FLOAT_VECTOR", "POINT")
            before = np.empty(len(rows) * 3, np.float32)
            kept.data.foreach_get("vector", before)
            kept.data.foreach_set("vector", before + push[rows].astype(np.float32).ravel())
        low, high, share = fill_mix(percent)
        push = (rests[low] * (1 - share) + rests[high] * share)[rows]
        for v in mesh.data.vertices:
            v.co += Vector(push[v.index])
        moved += int(moves[rows].sum())
    if not moved:
        sys.exit("A fill_out entry does not touch the body.")
    print(f"Points moved: {moved}")


def smooth_shading(mesh, limit=60):
    """The export has no usable normals, so rebuild them from the shape.

    Vertices are split along texture seams, so corners are matched by position.
    Faces that meet at more than `limit` degrees keep a hard edge.
    """
    data = mesh.data
    corners = np.empty(len(data.loops), np.int32)
    data.loops.foreach_get("vertex_index", corners)
    if len(corners) != 3 * len(data.polygons):
        sys.exit(f"{mesh.name}: expected triangles only.")
    points = np.empty(len(data.vertices) * 3, np.float32)
    data.vertices.foreach_get("co", points)
    points = points.reshape(-1, 3)
    tri = points[corners].reshape(-1, 3, 3)
    flat = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    unit = flat / np.maximum(np.linalg.norm(flat, axis=1, keepdims=True), 1e-20)
    face = np.arange(len(corners)) // 3

    _, group = np.unique(np.round(points * 1e5).astype(np.int64), axis=0, return_inverse=True)
    group = group.reshape(-1)[corners]
    order = np.argsort(group, kind="stable")
    count = np.bincount(group)
    start = np.concatenate(([0], np.cumsum(count)[:-1]))
    normals = np.zeros((len(corners), 3))
    for step in range(count.max()):  # compare each corner with every neighbour
        here = np.flatnonzero(count[group] > step)
        other = face[order[start[group[here]] + step]]
        near = (unit[face[here]] * unit[other]).sum(1) > np.cos(np.radians(limit))
        normals[here[near]] += flat[other[near]]
    size = np.linalg.norm(normals, axis=1, keepdims=True)
    normals = np.where(size > 1e-20, normals / np.maximum(size, 1e-20), unit[face])

    data.polygons.foreach_set("use_smooth", np.ones(len(data.polygons), bool))
    if hasattr(data, "use_auto_smooth"):  # Blender 4.0 and older
        data.use_auto_smooth = True
    data.normals_split_custom_set(normals.tolist())


# --- Colours ---------------------------------------------------------------
# Warframe stores no finished colour image. Four material layers (called Black,
# Red, Green, Blue) are stacked by the R, G, B, A channels of a mask, each one
# covering the last, and each is tinted by TintColor0 to TintColor3.
# Tiling pack maps hold metalness, brightness (0.5 = neutral) and roughness.
# The part's own pack map holds scratches, grime, ambient occlusion, curvature.
LAYERS = ("Black", "Red", "Green", "Blue")
NEUTRAL = 0.5


# In-game colour slot -> material value, checked against in-game screenshots.
# Energy colours only show on glass, such as the Naimore leg plates.
COLOUR_SLOTS = {
    "primary": "TintColor0", "secondary": "TintColor1",
    "tertiary": "TintColor2", "accents": "TintColor3",
    "emissive_1": "EmissiveTintColorLo", "emissive_2": "EmissiveTintColorHi",
    "energy_1": None, "energy_2": None,
}
# The game keeps separate colours for these three groups.
COLOUR_SETS = ("main", "attachments", "syandana")
SHAPE_FILE = Path(__file__).resolve().with_name("my_shape.json")
SLIDER_TEMPLATE = Path(__file__).resolve().with_name("shape_slider_template.html")
FILL_AS_WRITTEN = 45  # the slider setting that gives the job's fill_out exactly
FILL_STEP = 0.3 / 55  # what each step past that adds, so 100 gives 1.3 times and 200 1.85 times
FILL_STOPS = (0, 45, 100, 150, 200)  # settled one by one; settings between them are blends
FILL_SAG = 1.0  # how much lower a point rests: this times the square of how far it stands out, metres
PUSH = "fill_push"  # how far fill_out moves each point; the stop follows the name
COLOUR_FILE = Path(__file__).resolve().with_name("my_colours.json")
PICKER_TEMPLATE = Path(__file__).resolve().with_name("colour_picker_template.html")


def read_colours(path):
    if not path.is_file():
        sys.exit(f"Color file not found: {path}")
    try:
        return check_colours(json.loads(path.read_text(encoding="utf-8-sig")), path.name)
    except ValueError as error:
        sys.exit(f"{path.name} is not valid JSON: {error}")


def check_colours(chosen, source):
    """Colours as {set: {slot: "#RRGGBB"}}."""
    if not isinstance(chosen, dict):
        sys.exit(f"{source}: colors must be groups of slots.")
    for group, slots in chosen.items():
        if group not in COLOUR_SETS or not isinstance(slots, dict):
            sys.exit(f"{source}: unknown color group '{group}'. Use {', '.join(COLOUR_SETS)}.")
        for slot, code in slots.items():
            if slot == "nebula":  # the areas filled with a nebula
                if not isinstance(code, list) or any(area not in nebula.AREAS for area in code):
                    sys.exit(f"{source}: 'nebula' must be a list of {', '.join(nebula.AREAS)}.")
                continue
            if slot not in COLOUR_SLOTS:
                sys.exit(f"{source}: unknown color '{slot}'. Use {', '.join(COLOUR_SLOTS)}.")
            if code == "none" and slot.startswith("energy"):
                continue  # the game's "no color" for energy: the glow is gone
            if not re.fullmatch(r"#[0-9a-fA-F]{6}", str(code)):
                sys.exit(f"{source}: '{slot}' must look like #1A2B3C.")
    return chosen


def tint_values(slots):
    """Chosen colours as the linear values a material stores."""
    result = {}
    for slot, code in slots.items():
        if COLOUR_SLOTS.get(slot):
            srgb = [0 if code == "none" else int(code[i:i + 2], 16) / 255 for i in (1, 3, 5)]
            result[COLOUR_SLOTS[slot]] = [
                c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in srgb]
    return result


def colour_set(path):
    """Which of the game's colour sets a material belongs to, from its folder."""
    where = path.as_posix().lower()
    if "/lotus/characters/tenno/" in where and "/accessory/" not in where:
        return "main"
    return "syandana" if re.search("scarf|scarves|syandana|cape", where) else "attachments"


def read_material(path):
    values, textures = {}, {}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        key, eq, value = line.partition(" = ")
        if not eq:
            continue
        if key.startswith("TX:"):
            textures[key[3:]] = value.strip()
        elif key.startswith("PS:"):
            values[key[3:]] = [float(n) for n in re.findall(r"-?[\d.]+(?:e-?\d+)?", value)]
        else:
            values[key] = value.strip()
    return values, textures


def find_texture(root, game_path):
    path = root / game_path.strip("/")
    for candidate in (path, path.with_name(path.name + ".png")):
        if candidate.is_file():
            return candidate
    return None


class StandIn:
    """Takes the place of a picture that was not exported: one flat, harmless value."""

    def __init__(self, key, values):
        def fixed(name, otherwise):
            return float(values[name][0]) if values.get(name) else otherwise
        layer = key.endswith("PackMap") and key[:-len("PackMap")] in LAYERS
        if key.endswith("NormalMap"):
            rgba = (0.5, 0.5, 1, 1)
        elif key.endswith("PackMap"):  # metal, brightness, roughness; then where the first color goes
            rgba = (0 if layer else fixed("Metalness", 0), NEUTRAL, fixed("Roughness", 0.5), 1)
        elif key in ("TintMask", "CharacterTintMask", "DetailMask", "MaterialMask"):
            rgba = (1, 0, 0, 0)
        elif key == "DetailsAoMap":
            rgba = (0, 0, 1, 1)
        elif key == "EmissiveMap":
            rgba = (0, 0, 0, 1)
        else:
            rgba = (1, 1, 1, 1)
        self.pixels = np.zeros((4, 4, 4), np.float32) + np.array(rgba, np.float32)
        if key in ("PackMap", "MacroPackMap"):  # alpha holds four masks as quarters; fill the first
            self.pixels[..., 3] = 0
            self.pixels[:2, :2, 3] = 1


def load_pixels(path):
    """Image as rows from the top, RGBA, raw stored values from 0 to 1."""
    if isinstance(path, StandIn):
        return path.pixels
    image = bpy.data.images.load(str(path))
    image.colorspace_settings.name = "Non-Color"
    image.alpha_mode = "CHANNEL_PACKED"
    width, height = image.size
    if not width or not height:
        sys.exit(f"Could not read texture {path}")
    data = np.empty(width * height * 4, dtype=np.float32)
    image.pixels.foreach_get(data)
    bpy.data.images.remove(image)
    return data.reshape(height, width, 4)[::-1]


def tile(pixels, scale_u, scale_v, size):
    """Repeat a texture over a size x size image, averaging when it shrinks."""
    height, width = pixels.shape[:2]
    while (width * scale_u >= 2 * size and height * scale_v >= 2 * size
           and width % 2 == 0 and height % 2 == 0):
        pixels = (pixels[::2, ::2] + pixels[1::2, ::2]
                  + pixels[::2, 1::2] + pixels[1::2, 1::2]) / 4
        height, width = pixels.shape[:2]
    at = (np.arange(size) + 0.5) / size
    x, y = at * scale_u * width - 0.5, at * scale_v * height - 0.5
    x0, y0 = np.floor(x).astype(int), np.floor(y).astype(int)
    fx = (x - x0).astype(np.float32)[None, :, None]
    fy = (y - y0).astype(np.float32)[:, None, None]
    top = pixels[y0 % height][:, x0 % width] * (1 - fx) + pixels[y0 % height][:, (x0 + 1) % width] * fx
    low = pixels[(y0 + 1) % height][:, x0 % width] * (1 - fx) + pixels[(y0 + 1) % height][:, (x0 + 1) % width] * fx
    return top * (1 - fy) + low * fy


def to_srgb(linear):
    linear = np.clip(linear, 0, 1)
    return np.where(linear <= 0.0031308, linear * 12.92,
                    1.055 * linear ** (1 / 2.4) - 0.055)


def png_bytes(pixels):
    data = (np.clip(pixels, 0, 1) * 255 + 0.5).astype(np.uint8)
    height, width, channels = data.shape
    rows = np.zeros((height, width * channels + 1), dtype=np.uint8)
    rows[:, 1:] = data.reshape(height, -1)

    def chunk(kind, body):
        return (struct.pack(">I", len(body)) + kind + body
                + struct.pack(">I", zlib.crc32(kind + body)))

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8,
                                     {3: 2, 4: 6}[channels], 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(rows.tobytes(), 6))
        + chunk(b"IEND", b""))


def resize(pixels, size):
    return pixels if pixels.shape[:2] == (size, size) else tile(pixels, 1, 1, size)


def export_root(path):
    """The folder that holds the exported Lotus folder."""
    root = next((p.parent for p in path.parents if p.name == "Lotus"), None)
    if root is None:
        sys.exit(f"{path} is not inside an exported Lotus folder.")
    return root


def load_maps(name, root, textures, keys, values={}):
    """The material's pictures by name. A missing one gets a flat stand-in and a warning."""
    files = {}
    for key in keys:
        files[key] = find_texture(root, textures[key]) if key in textures else None
        if files[key] is None:
            print(f"MISSING PICTURE: {name} | {key}", flush=True)
            files[key] = StandIn(key, values)
    return files


def bake_textures(path, out, chosen, group, plain=False):
    """Flatten one Warframe material to ordinary PBR textures."""
    name = path.stem
    values, textures = read_material(path)
    stock = dict(values)
    values.update(tint_values(chosen.get(group, {})))
    root = export_root(path)
    if plain:  # something this kind of material needs is not there
        values.setdefault("DiffuseColor", [0.5, 0.5, 0.5, 1])
        look = bake_plain(root, values, textures)
    elif values.get("LAYERS") == "X4" and "CharacterTintMask" in textures:
        look = bake_layers(name, root, values, textures)
    elif values.get("Shader2", "").endswith("GlassDeferred.hlsl"):
        look = bake_glass(name, root, values, textures, chosen.get(group, {}))
    elif "PackMap" in textures and values.get("DETAILING") == "TINT_MASK_PACK_MAP":
        look = bake_packed(name, root, values, textures, "PackMap")
    elif ({"PackMap", "TintMask"} <= textures.keys() and values.get("DETAILING") == "TINT_MASK"
          and values.get("PACKMAP") == "PACK_MAP" and values.get("DIFFUSE_MAP") != "1"):
        look = bake_packed(name, root, values, textures, "PackMap", "TintMask")
    elif is_glow(values):
        look = bake_glow(name, root, values, textures, chosen.get(group, {}))
    elif "MacroPackMap" in textures:
        look = bake_packed(name, root, values, textures, "MacroPackMap", full_mask(root, values, textures))
    elif values.get("Shader0", "").endswith("/Emissive.hlsl") and "DiffuseMap" in textures:
        look = bake_picture(name, root, values, textures)
    else:
        look = bake_plain(root, values, textures)
    sky = nebula.find(sys.modules[__name__], name, root, values, textures, chosen.get(group, {}))
    if sky:
        nebula.dress(sys.modules[__name__], sky, look)
    colour, alpha, share, bright, grime = (
        look[k] for k in ("colour", "alpha", "share", "bright", "grime"))
    xy, occlusion, metal, rough, glow = (
        look[k] for k in ("xy", "occlusion", "metal", "rough", "glow"))
    lit = "EmissiveMap" in textures and values.get("EMISSIVE_MAP") == "1"
    z = np.sqrt(1 - (xy ** 2).sum(-1, keepdims=True))

    # The same ingredients, not yet tinted, for the live view in the picker.
    limit = 1024 if group == "main" else 512
    maps = [shrink(m, limit) for m in (
        share[..., :3],
        np.concatenate((share[..., 3:], bright, grime), -1),
        np.concatenate((xy / 2 + 0.5, occlusion if alpha is None else alpha), -1),
        np.concatenate((metal, rough, glow), -1))]
    picker = {
        "maps": [base64.b64encode(png_bytes(m)).decode() for m in maps],
        "set": group,
        "slots": look["slots"],
        "fade": alpha is not None,
        "cut_out": alpha is not None and look.get("cut_out", False),
        "defaults": {slot: stock.get(key, [0, 0, 0])[:3]
                     for slot, key in COLOUR_SLOTS.items() if key} | look["defaults"],
        "dirt": [values.get("GrimeTintColor" + layer, [0, 0, 0, 0]) for layer in LAYERS],
        "base": look["base"],
        "glow": values["EmissiveMapAtten"][0] if lit else look.get("strength", 0),
    }
    if look.get("fixed"):
        picker["fixed"] = True
    if look.get("glow_piece"):
        picker["glow_piece"] = True

    images = {
        "BaseColor": to_srgb(colour) if alpha is None
        else np.concatenate((to_srgb(colour), alpha), -1),
        "Normal": np.concatenate((xy, z), -1) / 2 + 0.5,
        # Unity Standard layout: metalness in red, smoothness in alpha.
        "MetallicSmoothness": np.concatenate((metal, metal, metal, 1 - rough), -1),
        "Occlusion": occlusion.repeat(3, -1),
    }
    if lit:
        # Red marks what glows. Green is a pattern the game scrolls over it,
        # which a still image cannot show.
        low = np.array(values["EmissiveTintColorLo"][:3], np.float32)
        high = np.array(values["EmissiveTintColorHi"][:3], np.float32)
        images["Emission"] = to_srgb((low + (high - low) * glow) * glow)
    elif "strength" in look:
        images["Emission"] = to_srgb(look["light"] if "light" in look else np.array(look["base"], np.float32) * glow)
    if sky:
        nebula.finish(sys.modules[__name__], sky, look, images, picker, picker["glow"] or 1, out)
        picker["glow"] = picker["glow"] or 1
    elif out is not None and nebula.pour(sys.modules[__name__], name, root, look, chosen.get(group, {}), images, picker["glow"] or 1, out):
        picker["glow"] = picker["glow"] or 1
    return write_images(name, out, images), picker["glow"], picker


def write_images(name, out, images):
    """Save the textures; with no folder (picker only) nothing is written."""
    if out is None:
        return {}
    out.mkdir(parents=True, exist_ok=True)
    paths = {}
    for kind, pixels in images.items():
        paths[kind] = out / f"{name}_{kind}.png"
        paths[kind].write_bytes(png_bytes(pixels))
    print(f"Colors built for {name}: {', '.join(images)}")
    return paths


def surface_bumps(normal, bumps=0):
    """X and Y of the normals; Z is rebuilt after adding the fine detail."""
    xy = normal[..., :2] * 2 - 1 + bumps
    xy /= np.maximum(1, np.linalg.norm(xy, axis=-1, keepdims=True) / 0.98)
    xy[..., 1] *= -1  # the game's green points down; Blender and Unity want up
    return xy


def base_colour(values):
    """The colour of places no tint covers. Some are brighter than white."""
    base = values.get("BaseTintColor", values["DiffuseColor"])[:3]
    return [c / max(1, *base) for c in base]


def bake_layers(name, root, values, textures):
    """The four-layer material used by Warframes and most armour."""
    keys = ["CharacterTintMask", "DetailsAoMap", "NormalMap"]
    keys += [layer + kind for layer in LAYERS for kind in ("PackMap", "NormalMap")]
    if values.get("MATERIAL_MASK", "").startswith("MATERIAL_MASK"):
        keys.append("MaterialMask")
    if values.get("EMISSIVE_MAP") == "1":
        keys.append("EmissiveMap")
    files = load_maps(name, root, textures, keys, values)
    normal = load_pixels(files["NormalMap"])
    size = max(64, *normal.shape[:2])
    normal = resize(normal, size)
    tint_mask = resize(load_pixels(files["CharacterTintMask"]), size)
    # Without its own mask, a material puts each layer where its tint goes.
    mask = resize(load_pixels(files["MaterialMask"]), size) if "MaterialMask" in files else tint_mask
    # The three-channel kinds have no fourth layer; their alpha is just filled in.
    if values.get("TINT_PACK", "").endswith("_RGB"):
        tint_mask[..., 3] = 0
    if values.get("MATERIAL_MASK", "").endswith("_RGB"):
        mask[..., 3] = 0
    details = resize(load_pixels(files["DetailsAoMap"]), size)
    grime = details[..., 1:2]
    scales = values["UvScale01"] + values["UvScale23"]
    strengths = values["LayerNormalStrength"]

    shape = (size, size, 1)
    base = base_colour(values)
    colour = (np.ones((size, size, 3), np.float32) * base).astype(np.float32)
    bright = np.full(shape, NEUTRAL, np.float32)
    metal = np.full(shape, values["UntintableMetalness"][0], np.float32)
    rough = np.full(shape, values["Roughness"][0], np.float32)
    bumps = np.zeros((size, size, 2), np.float32)
    share = np.zeros((size, size, 4), np.float32)  # how much each tint shows
    for i, layer in enumerate(LAYERS):
        on, tinted = mask[..., i:i + 1], tint_mask[..., i:i + 1]
        scale = scales[i * 2:i * 2 + 2]
        pack = tile(load_pixels(files[layer + "PackMap"]), *scale, size)
        bump = tile(load_pixels(files[layer + "NormalMap"]), *scale, size)[..., :2]
        dirt = values["GrimeTintColor" + layer]
        amount = grime * dirt[3]
        tint = np.array(values[f"TintColor{i}"][:3], np.float32)
        tint = tint * (1 - amount) + np.array(dirt[:3], np.float32) * amount
        colour += (tint - colour) * tinted
        share *= 1 - tinted
        share[..., i:i + 1] += tinted
        bright += (pack[..., 1:2] - bright) * on
        metal += (pack[..., 0:1] - metal) * on
        layer_rough = pack[..., 2:3]
        layer_rough = layer_rough + (values["GrimeRoughness" + layer][0] - layer_rough) * amount
        rough += (layer_rough - rough) * on
        bump = (bump - bump.mean((0, 1))) * 2 * strengths[i]
        bumps += (bump - bumps) * on
    colour = colour * bright / NEUTRAL

    return {
        "colour": colour, "alpha": None, "share": share, "bright": bright, "grime": grime,
        "xy": surface_bumps(normal, bumps),
        "occlusion": details[..., 2:3] if values.get("AO_FROM_DETAILS_BLUE", "1") == "1"
        else np.ones(shape, np.float32),
        "metal": metal, "rough": rough,
        "glow": resize(load_pixels(files["EmissiveMap"]), size)[..., :1]
        if "EmissiveMap" in files else np.zeros(shape, np.float32),
        "base": base, "slots": {}, "defaults": {},
    }


def full_mask(root, values, textures):
    """Which texture holds a MacroPackMap material's tint masks at full size, if one is exported.

    The pack map's own alpha has the same masks at half size.
    """
    for key, used in (("TintMask", values.get("USE_TINT_MASK") == "1"),
                      ("DetailMask", values.get("DETAIL_MASK") == "DETAIL_MASK_RGBA")):
        file = find_texture(root, textures[key]) if used and key in textures else None
        if file is None:
            continue
        mask = load_pixels(file)
        # Some come out of the game with the first mask repeated in red, green and blue. The second
        # and third are lost there, so the pack map has to do.
        if mask[..., 0].any() and (np.abs(mask[..., :3] - mask[..., :1]) < 0.05).all():
            print(f"{file.name} has only one mask in three channels; using the pack map's masks instead")
            continue
        return key
    return None


def cut_out(root, values, textures, size):
    """Holes cut into flat pieces, such as the gaps between medallions, or None."""
    if values.get("AlphaTest") != "1" or values.get("OPACITY") != "1" or "DiffuseMap" not in textures:
        return None
    file = find_texture(root, textures["DiffuseMap"])
    alpha = resize(load_pixels(file), size)[..., 3:] if file else None
    return alpha if alpha is not None and alpha.min() < float(values.get("AlphaTestValue", 0.5)) else None


def bake_packed(name, root, values, textures, pack_key, mask_key=None):
    """The simpler material on some accessories: one pack map holds it all.

    Red, green and blue are metalness, brightness and roughness. Alpha holds the
    four tint masks side by side, as quarters of the image, unless the material
    keeps them in a texture of their own, one mask to a channel.
    """
    keys = [pack_key, "NormalMap"] + ([mask_key] if mask_key else [])
    if values.get("EMISSIVE_MAP") == "1":
        keys.append("EmissiveMap")
    files = load_maps(name, root, textures, keys, values)
    normal = load_pixels(files["NormalMap"])
    pack = load_pixels(files[pack_key])
    size = max(64, *normal.shape[:2], *pack.shape[:2]) if isinstance(files["NormalMap"], StandIn) else max(normal.shape[:2])
    normal = resize(normal, size)
    if mask_key:
        mask = load_pixels(files[mask_key])
        if mask[..., 3].min() == 1:  # no alpha channel, so no fourth mask
            mask[..., 3] = 0
        masks = [mask[..., i:i + 1] for i in range(4)]
    else:
        high, wide = pack.shape[0] // 2, pack.shape[1] // 2
        masks = [pack[y:y + high, x:x + wide, 3:] for y in (0, high) for x in (0, wide)]
    pack = resize(pack, size)
    shape = (size, size, 1)
    base = base_colour(values)
    colour = (np.ones((size, size, 3), np.float32) * base).astype(np.float32)
    share = np.zeros((size, size, 4), np.float32)
    for i, mask in enumerate(masks):
        on = resize(mask, size)
        colour += (np.array(values[f"TintColor{i}"][:3], np.float32) - colour) * on
        share *= 1 - on
        share[..., i:i + 1] += on
    glow = np.zeros(shape, np.float32)
    if "EmissiveMap" in files:
        glow = resize(load_pixels(files["EmissiveMap"]), size)
        # A masked glow has clouds in green and stars in blue; keep one still of them.
        glow = (glow[..., :1] * np.clip(glow[..., 1:2] + glow[..., 2:3], 0, 1)
                if values.get("EMISSIVE_MASK") == "1" else glow[..., :1])
    # In the other pack layout green is not brightness, so leave the tints as they are.
    bright = pack[..., 1:2] if pack_key == "PackMap" else np.full(shape, NEUTRAL, np.float32)
    if (pack_key == "MacroPackMap" and values.get("DIFFUSE_MAP") == values.get("UNDO_TINT_FOR_PACKING") == "1"
            and values.get("UNIQUE_TEXTURE") == "PARALLAX_ENERGY"):  # others may need this too; not checked
        bright = drawing(resize(pack[..., 1:2], size), share)
    return {
        "colour": colour * bright / NEUTRAL, "alpha": cut_out(root, values, textures, size), "cut_out": True,
        "share": share, "bright": bright,
        "grime": np.zeros(shape, np.float32), "xy": surface_bumps(normal),
        "occlusion": np.ones(shape, np.float32),
        "metal": pack[..., :1], "rough": pack[..., 2:3],
        "glow": glow, "base": base, "slots": {}, "defaults": {},
    }


def drawing(grey, share):
    """Fine lines drawn on the surface, from a picture that also holds how light each layer was painted."""
    parts = np.concatenate((share, np.clip(1 - share.sum(-1, keepdims=True), 0, 1)), -1)
    level = np.zeros_like(grey)
    for i in range(parts.shape[-1]):
        part = parts[..., i:i + 1]
        inside = grey[part > 0.9]
        level += part * (float(np.median(inside)) if inside.size else 1)
    return np.clip(grey / np.maximum(level, 0.05), 0, 1.5) * NEUTRAL


def bake_glass(name, root, values, textures, slots):
    """See-through crystal, in the color its material names; the energy color when it names none."""
    slot = "emissive_1" if values.get("CUSTOM_COLOR") == "CUSTOM_EMISSIVE" else "energy_1"
    files = load_maps(name, root, textures, ["PackMap", "NormalMap"], values)
    normal = load_pixels(files["NormalMap"])
    size = max(64, *normal.shape[:2])
    normal = resize(normal, size)
    veins = resize(load_pixels(files["PackMap"]), size)[..., 2:3]
    shape = (size, size, 1)
    tint = values["TintColor"][:3]
    if slots.get(slot) == "none":
        tint = [0.18, 0.18, 0.2]  # no energy color: plain glass
    elif slot in slots:
        tint = tint_values({"primary": slots[slot]})["TintColor0"]
    share = np.zeros((size, size, 4), np.float32)
    share[..., 0] = 1
    # How clear it looks was matched to an in-game screenshot by eye.
    alpha = values["AlphaAtten"][0] * (0.35 + 0.5 * veins)
    bright = NEUTRAL * (0.6 + 0.4 * veins)
    zero = np.zeros(shape, np.float32)
    return {
        "colour": np.array(tint, np.float32) * bright / NEUTRAL, "alpha": alpha,
        "share": share, "bright": bright, "grime": zero, "xy": surface_bumps(normal),
        "occlusion": zero + 1, "metal": zero, "rough": zero + 0.15, "glow": zero,
        "base": tint, "slots": {"primary": slot},
        "defaults": {"primary": values["TintColor"][:3]},
    }


def from_srgb(pixels):
    return np.where(pixels <= 0.04045, pixels / 12.92, ((pixels + 0.055) / 1.055) ** 2.4)


def own_colours(colour):
    """What the picker needs to show a picture in its own colours, which no slot changes."""
    return {
        "share": np.concatenate((colour, np.zeros_like(colour[..., :1])), -1),
        "bright": np.zeros_like(colour[..., :1]) + NEUTRAL, "base": [0, 0, 0],
        "slots": {s: None for s in COLOUR_SLOTS},
        "defaults": {"primary": [1, 0, 0], "secondary": [0, 1, 0], "tertiary": [0, 0, 1],
                     **{s: [0, 0, 0] for s in ("accents", "emissive_1", "emissive_2")}},
    }


def bake_picture(name, root, values, textures):
    """A glowing picture in its own colours, such as an emblem's hologram."""
    picture = load_pixels(load_maps(name, root, textures, ["DiffuseMap"])["DiffuseMap"])
    size = min(1024, max(picture.shape[:2]))
    picture = resize(picture, size)
    colour = np.clip(from_srgb(picture[..., :3]) * np.array(values.get("TintColor", [1, 1, 1])[:3], np.float32), 0, 1)
    alpha = picture[..., 3:]
    if alpha.min() > 0.95:  # no shape of its own: black is what can't be seen
        alpha = picture[..., :3].max(-1, keepdims=True)
    zero = np.zeros((size, size, 1), np.float32)
    return {
        "colour": colour, "alpha": None if values.get("Blend", "BLEND_OPAQUE") == "BLEND_OPAQUE" else alpha,
        "grime": zero, "xy": np.zeros((size, size, 2), np.float32), "occlusion": zero + 1,
        "metal": zero, "rough": zero + 0.5, "glow": zero, "strength": 1, "light": colour, **own_colours(colour),
    }


def bake_plain(root, values, textures):
    """A kind of material this script doesn't know: its own picture, or its one color, unchanged."""
    values["EMISSIVE_MAP"] = "0"  # how it glows is not known either
    picture = find_texture(root, textures["DiffuseMap"]) if "DiffuseMap" in textures else None
    bumps = [find_texture(root, textures[k]) for k in ("MacroNormalMap", "NormalMap") if k in textures]
    normal = load_pixels(next(filter(None, bumps))) if any(bumps) else None
    colour = load_pixels(picture)[..., :3] if picture else None
    size = min(1024, max([4] + [max(m.shape[:2]) for m in (normal, colour) if m is not None]))
    if colour is None:
        tint = next((values[k][:3] for k in ("TintColor", "TintColor0", "DiffuseColor") if len(values.get(k, ())) >= 3), [0.2] * 3)
        colour = np.zeros((size, size, 3), np.float32) + np.array([c / max(1, *tint) for c in tint], np.float32)
    else:
        colour = resize(colour, size)
        colour = from_srgb(colour)
    zero = np.zeros((size, size, 1), np.float32)
    return {
        "colour": colour, "alpha": None, "grime": zero, "xy": np.zeros((size, size, 2), np.float32) if normal is None else surface_bumps(resize(normal, size)),
        "occlusion": zero + 1, "metal": zero, "rough": zero + 0.5, "glow": zero,
        "fixed": True, **own_colours(colour),
    }


def is_glow(values):
    """Pieces that are nothing but glow, such as a hook or lines of light."""
    return values.get("Shader0", "").endswith(("WeaponEnergy.hlsl", "CombinerFXFill.hlsl", "AlchemistVial.hlsl"))


def bake_glow(name, root, values, textures, slots):
    """Light in the energy color. A picture of a shape on black cuts that shape out."""
    picture = load_pixels(load_maps(name, root, textures, ["DiffuseMap"])["DiffuseMap"])[..., :3].max(-1, keepdims=True)
    size = min(1024, max(picture.shape[:2]))
    scales = [float(n) for n in re.findall(r"-?[\d.]+(?:e-?\d+)?", values.get("VS:uvScales", ""))] or [1, 1]
    light = tile(picture, *scales[:2], size)
    light = np.clip(light / max(float(np.percentile(light[light > 0.05], 95)) if (light > 0.05).any() else 1, 0.05), 0, 1)
    # A cloudy picture has no shape to cut out; it is a pattern on a solid surface.
    solid = values.get("Blend", "BLEND_OPAQUE") == "BLEND_OPAQUE" or (light < 0.06).mean() < 0.5
    tint = values["TintColor"][:3]
    if "energy_1" in slots:
        tint = tint_values({"primary": slots["energy_1"]})["TintColor0"]
    tint = [c / max(1, *tint) for c in tint]
    zero = np.zeros((size, size, 1), np.float32)
    share = np.zeros((size, size, 4), np.float32)
    share[..., 0] = 1
    bright = zero + NEUTRAL * 0.3
    return {
        "colour": np.array(tint, np.float32) * bright / NEUTRAL, "alpha": None if solid else light,
        "share": share, "bright": bright, "grime": zero, "xy": np.zeros((size, size, 2), np.float32),
        "occlusion": zero + 1, "metal": zero, "rough": zero + 0.5,
        "glow": 0.4 + 0.6 * light if solid else zero + 1, "strength": 1, "glow_piece": True,
        "base": tint, "slots": {"primary": "energy_1", "emissive_1": "energy_1", "emissive_2": "energy_1"},
        "defaults": {s: values["TintColor"][:3] for s in ("primary", "emissive_1", "emissive_2")},
    }


def drop_unlit(meshes, picked, chosen):
    """With no energy color, pieces that are nothing but glow are not there at all."""
    gone = {mat for mat, picker in picked.items()
            if picker.get("glow_piece") and chosen.get(picker["set"], {}).get("energy_1") == "none"}
    for mesh in list(meshes):
        numbers = {i for i, slot in enumerate(mesh.material_slots) if slot.material in gone}
        if not numbers:
            continue
        work = bmesh.new()
        work.from_mesh(mesh.data)
        bmesh.ops.delete(work, geom=[f for f in work.faces if f.material_index in numbers], context="FACES")
        work.to_mesh(mesh.data)
        work.free()
        if not mesh.data.polygons:
            meshes.remove(mesh)
            bpy.data.objects.remove(mesh)
            continue
        for index in sorted(numbers, reverse=True):
            mesh.data.materials.pop(index=index)
    for mat in gone:
        del picked[mat]


def show_both_sides(mesh):
    """Give a flat glowing piece a back, because Unity draws only the front of a face."""
    work = bmesh.new()
    work.from_mesh(mesh.data)
    copy = bmesh.ops.duplicate(work, geom=[*work.verts, *work.edges, *work.faces])["geom"]
    bmesh.ops.reverse_faces(work, faces=[g for g in copy if isinstance(g, bmesh.types.BMFace)])
    work.to_mesh(mesh.data)
    work.free()


# --- Sigils and badges ----------------------------------------------------
def linear(code):
    return np.array(tint_values({"primary": code})["TintColor0"], np.float32)


def bake_decal(decal, root, out):
    """A flat picture in one or two colours, see-through around its shape."""
    file = find_texture(root, decal["image"])
    if file is None:
        sys.exit(f"Decal '{decal['name']}' needs {decal['image']}, which is not exported.")
    picture = load_pixels(file)
    size = picture.shape[0]
    alpha = np.clip((picture[..., 3:] - decal.get("hide_below", 0)) / (1 - decal.get("hide_below", 0)), 0, 1)
    rgb = picture[..., :3]
    top = rgb.max(-1, keepdims=True)
    # Coloured parts of the picture take the trim colour, grey parts the main one.
    trim = np.clip(((top - rgb.min(-1, keepdims=True)) / np.maximum(top, 1e-3) - 0.2) * 5, 0, 1)
    if "trim" not in decal:
        trim[:] = 0
    main, edge = linear(decal["colour"]), linear(decal.get("trim", decal["colour"]))
    solid = top[alpha > 0.5]
    bright = np.clip(top / max(solid.mean(), 1e-3), 0, 2) * NEUTRAL
    colour = (main + (edge - main) * trim) * bright / NEUTRAL
    own = None
    if decal.get("own_colours") and (top - rgb.min(-1, keepdims=True))[alpha > 0.5].mean() > 0.08:
        colour = np.clip(from_srgb(rgb) * main, 0, 1)
        own = own_colours(colour)
    shape = (size, size, 1)
    zero = np.zeros(shape, np.float32)
    glow = decal.get("glow", 0)
    images = {"BaseColor": np.concatenate((to_srgb(colour), alpha), -1)}
    if glow:
        images["Emission"] = to_srgb(colour)
    maps = [shrink(m, 512) for m in (
        np.concatenate((1 - trim, trim, zero), -1), np.concatenate((zero, bright, zero), -1),
        np.concatenate((zero + 0.5, zero + 0.5, alpha), -1),
        np.concatenate((zero, zero + 0.5, zero + (1 if glow else 0)), -1))]
    fixed = [main.tolist(), edge.tolist()]
    picker = {
        "maps": [base64.b64encode(png_bytes(m)).decode() for m in maps],
        "set": "attachments", "slots": {s: None for s in COLOUR_SLOTS}, "fade": True,
        "defaults": {"primary": fixed[0], "secondary": fixed[1], "tertiary": fixed[0],
                     "accents": fixed[0], "emissive_1": fixed[0], "emissive_2": fixed[0]},
        "dirt": [[0, 0, 0, 0]] * 4, "base": fixed[0], "glow": glow,
    }
    if own:
        painted = [shrink(m, 512) for m in (own["share"][..., :3], np.concatenate((zero, own["bright"], zero), -1))]
        picker["maps"][:2] = [base64.b64encode(png_bytes(m)).decode() for m in painted]
        picker.update(base=own["base"], defaults=own["defaults"])
    return write_images(decal["name"], out, images), glow, picker, alpha


def pushes_of(data):
    return [data.attributes[PUSH + str(stop)] for stop in FILL_STOPS if PUSH + str(stop) in data.attributes]


def make_decal(rig, body, decal, alpha):
    """Lay a square picture on the body, or float it flat beside a bone.

    centre is metres right, back and up; facing is the way the picture looks.
    """
    centre, facing = Vector(decal["centre"]), Vector(decal["facing"]).normalized()
    right = Vector((0, 0, 1)).cross(facing).normalized()
    up = facing.cross(right)
    if decal.get("turn"):  # degrees, clockwise for someone looking at the picture
        spin = Quaternion(facing, -math.radians(decal["turn"]))
        right, up = spin @ right, spin @ up
    width = decal["width"]

    def uv(point):
        d = point - centre
        return 0.5 + d.dot(right) / width, 0.5 + d.dot(up) / width

    points, faces, weights, pushes = [], [], [], []
    if "bone" in decal:
        if decal["bone"] not in rig.data.bones:
            sys.exit(f"Decal '{decal['name']}' hangs from {decal['bone']}, which is missing.")
        points = [centre + right * x * width / 2 + up * y * width / 2
                  for x, y in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        faces = [(0, 1, 2), (0, 2, 3)]
        weights = [{decal["bone"]: 1.0}] * 4
    else:
        data = body.data
        pushed = pushes_of(data)
        usual = data.attributes.get(f"{PUSH}{FILL_AS_WRITTEN}")
        names = {g.index: g.name for g in body.vertex_groups}
        tree = BVHTree.FromPolygons([v.co for v in data.vertices],
                                    [tuple(p.vertices) for p in data.polygons])
        size = alpha.shape[0]
        normals = {}
        for p in data.polygons:  # one push direction per point, across texture seams
            for v in p.vertices:
                key = tuple(round(c, 5) for c in data.vertices[v].co)
                normals[key] = normals.get(key, Vector()) + p.normal * p.area
        index = {}
        for p in data.polygons:
            middle = p.center
            if p.normal.dot(facing) < 0.1 or abs((middle - centre).dot(facing)) > decal.get("depth", 0.15):
                continue
            if usual and max(usual.data[v].vector.length for v in p.vertices) > 0.02:
                continue  # skin that fill_out swells; the picture stays on the still part
            spots = [uv(data.vertices[v].co) for v in p.vertices]
            x0, x1 = min(u for u, _ in spots), max(u for u, _ in spots)
            y0, y1 = min(v for _, v in spots), max(v for _, v in spots)
            if x1 <= 0 or y1 <= 0 or x0 >= 1 or y0 >= 1:
                continue
            rows = slice(max(0, int((1 - y1) * size)), max(0, int((1 - y0) * size)) + 1)
            cols = slice(max(0, int(x0 * size)), max(0, int(x1 * size)) + 1)
            if alpha[rows, cols].max(initial=0) < 0.05:
                continue  # nothing of the picture lands here
            if tree.ray_cast(middle + facing * 1e-3, facing, 0.3)[0]:
                continue  # hidden behind another part of the body
            face = []
            for v in p.vertices:
                co = data.vertices[v].co
                key = tuple(round(c, 5) for c in co)
                if key not in index:
                    index[key] = len(points)
                    points.append(co + normals[key].normalized() * 0.0015)
                    pushes.append([kept.data[v].vector[:] for kept in pushed])
                    weights.append({names[g.group]: g.weight for g in data.vertices[v].groups})
                face.append(index[key])
            faces.append(tuple(face))
        if not faces:
            sys.exit(f"Decal '{decal['name']}' does not touch the body.")

    data = bpy.data.meshes.new(decal["name"])
    data.from_pydata(points, [], faces)
    if np.any(pushes):
        for number, kept in enumerate(pushed):
            data.attributes.new(kept.name, "FLOAT_VECTOR", "POINT").data.foreach_set(
                "vector", [x for push in pushes for x in push[number]])
    layer = data.uv_layers.new(name="UVMap")
    for loop in data.loops:
        layer.data[loop.index].uv = uv(data.vertices[loop.vertex_index].co)
    mesh = bpy.data.objects.new(decal["name"], data)
    bpy.context.scene.collection.objects.link(mesh)
    for i, groups in enumerate(weights):
        for bone, weight in groups.items():
            group = mesh.vertex_groups.get(bone) or mesh.vertex_groups.new(name=bone)
            group.add([i], weight, "REPLACE")
    # Cut off what reaches past the picture, or the picture would start again there.
    cut = bmesh.new()
    cut.from_mesh(data)
    for side in (right, -right, up, -up):
        bmesh.ops.bisect_plane(cut, geom=cut.verts[:] + cut.edges[:] + cut.faces[:],
                               plane_co=centre + side * width / 2, plane_no=side,
                               dist=1e-6, clear_outer=True)
    bmesh.ops.triangulate(cut, faces=cut.faces[:])
    cut.to_mesh(data)
    cut.free()
    return mesh


def shrink(pixels, limit):
    while pixels.shape[0] > limit:
        pixels = (pixels[::2, ::2] + pixels[1::2, ::2]
                  + pixels[::2, 1::2] + pixels[1::2, 1::2]) / 4
    return pixels


def picker_shape(meshes, mat, extra=None):
    """Triangles that use one material, as buffers for the picker's 3D view.

    extra holds more numbers for each corner, by mesh name, for the slider page.
    """
    chunks = []
    for mesh in meshes:
        data = mesh.data
        slots = [i for i, s in enumerate(mesh.material_slots) if s.material == mat]
        total = len(data.loops)
        corner = np.empty(total, np.int32)
        data.loops.foreach_get("vertex_index", corner)
        points = np.empty(len(data.vertices) * 3, np.float32)
        data.vertices.foreach_get("co", points)
        normals = np.empty(total * 3, np.float32)
        data.loops.foreach_get("normal", normals)
        uvs = np.empty(total * 2, np.float32)
        data.uv_layers[0].data.foreach_get("uv", uvs)
        material = np.empty(len(data.polygons), np.int32)
        data.polygons.foreach_get("material_index", material)
        keep = np.repeat(np.isin(material, slots), 3)
        more = [] if extra is None else [extra.get(mesh.name, np.zeros((total, 6 * len(FILL_STOPS)), np.float32))]
        chunks.append(np.concatenate((points.reshape(-1, 3)[corner], normals.reshape(-1, 3),
                                      uvs.reshape(-1, 2), *more), 1)[keep])
    corners = np.round(np.concatenate(chunks), 4).astype("<f4")
    unique, index = np.unique(corners, axis=0, return_inverse=True)
    pack = lambda a: base64.b64encode(np.ascontiguousarray(a).tobytes()).decode()
    shape = {"p": pack(unique[:, :3]), "n": pack(unique[:, 3:6]), "t": pack(unique[:, 6:8]),
             "i": pack(index.reshape(-1).astype("<u4")), "count": len(corners)}
    if unique[:, 8:].any():  # for each stop, how far each corner moves and its normal
        shape["stops"] = [{"d": pack(unique[:, i:i + 3]), "n": pack(unique[:, i + 3:i + 6])}
                          for i in range(8, unique.shape[1], 6)]
    return shape


def write_picker(meshes, picked, out, chosen, name, root):
    if not PICKER_TEMPLATE.is_file():
        print(f"No {PICKER_TEMPLATE.name} beside the script, so no color picker was made.")
        return
    page = PICKER_TEMPLATE.read_text(encoding="utf-8")
    model = {
        "name": name or meshes[0].name.removesuffix("_skel").removesuffix("Body"),
        "chosen": chosen,
        "sky": nebula.sample(sys.modules[__name__], root),
        "parts": [{**picker, **picker_shape(meshes, mat)} for mat, picker in picked.items()],
    }
    marker = "/*MODEL*/null"
    if page.count(marker) != 1:
        sys.exit(f"{PICKER_TEMPLATE.name} is damaged.")
    (out / "colour_picker.html").write_text(
        page.replace(marker, json.dumps(model)), encoding="utf-8")
    print("Color picker written.")


def half_map(text):
    """One of the picker's own pictures (png_bytes) at half size."""
    raw = base64.b64decode(text)
    width, height = struct.unpack(">II", raw[16:24])
    size = struct.unpack(">I", raw[33:37])[0]
    rows = np.frombuffer(zlib.decompress(raw[41:41 + size]), np.uint8).reshape(height, -1)
    pixels = rows[:, 1:].reshape(height, width, -1).astype(np.float32) / 255
    return base64.b64encode(png_bytes(shrink(pixels, max(2, height // 2)))).decode()


def write_slider(meshes, picked, out, chosen, name, percent):
    """A page that shows the fill_out at every setting and saves the chosen one."""
    moving = [m for m in meshes if pushes_of(m.data)]
    if not moving:
        return
    if not SLIDER_TEMPLATE.is_file():
        print(f"No {SLIDER_TEMPLATE.name} beside the script, so no slider page was made.")
        return
    page, extra, now = SLIDER_TEMPLATE.read_text(encoding="utf-8"), {}, {}
    low, high, share = fill_mix(percent)

    def flat(items, key, count):
        values = np.empty(len(items) * count, np.float32)
        items.foreach_get(key, values)
        return values.reshape(-1, count)

    for mesh in moving:
        data = mesh.data
        place = flat(data.vertices, "co", 3)
        pushes = [flat(kept.data, "vector", 3) for kept in pushes_of(data)]
        original = place - pushes[low] * (1 - share) - pushes[high] * share
        corner = np.empty(len(data.loops), np.int32)
        data.loops.foreach_get("vertex_index", corner)
        now[mesh.name], columns = place, []
        for push in pushes:
            data.vertices.foreach_set("co", (original + push).ravel())
            smooth_shading(mesh)
            columns += [push[corner], flat(data.loops, "normal", 3)]
        extra[mesh.name] = np.concatenate(columns, 1)
        data.vertices.foreach_set("co", original.ravel())  # the page adds the pushes to this
    parts = []
    for mat, picker in picked.items():
        part = {**picker, **picker_shape(meshes, mat, extra)}
        if "stops" not in part:  # away from the change, so half the detail will do
            part["maps"] = [half_map(m) for m in part["maps"]]
        parts.append(part)
    for mesh in moving:
        mesh.data.vertices.foreach_set("co", now[mesh.name].ravel())
        smooth_shading(mesh)
    model = {"name": name, "chosen": chosen, "fill": percent, "mark": FILL_AS_WRITTEN,
             "stops": FILL_STOPS, "parts": parts}
    marker = "/*MODEL*/null"
    if page.count(marker) != 1:
        sys.exit(f"{SLIDER_TEMPLATE.name} is damaged.")
    (out / "shape_slider.html").write_text(page.replace(marker, json.dumps(model)), encoding="utf-8")
    print("Slider page written.")


def build_material(mat, paths, glow, see_through, cut_out=False):
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    nodes.clear()
    output = nodes.new("ShaderNodeOutputMaterial")
    output.location = (400, 0)
    shader = nodes.new("ShaderNodeBsdfPrincipled")
    links.new(shader.outputs["BSDF"], output.inputs["Surface"])

    def image(kind, y, colour_space):
        node = nodes.new("ShaderNodeTexImage")
        node.image = bpy.data.images.load(str(paths[kind]))
        node.image.colorspace_settings.name = colour_space
        node.location = (-700, y)
        return node

    base = image("BaseColor", 500, "sRGB")
    links.new(base.outputs["Color"], shader.inputs["Base Color"])
    if see_through:
        links.new(base.outputs["Alpha"], shader.inputs["Alpha"])
        if hasattr(mat, "surface_render_method"):  # Blender 4.2 and newer
            mat.surface_render_method = "DITHERED" if cut_out else "BLENDED"
        else:
            mat.blend_method = "HASHED" if cut_out else "BLEND"
    if "Emission" in paths:
        links.new(image("Emission", -100, "sRGB").outputs["Color"], shader.inputs["Emission Color"])
        shader.inputs["Emission Strength"].default_value = glow
    if "Normal" not in paths:
        shader.inputs["Roughness"].default_value = 0.5
        return
    packed = image("MetallicSmoothness", 200, "Non-Color")
    packed.image.alpha_mode = "CHANNEL_PACKED"
    links.new(packed.outputs["Color"], shader.inputs["Metallic"])
    invert = nodes.new("ShaderNodeMath")
    invert.operation = "SUBTRACT"
    invert.inputs[0].default_value = 1
    invert.location = (-300, 100)
    links.new(packed.outputs["Alpha"], invert.inputs[1])
    links.new(invert.outputs[0], shader.inputs["Roughness"])
    bump = nodes.new("ShaderNodeNormalMap")
    bump.location = (-300, -400)
    links.new(image("Normal", -400, "Non-Color").outputs["Color"], bump.inputs["Color"])
    links.new(bump.outputs["Normal"], shader.inputs["Normal"])


# --- Triangle budget -------------------------------------------------------
def limit_bones():
    """For the selected mesh. Blender allows any number of bones per point; Unity uses four."""
    bpy.ops.object.vertex_group_limit_total(group_select_mode="ALL", limit=4)
    bpy.ops.object.vertex_group_normalize_all(group_select_mode="ALL", lock_active=False)


def simplify(mesh, goal):
    """Bring one mesh down to about `goal` triangles."""
    data = mesh.data
    # Points are split along texture seams; join them first or the seams tear.
    points = np.empty(len(data.vertices) * 3, np.float32)
    data.vertices.foreach_get("co", points)
    if len(np.unique(np.round(points.reshape(-1, 3) * 1e5).astype(np.int64), axis=0)) < len(data.vertices):
        work = bmesh.new()
        work.from_mesh(data)
        bmesh.ops.remove_doubles(work, verts=work.verts, dist=1e-5)
        work.to_mesh(data)
        work.free()
    select_only(mesh)
    dec = mesh.modifiers.new("Decimate", "DECIMATE")
    dec.ratio = min(1, goal / tris(mesh))
    spare = None
    if mesh.get("full_hands"):  # leave those as they are
        bones = {g.index for g in mesh.vertex_groups if re.fullmatch(FOREARM_BONES.format("[LR]"), g.name)}
        rest = [v.index for v in data.vertices if sum(g.weight for g in v.groups if g.group in bones) <= 0.5]
        spare = mesh.vertex_groups.new(name="May be simplified")
        spare.add(rest, 1, "REPLACE")
        dec.vertex_group = spare.name
    dec.use_collapse_triangulate = True
    bpy.ops.object.modifier_move_to_index(modifier=dec.name, index=0)
    bpy.ops.object.modifier_apply(modifier=dec.name)
    if spare:
        mesh.vertex_groups.remove(mesh.vertex_groups["May be simplified"])
    limit_bones()


def fit_budget(meshes, budget, first, keep):
    """Simplify meshes in the chosen order until the total fits the budget.

    Each piece stops at the share of its triangles it must keep. If that is not
    enough, the pieces not in the list are simplified evenly.
    """
    total = lambda: sum(tris(m) for m in meshes)
    start = {m.name: tris(m) for m in meshes}
    print(f"Triangles before: {total()}")
    by_name = {m.name: m for m in meshes}
    for name in first:
        over = total() - budget
        if over <= 0:
            break
        floor = math.ceil(start[name] * keep.get(name, keep.get("everything_else", 0.5)))
        simplify(by_name[name], max(floor, start[name] - over))
    for _ in range(3):
        over = total() - budget
        if over <= 0:
            break
        rest = [m for m in meshes if m.name not in first and tris(m) > 50] or meshes
        print("CHECK the pieces listed first were not enough, so these were simplified too: "
              + ", ".join(m.name for m in rest))
        share = 1 - (over + 10) / sum(tris(m) for m in rest)
        if share <= 0.1:
            sys.exit("The triangle budget is too small for these pieces.")
        for mesh in rest:
            simplify(mesh, int(tris(mesh) * share))
    if total() > budget:
        sys.exit(f"Could not reach {budget} triangles; got {total()}.")
    for mesh in meshes:
        if tris(mesh) != start[mesh.name]:
            print(f"Simplified {mesh.name}: {start[mesh.name]} to {tris(mesh)} triangles")
    print(f"Triangles after: {total()}")


# --- Putting it together --------------------------------------------------
def read_job(path):
    """A job file, checked, with full paths. Relative ones start at the file."""
    if not path.is_file():
        sys.exit(f"Job file not found: {path}")
    try:
        job = json.loads(path.read_text(encoding="utf-8-sig"))
    except ValueError as error:
        sys.exit(f"{path.name} is not valid JSON: {error}")

    def full(text):
        return (path.parent / text.replace("\\", "/")).resolve()

    try:
        job["export_root"] = full(job["export_root"])
        job["output"] = full(job["output"])
        for part in job["parts"]:
            part["file"] = full(part["file"])
            part["material_files"] = {k: full(v) for k, v in part.get("material_files", {}).items()}
            part.setdefault("slot", part["id"])
            for file in (part["file"], *part["material_files"].values()):
                if not file.is_file():
                    sys.exit(f"{part['id']} needs a file that is not there: {file}")
            if part.setdefault("colour_set", colour_set(part["file"])) not in COLOUR_SETS:
                sys.exit(f"{part['id']}: colour_set must be one of {', '.join(COLOUR_SETS)}.")
        ids = [p["id"] for p in job["parts"]]
        slots = [p["slot"] for p in job["parts"]] + [d["name"] for d in job.setdefault("decals", [])]
        first, keep = job.setdefault("simplify_first", []), job.setdefault("keep_at_least", {})
        budget = job.setdefault("budget", TARGET_TRIS)
        job["name"] = re.sub(r'[<>:"/\\|?*]', "", job["name"]).strip() or "Warframe"
        chosen = job.setdefault("colours", {})
        job["colours"] = (read_colours(full(chosen)) if isinstance(chosen, str)
                          else check_colours(chosen, path.name))
    except (KeyError, TypeError, AttributeError) as error:
        sys.exit(f"{path.name} is missing something or has it in the wrong place: {error!r}")
    if len(set(ids)) != len(ids):
        sys.exit(f"{path.name}: two parts share an id.")
    bodies = [p for p in job["parts"] if p["slot"] == "body" and not p.get("parent")]
    if len(bodies) != 1:
        sys.exit(f"{path.name}: need exactly one body part without a parent, found {len(bodies)}.")
    unknown = [n for n in [*first, *keep] if n not in slots and n != "everything_else"]
    if unknown:  # the same list can serve outfits without that piece
        print(f"CHECK nothing in this job is called {', '.join(unknown)}")
        job["simplify_first"] = [n for n in first if n in slots]
    if not isinstance(budget, int) or budget < 1000:
        sys.exit(f"{path.name}: budget must be a whole number of at least 1000.")
    if not all(isinstance(v, (int, float)) and 0 < v <= 1 for v in keep.values()):
        sys.exit(f"{path.name}: keep_at_least values must be between 0 and 1, such as 0.6.")
    job["parts"].remove(bodies[0])
    job["parts"].insert(0, bodies[0])  # everything else hangs from it
    return job


def folder_job(folder):
    """One exported skin as a job."""
    parts = []
    for f in find_parts(folder):
        parts.append({"id": f.stem.removesuffix("_skel"), "slot": f.stem, "file": f,
                      "bone": ROOT_CLOTH_ANCHOR if is_cloth(f) else "",
                      "own_top": is_cloth(f), "colour_set": None, "material_files": {}})
    chosen = {}
    if COLOUR_FILE.is_file():
        chosen = read_colours(COLOUR_FILE)
        print(f"Using your colors from {COLOUR_FILE.name}")
    return {"name": None, "file_name": "warframe", "export_root": export_root(parts[0]["file"]),
            "output": folder, "budget": TARGET_TRIS, "colours": chosen, "parts": parts,
            "simplify_first": [], "keep_at_least": {}, "decals": []}


# --- Full-detail hands and forearms ---------------------------------------
# One arm on the skeleton every warframe shares; {} is the side, L or R.
HAND_BONES = r"GAME_{}1_(ARM3|FINGER\d+)"
FOREARM_BONES = r"GAME_{}1_(ARM[23]|TWIST2|FINGER\d+)"
ARM_BONES = r"GAME_{}1_(ARM[123]|TWIST[12]|FINGER\d+)"
WIDEST_STITCH = 0.015  # metres; a filled-in join wider than this would show


def read_model(path):
    """A .glb file's description and its data."""
    raw = path.read_bytes()
    size = struct.unpack_from("<I", raw, 12)[0]
    return json.loads(raw[20:20 + size]), bytearray(raw[28 + size:])


def read_numbers(model, data, number):
    """One list of numbers out of a .glb file, a row per item."""
    entry = model["accessors"][number]
    view = model["bufferViews"][entry["bufferView"]]
    kind = {5121: "<u1", 5123: "<u2", 5125: "<u4", 5126: "<f4"}[entry["componentType"]]
    wide = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}[entry["type"]]
    step = np.dtype(kind).itemsize * wide
    start = view.get("byteOffset", 0) + entry.get("byteOffset", 0)
    rows = np.ndarray((entry["count"], wide), kind, data, start, (view.get("byteStride", step), step // wide))
    if entry.get("normalized"):
        return rows / np.iinfo(rows.dtype).max
    return rows.copy()


def edges_of(faces):
    """Each triangle's three edges as numbers that match when the edge is the same."""
    ends = np.sort(np.stack([faces, np.roll(faces, -1, axis=1)], axis=2), axis=2).astype(np.int64)
    return ends[..., 0] << 32 | ends[..., 1]


def pieces_of(faces, cuts):
    """A number for each triangle, the same for all that hang together without crossing a cut."""
    edges = edges_of(faces)
    free = ~np.isin(edges, cuts)
    _, names = np.unique(edges, return_inverse=True)
    names, piece = names.reshape(edges.shape), np.arange(len(faces))
    low = np.empty(names.max() + 1, np.int64)
    while True:
        low[:] = len(faces)
        np.minimum.at(low, names[free], np.repeat(piece[:, None], 3, axis=1)[free])
        fresh = np.minimum(piece, np.where(free, low[names], len(faces)).min(axis=1))
        fresh = fresh[fresh]
        if np.array_equal(fresh, piece):
            return piece
        piece = fresh


def swap_arm(light, full, seed, arm):
    """Which triangles leave the lighter model and which full ones take their place.

    Triangles list places, not points. The lighter part grows from the seed
    places until it ends at edges both models have, so the two meet exactly.
    Returns None if it would have to grow past the arm.
    """
    edges = edges_of(light)
    out = seed[light].sum(axis=1) >= 2
    loose = ~np.isin(edges, edges_of(full))
    while True:
        more = out | (loose & np.isin(edges, edges[out])).any(axis=1)
        if np.array_equal(more, out):
            break
        out = more
    if not out.any() or out.all() or not arm[light[out]].any(axis=1).all():
        return None
    return fit_arm(light, full, seed, out, np.intersect1d(edges[out], edges[~out]))


def stitch_arm(light, full, seed, arm, spots):
    """The same where the models share too few edges to meet exactly.

    Every point of a lighter model is also in the full one, so each edge of the
    opening has a matching path of finer edges. The full model is cut along
    those paths and the slivers between edge and path are filled in.
    """
    edges = edges_of(light)
    out = seed[light].sum(axis=1) >= 2
    if not out.any() or out.all() or not arm[light[out]].any(axis=1).all():
        return None
    near = {}
    for corners in full[arm[full].any(axis=1)]:
        for a, b in zip(corners, np.roll(corners, -1)):
            near.setdefault(a, set()).add(b)
            near.setdefault(b, set()).add(a)
    opening = np.isin(edges, edges[out]) & ~out[:, None]
    path_edges, fill, widest = [], [], 0
    for t, k in zip(*np.nonzero(opening)):
        start, end = light[t, k], light[t, (k + 1) % 3]
        path = nearest_path(near, spots, start, end)
        if path is None:
            return None
        straight = spots[end] - spots[start]
        for place in path[1:-1]:
            along = np.clip((spots[place] - spots[start]) @ straight / (straight @ straight), 0, 1)
            widest = max(widest, np.linalg.norm(spots[place] - spots[start] - along * straight))
        steps = list(zip(path, path[1:]))
        path_edges += [min(a, b) << 32 | max(a, b) for a, b in steps]
        fill += [(end, a, b) for a, b in steps[:-1]]
    if widest > WIDEST_STITCH:
        return None
    # A stretch walked there and back does not cut anything.
    cuts, times = np.unique(np.array(path_edges, np.int64), return_counts=True)
    return fit_arm(light, full, seed, out, cuts[times % 2 == 1], np.array(fill, np.int64).reshape(-1, 3))


def nearest_path(near, spots, start, end):
    """The way from one place to another along edges that stays closest to the straight line."""
    if start not in near or end not in near:
        return None
    line = spots[end] - spots[start]
    size = np.linalg.norm(line)
    def off(place):
        along = np.clip((spots[place] - spots[start]) @ line / size ** 2, 0, 1)
        return np.linalg.norm(spots[place] - spots[start] - along * line)
    best, before, todo = {start: 0}, {}, [(0, start)]
    while todo:
        cost, place = heapq.heappop(todo)
        if place == end:
            path = [end]
            while path[-1] != start:
                path.append(before[path[-1]])
            return path[::-1]
        if cost > best[place]:
            continue
        for other in near[place]:
            step = np.linalg.norm(spots[other] - spots[place])
            total = cost + step * (1 + 10 * (off(place) + off(other)) / size)
            if total < best.get(other, 20 * size):
                best[other], before[other] = total, place
                heapq.heappush(todo, (total, other))
    return None


def fit_arm(light, full, seed, out, cuts, fill=np.empty((0, 3), np.int64)):
    """The full triangles on the hand's side of the cuts, if they close the opening cleanly."""
    ring, inside, outside = (np.zeros(len(seed), bool) for _ in range(3))
    ring[np.concatenate([cuts >> 32, cuts & 0xFFFFFFFF])] = True
    ring[fill.ravel()] = True
    inside[light[out]] = outside[light[~out]] = True
    piece = pieces_of(full, cuts)
    has = lambda mark: np.isin(piece, piece[(mark & ~ring)[full].any(axis=1)])
    within, beyond = has(inside), has(outside)
    # Small pieces the lighter model dropped altogether go by their bones.
    seeded = np.isin(piece, piece[seed[full].sum(axis=1) >= 2])
    take = within | (~beyond & seeded)
    if (within & beyond).any():
        return None
    # Around closed skin every edge is walked as often one way as the other.
    # The join must not add an edge where that is not so: a gap, or a triangle inside out.
    def uneven(faces):
        ways = np.where(faces < np.roll(faces, -1, axis=1), 1, -1)
        names, which = np.unique(edges_of(faces), return_inverse=True)
        return names[np.bincount(which.reshape(-1), ways.ravel()) != 0]
    result = uneven(np.concatenate([light[~out], full[take], fill]))
    if np.setdiff1d(result, np.concatenate([uneven(light), uneven(full)])).size:
        return None
    return out, take, len(cuts), fill


def stitch(corners, place, layout, offsets):
    """The points for one filled-in triangle: at each place, those that lie closest together on the texture.

    All three must be in the same piece of the model. Returns None if no piece has them.
    """
    found = [np.flatnonzero(place == c) for c in corners]
    choices = [trio for first, end in zip(offsets, offsets[1:])
               for trio in itertools.product(*(p[(p >= first) & (p < end)] for p in found))]
    spread = lambda points: sum(np.linalg.norm(layout[a] - layout[b]) for a, b in itertools.combinations(points, 2))
    return min(choices, key=spread, default=None)


def full_hands(part, folder):
    """The part's file with hands and forearms from the game's full-detail model.

    The app writes a lighter level into a copy of the full model, so the full
    list of triangles is still in the file and uses the same points: shape,
    texture layout and bone weights fit as they are.
    """
    file = part["file"]
    model, data = read_model(file)
    pieces = [p for mesh in model["meshes"] for p in mesh["primitives"]]
    if not model.get("skins") or any("JOINTS_0" not in p["attributes"] for p in pieces):
        return file
    using = {p["indices"] for p in pieces}
    taken = using | {n for p in pieces for n in p["attributes"].values()}
    taken |= {s["inverseBindMatrices"] for s in model["skins"] if "inverseBindMatrices" in s}
    spare = [n for n, a in enumerate(model["accessors"])
             if n not in taken and a["type"] == "SCALAR" and a["componentType"] in (5123, 5125)]
    if not spare:
        print(f"Full hands: {part['id']} has only one detail level in its file, so it is used as it is.")
        return file
    keeps = f"CHECK full hands: {part['id']} keeps the chosen detail level"
    if len(spare) != len(pieces):
        print(f"{keeps}, because its full model could not be told apart.")
        return file

    # All pieces in one row, with points that share a place counted as one.
    names = [model["nodes"][n].get("name", "") for n in model["skins"][0]["joints"]]
    light, full, places, weights, offsets = [], [], [], [], [0]
    for piece, whole in zip(pieces, spare):
        entry = piece["attributes"]
        light.append(read_numbers(model, data, piece["indices"]).reshape(-1, 3).astype(np.int64))
        full.append(read_numbers(model, data, whole).reshape(-1, 3).astype(np.int64))
        spots = read_numbers(model, data, entry["POSITION"])
        joints, share = (read_numbers(model, data, entry[k]) for k in ("JOINTS_0", "WEIGHTS_0"))
        if max(light[-1].max(), full[-1].max()) >= len(spots):
            print(f"{keeps}, because its full model does not fit its points.")
            return file
        places.append(spots)
        weights.append((joints, share))
        offsets.append(offsets[-1] + len(spots))
    spots, place = np.unique(np.round(np.concatenate(places) * 1e5).astype(np.int64), axis=0, return_inverse=True)
    spots, place = spots / 1e5, place.reshape(-1)
    layout = np.concatenate([read_numbers(model, data, p["attributes"]["TEXCOORD_0"]) for p in pieces])
    joints, share = (np.concatenate([w[k] for w in weights]) for k in (0, 1))

    def held(bones, side):
        """The share of each place that the named bones hold."""
        mine = np.array([bool(re.fullmatch(bones.format(side), n)) for n in names])
        total = np.zeros(place.max() + 1)
        np.maximum.at(total, place, (share * mine[joints]).sum(axis=1))
        return total

    changed = False
    for side, word in (("L", "left"), ("R", "right")):
        if not held(HAND_BONES, side).any():
            print(f"{keeps} on the {word} side, because no hand was found there.")
            continue
        mixed = place[np.concatenate([f + o for f, o in zip(light, offsets)])]
        whole = place[np.concatenate([f + o for f, o in zip(full, offsets)])]
        arm = held(ARM_BONES, side) > 0
        for bones, reach in ((FOREARM_BONES, "hand and forearm"), (HAND_BONES, "hand only")):
            seed = held(bones, side) > 0.5
            swap = swap_arm(mixed, whole, seed, arm) or stitch_arm(mixed, whole, seed, arm, spots)
            filled = [stitch(corners, place, layout, offsets) for corners in swap[3]] if swap else []
            if swap and None not in filled:
                break
        else:
            print(f"{keeps} on the {word} side, because no clean join was found at the elbow or wrist.")
            continue
        out, take, ring, _ = swap
        at, full_at = 0, 0
        for n, (few, many) in enumerate(zip(light, full)):
            gone, come = out[at:at + len(few)], take[full_at:full_at + len(many)]
            light[n] = np.concatenate([few[~gone], many[come]])
            at, full_at = at + len(few), full_at + len(many)
        for points in filled:
            n = np.searchsorted(offsets, points[0], side="right") - 1
            light[n] = np.concatenate([light[n], [np.array(points) - offsets[n]]])
        changed = True
        print(f"Full hands: {part['id']}, {word} {reach}, {out.sum()} to {take.sum()} triangles, "
              f"joined along {ring} edges" + (f", {len(filled)} small triangles filled in" if filled else ""))
        if reach == "hand only":
            print(f"CHECK full hands: {part['id']} has no clean join at the {word} elbow, "
                  "so that forearm keeps the chosen detail level.")
    if not changed:
        return file

    for piece, faces in zip(pieces, light):
        corners = faces.astype("<u4").tobytes()
        data += b"\0" * (-len(data) % 4)
        model["bufferViews"].append({"buffer": 0, "byteOffset": len(data), "byteLength": len(corners),
                                     "target": 34963})
        model["accessors"].append({"bufferView": len(model["bufferViews"]) - 1, "componentType": 5125,
                                   "count": faces.size, "type": "SCALAR"})
        piece["indices"] = len(model["accessors"]) - 1
        data += corners
    data += b"\0" * (-len(data) % 4)
    model["buffers"][0]["byteLength"] = len(data)
    text = json.dumps(model).encode()
    text += b" " * (-len(text) % 4)
    copy = Path(folder) / file.name
    copy.write_bytes(struct.pack("<4s2I", b"glTF", 2, 28 + len(text) + len(data))
                     + struct.pack("<I4s", len(text), b"JSON") + text
                     + struct.pack("<I4s", len(data), b"BIN\0") + data)
    part["full_hands"] = True
    return copy


ACCESSORY_BONES = set()  # bones that accessories brought along
EXTRA_BONES = {}  # bone to the name of the extra part it carries


def own_bones(rig, meshes, part):
    """Give an extra part bones of its own, so that it can be hidden by itself.

    They sit exactly on the body's bones and follow them. A part that mostly hangs
    from bones nothing else uses, such as a tail, keeps those, so that it can swing."""
    others = {n for o in bpy.data.objects if o.type == "MESH" and o not in meshes and o.parent == rig
              for n in weighted_groups(o)}
    used = sorted(set().union(*(weighted_groups(m) for m in meshes)) & set(rig.data.bones.keys()))
    free = {n for n in used if n not in others and not (moving_parts and moving_parts.is_body(n))}
    loads = {}
    for mesh in meshes:
        names = {g.index: g.name for g in mesh.vertex_groups}
        for v in mesh.data.vertices:
            for g in v.groups:
                loads[names[g.group]] = loads.get(names[g.group], 0) + g.weight
    if sum(loads.get(n, 0) for n in free) > 0.5 * sum(loads.values()):
        tops = [rig.data.bones[n] for n in free
                if not any(p.name in free for p in rig.data.bones[n].parent_recursive)]
        for mesh in meshes:
            names = {g.index: g.name for g in mesh.vertex_groups}
            for v in mesh.data.vertices:
                stuck = [(g.group, g.weight) for g in v.groups if g.weight > 0 and names[g.group] not in free]
                if not stuck:
                    continue
                top = min(tops, key=lambda b: (b.head_local - v.co).length).name
                for group, weight in stuck:
                    mesh.vertex_groups[group].add([v.index], 0, "REPLACE")
                    (mesh.vertex_groups.get(top) or mesh.vertex_groups.new(name=top)).add([v.index], weight, "ADD")
        EXTRA_BONES.update(dict.fromkeys(free, part["extra"]))
        return
    copies = {n: f"{part['id']}_{n}" for n in used if n in free or (moving_parts and moving_parts.is_body(n))}
    select_only(rig)
    bpy.ops.object.mode_set(mode="EDIT")
    bones = rig.data.edit_bones
    for name, new in copies.items():
        bone = bones.new(new)
        bone.head, bone.tail, bone.roll = bones[name].head, bones[name].tail, bones[name].roll
        bone.parent, bone.use_connect = bones[name], False
    bpy.ops.object.mode_set(mode="OBJECT")
    for mesh in meshes:
        for group in mesh.vertex_groups:
            if group.name in copies:
                group.name = copies[group.name]
    EXTRA_BONES.update(dict.fromkeys(copies.values(), part["extra"]))


def import_part(rig, part):
    """Bring in one exported file and fix it to the body skeleton."""
    f = part["file"]
    before = set(bpy.data.objects)
    with tempfile.TemporaryDirectory(prefix="wf-prep-") as folder:
        source = full_hands(part, folder) if part.get("want_full_hands") else f
        # The exporter writes meshes mirrored against their skeleton. With the
        # importer's default bind-pose guess the model comes in upside down.
        bpy.ops.import_scene.gltf(filepath=str(source), guess_original_bind_pose=False)
    new = [o for o in bpy.data.objects if o not in before]
    arms = [o for o in new if o.type == "ARMATURE"]
    # The material check skips the importer's bone shapes.
    meshes = [o for o in new if o.type == "MESH" and any(s.material for s in o.material_slots)
              and material_name(o.material_slots[0]) not in part.get("skip_materials", [])]
    if not meshes:
        sys.exit(f"{part['id']} has nothing to show in {f.name}.")
    skinned = bool(arms) and all(o.vertex_groups for o in meshes)
    for i, mesh in enumerate(meshes):
        mesh.name = mesh.data.name = f.stem + (f"_{i}" if i else "")
    part["renamed"] = {}

    if rig is None:
        if not skinned:
            sys.exit(f"{part['id']} has no skeleton in {f.name}.")
        rig = arms[0]
        rig.name = "Armature"
    else:
        top = top_bone(arms[0]).name if skinned else None
        if part.pop("own_top", False) and top != ROOT_BONE:
            part["bone"] = top  # says itself what it hangs from
        used = set().union(*(weighted_groups(m) for m in meshes)) - {ROOT_BONE} if skinned else set()
        if used and not part.get("cloth", is_cloth(f)) and used <= set(rig.data.bones.keys()) - ACCESSORY_BONES:
            for mesh in meshes:  # made on the same skeleton as the body
                match_pose(rig, arms[0], mesh)
            if part.get("extra"):
                own_bones(rig, meshes, part)
        else:
            part["bone"] = part.get("bone") or top or ROOT_BONE
            if used - {top} or (skinned and part.get("keep_bones")):
                before_bones = set(rig.data.bones.keys())
                merge_cloth_rig(rig, arms[0], meshes, part)
                if part.get("slot") not in ("body", "helmet"):
                    # The other side can use the same bone names without being part of the body.
                    ACCESSORY_BONES.update(set(rig.data.bones.keys()) - before_bones)
                new.remove(arms[0])  # joined into the body skeleton
            else:
                for mesh in meshes:
                    hang_rigid(rig, mesh, part, skinned)
    for bone, direction in part.get("hang", {}).items():
        hang_down(rig, meshes, part["renamed"].get(bone, bone), direction)
    for mesh in meshes:
        attach(mesh, rig)
    for obj in new:
        if obj is not rig and obj not in meshes:
            bpy.data.objects.remove(obj, do_unlink=True)
    return rig, meshes


def material_name(slot):
    return re.sub(r"\.\d+$", "", slot.material.name)


def find_material(name, part, folder):
    if name in part["material_files"]:
        return part["material_files"][name]
    if folder:
        found = list(folder.rglob(name + ".txt"))
    else:
        near = part["file"].parent
        found = [p / (name + ".txt") for p in (near, near.parent) if (p / (name + ".txt")).is_file()]
    if len(found) != 1:
        sys.exit(f"{name} on {part['id']}: need one material file {name}.txt, found {len(found)}.")
    return found[0]


def join_piece(name, parts):
    select_only(parts[0], *parts[1:])
    if len(parts) > 1:
        bpy.ops.object.join()
    parts[0].name = parts[0].data.name = name
    return parts[0]


def add_world():
    """Soft light all around, so Blender's Rendered view is not black."""
    world = bpy.data.worlds.new("World")
    world.use_nodes = True
    background = world.node_tree.nodes["Background"]
    background.inputs["Color"].default_value = (0.55, 0.6, 0.65, 1)
    background.inputs["Strength"].default_value = 1
    bpy.context.scene.world = world


def step(text):
    print(f"STEP: {text}", flush=True)


def main():
    args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    picker_only = "--picker-only" in args
    args = [a for a in args if a != "--picker-only"]
    folder = None
    if args[:1] == ["--job"] and len(args) in (2, 3):
        job = read_job(Path(args[1]).resolve())
        args = args[1:]
    elif len(args) in (1, 2):
        folder = Path(args[0]).resolve()
        job = folder_job(folder)
    else:
        sys.exit('Add --job and a job file, or a parts folder, after "--".')
    out = Path(args[1]).resolve() if len(args) > 1 else job["output"]
    out.mkdir(parents=True, exist_ok=True)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    add_world()
    rig, slots, recipes, parts = None, {}, {}, {}
    for part in job["parts"]:
        step(f"Placing {part['id']}")
        parent = parts.get(part.get("parent"))
        if part.get("parent") and not parent:
            sys.exit(f"{part['id']} hangs from {part['parent']}, which must come before it in the job.")
        part["local"] = own_offset(part)
        part["want_full_hands"] = (job.get("full_hands", True) and part["slot"] == job["parts"][0]["slot"]
                                   and not part.get("cloth", is_cloth(part["file"])))
        if parent and part.get("bone"):
            part["bone"] = parent["renamed"].get(part["bone"], part["bone"])
        elif parent and parent is not job["parts"][0] and parent.get("bone"):
            # Hangs from the part itself, so it shares that part's place.
            part["bone"], part["local"] = parent["bone"], parent["local"] @ part["local"]
        parts[part["id"]] = part
        rig, new = import_part(rig, part)
        for mesh in new:
            for slot in mesh.material_slots:
                source = find_material(material_name(slot), part, folder)
                # Parts that share a material import it once each; use one copy.
                group = part["colour_set"] or colour_set(source)
                mat = recipes.setdefault((source, group), (slot.material, part["id"]))[0]
                slot.material = mat
            if len(mesh.material_slots) == 1 and part["slot"] not in ("body", "helmet"):
                values, _ = read_material(source)
                if is_glow(values) and values.get("DoubleSided") == "1":
                    show_both_sides(mesh)
        slots.setdefault(part["slot"], []).extend(new)
    if job["parts"][0]["file"].stem == "YareliDeluxeBody_skel":  # measured on this body
        calm_armpits(slots[job["parts"][0]["slot"]])
    # The 1999 Scaldra have a shorter spine. Its top bone is their chest, by the usual name.
    if "GAME_C1_SPINE5" not in rig.data.bones and "GAME_C1_SPINE3" in rig.data.bones:
        rig.data.bones["GAME_C1_SPINE3"].name = "GAME_C1_SPINE5"
    whole_hands = any(part.get("full_hands") for part in job["parts"])
    limbs_first(rig)
    percent = read_shape() if job.get("fill_out") else FILL_AS_WRITTEN
    for swell in job.get("fill_out", []):
        try:
            fill_out(slots["body"], swell, percent)
        except (KeyError, TypeError, ValueError) as error:
            sys.exit(f"A fill_out entry is missing something: {error!r}")
    if folder:
        meshes = [m for new in slots.values() for m in new]
    else:
        meshes = [join_piece(name, new) for name, new in slots.items()]

    if whole_hands:
        slots[job["parts"][0]["slot"]][0]["full_hands"] = True

    step("Coloring")
    # Clear the names first, so each material can take its own.
    for mat in bpy.data.materials:
        mat.name = "unused"
    textures, picked = None if picker_only else out / "textures", {}
    for (source, group), (mat, user) in sorted(recipes.items(), key=lambda r: (r[0][0].stem, r[0][1])):
        mat.name = source.stem
        try:
            try:
                paths, glow, picker = bake_textures(source, textures, job["colours"], group)
            except (KeyError, ValueError, IndexError) as error:
                traceback.print_exc()
                print(f"MISSING VALUE: {source.stem} | {error!r}", flush=True)
                paths, glow, picker = bake_textures(source, textures, job["colours"], group, plain=True)
        except (KeyError, ValueError, IndexError) as error:
            traceback.print_exc()
            sys.exit(f"{source.stem} on {user} has colors this script does not understand: {error!r}")
        except SystemExit as error:
            sys.exit(f"{error} (part: {user})")
        if picker.pop("fixed", False):
            print(f"FIXED COLOR: {user} | {source.stem}")
        if paths:
            build_material(mat, paths, glow, picker["fade"], picker["cut_out"])
        picked[mat] = picker
    for decal in job["decals"]:
        try:
            paths, glow, picker, alpha = bake_decal(decal, job["export_root"], textures)
            mesh = make_decal(rig, slots["body"][0], decal, alpha)
        except (KeyError, TypeError) as error:
            sys.exit(f"Decal '{decal['name']}' is missing something: {error!r}")
        mat = bpy.data.materials.new(decal["name"])
        if paths:
            build_material(mat, paths, glow, True)
        mesh.data.materials.append(mat)
        attach(mesh, rig)
        meshes.append(mesh)
        picked[mat] = picker
    for mat in list(bpy.data.materials):
        if mat not in picked:
            bpy.data.materials.remove(mat)

    step("Fitting the triangle budget")
    for mesh in meshes:
        # Raw exporter data; some avatar shaders would show it as colour.
        for name in [a.name for a in mesh.data.color_attributes]:
            mesh.data.attributes.remove(mesh.data.attributes[name])
    fit_budget(meshes, job["budget"], job["simplify_first"], job["keep_at_least"])
    for mesh in meshes:
        smooth_shading(mesh)

    step("Writing the color picker")
    write_picker(meshes, picked, out, job["colours"], job["name"], job["export_root"])
    write_slider(meshes, picked, out, job["colours"], job["name"], percent)
    if not picker_only:  # the picker keeps them, so another color can bring them back
        drop_unlit(meshes, picked, job["colours"])
        recipes = {key: value for key, value in recipes.items() if value[0] in picked}
    if live_recipe and not picker_only:
        live_recipe.write(sys.modules[__name__], sorted(recipes, key=lambda r: (r[0].stem, r[1])), job["colours"], out)
    if not picker_only:
        nebula.write(out)
    if moving_parts and not picker_only:
        step("Finding the parts that hang or sway")
        bpy.context.view_layer.update()
        try:
            moving_parts.write(rig, meshes, picked, out, job["colours"], job["name"], half_map, EXTRA_BONES)
        except Exception:  # the model itself is fine without this
            traceback.print_exc()
            print("CHECK the hanging parts could not be worked out, so Unity will leave them still.")
    for mesh in meshes:
        for name in [kept.name for kept in pushes_of(mesh.data)]:
            mesh.data.attributes.remove(mesh.data.attributes[name])
    if picker_only:
        if not PICKER_TEMPLATE.is_file():
            sys.exit(f"{PICKER_TEMPLATE.name} must be beside the script to make a color picker.")
        print("Done.")
        return

    if job.get("join"):
        step("Joining everything into one mesh")
        meshes = [join_all(meshes, job["decals"])]
    step("Saving the .blend and .fbx")
    print(f"Bones: {len(rig.data.bones)}")
    name = job.get("file_name", job["name"]) + "_avatar"
    bpy.ops.file.pack_all()
    bpy.ops.wm.save_as_mainfile(filepath=str(out / f"{name}.blend"))
    bpy.ops.export_scene.fbx(
        filepath=str(out / f"{name}.fbx"),
        object_types={"ARMATURE", "MESH"},
        add_leaf_bones=False,
        apply_scale_options="FBX_SCALE_ALL",
        path_mode="COPY",
        embed_textures=True,
    )
    for file in (out / f"{name}.blend", out / f"{name}.fbx"):
        if not file.is_file() or not file.stat().st_size:
            sys.exit(f"{file.name} was not written.")
    print(f"Meshes: {len(meshes)}")
    print(f"Materials: {len({s.material for m in meshes for s in m.material_slots})}")
    print("Done.")


if __name__ == "__main__":
    try:
        main()
    except SystemExit as error:
        if error.code not in (None, 0):
            print("PROBLEM: " + " ".join(str(error.code).split()), flush=True)
            sys.exit(1)
    except Exception as error:
        traceback.print_exc()
        print("PROBLEM: The Blender step stopped unexpectedly: "
              + " ".join(str(error).split()), flush=True)
        sys.exit(1)
