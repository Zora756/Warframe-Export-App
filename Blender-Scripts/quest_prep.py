"""Makes a Quest and phone version of a finished export.

blender --background <name>_avatar.blend --python quest_prep.py -- <export folder> <out folder> [medium|poor]

The export is only read. The out folder gets the same kinds of files as an export
(.blend, .fbx, moving_parts.json, textures), so the Unity tools can take it in:
one mesh, one material with one set of pictures, fewer triangles and swaying bones.
Hands and forearms stay at full detail unless they alone would take more than 6,000 of the
triangles (40% of the limit); Allowed for Quest and phones only.
"""
import json
import math
import re
import struct
import sys
import zlib
from pathlib import Path

import bpy
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import avatar_prep as prep  # for its way of simplifying around full hands

# VRChat's mobile limits, from its performance rank page (October 2026)
LIMITS = {"medium": dict(triangles=15000, bones=150, parts=6, moving=32, shapes=8, checks=32),
          "poor": dict(triangles=20000, bones=150, parts=8, moving=64, shapes=16, checks=64)}
ATLAS = 2048
PAD = 4
ADDED_BY_UNITY = 5  # the clean hip, thigh and shin bones
MAPS = {"BaseColor": (0, 0, 0, 1), "Normal": (0.5, 0.5, 1, 1), "Emission": (0, 0, 0, 1),
        "MetallicSmoothness": (0, 0, 0, 0.5)}


def say(text):
    print("QUEST " + text, flush=True)


def tris(mesh):
    mesh.data.calc_loop_triangles()
    return len(mesh.data.loop_triangles)


# --- Points and the bones that move them ---------------------------------

def main_bones(mesh):
    """For every point, the name of the bone that moves it most."""
    names = [g.name for g in mesh.vertex_groups]
    out = []
    for v in mesh.data.vertices:
        top = max(v.groups, key=lambda g: g.weight, default=None)
        out.append(names[top.group] if top and top.weight > 0 else "")
    return out


def fold(mesh, moves):
    """Hand the weight of each bone in `moves` to another one."""
    groups = mesh.vertex_groups

    def final(name):
        while name in moves:
            name = moves[name]
        return name

    index = {g.index: g.name for g in groups}
    add = {}
    for v in mesh.data.vertices:
        for g in v.groups:
            if index[g.group] in moves and g.weight > 0:
                key = (v.index, final(index[g.group]))
                add[key] = add.get(key, 0) + g.weight
    for (vertex, name), weight in add.items():
        (groups.get(name) or groups.new(name=name)).add([vertex], weight, "ADD")
    for name in moves:
        if name in groups:
            groups.remove(groups[name])


def remove_bones(rig, names):
    """Unity would still swing a bone that moves nothing, and VRChat would count it."""
    prep.select_only(rig)
    bpy.ops.object.mode_set(mode="EDIT")
    bones = rig.data.edit_bones
    for name in names:
        if name in bones:
            bones.remove(bones[name])  # anything below moves up to the parent
    bpy.ops.object.mode_set(mode="OBJECT")


def delete_faces(mesh, doomed):
    import bmesh
    work = bmesh.new()
    work.from_mesh(mesh.data)
    work.faces.ensure_lookup_table()
    bmesh.ops.delete(work, geom=[work.faces[i] for i in doomed], context="FACES")
    work.to_mesh(mesh.data)
    work.free()


# --- Pictures -------------------------------------------------------------

def load(path):
    """A picture's stored values, rows from the bottom, with no colour changes."""
    image = bpy.data.images.load(str(path))
    image.colorspace_settings.name = "Non-Color"
    image.alpha_mode = "CHANNEL_PACKED"
    w, h = image.size
    pixels = np.empty(w * h * 4, np.float32)
    image.pixels.foreach_get(pixels)
    bpy.data.images.remove(image)
    return pixels.reshape(h, w, 4)


def write_png(path, pixels, alpha):
    data = (np.clip(pixels[::-1, :, :4 if alpha else 3], 0, 1) * 255 + 0.5).astype(np.uint8)
    h, w, n = data.shape
    rows = b"".join(b"\0" + row.tobytes() for row in data)

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6 if alpha else 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(rows, 6)) + chunk(b"IEND", b""))


def pictures_of(material, folder):
    """The export's pictures for a material, by the same naming rule Unity uses."""
    names = [p.name[:-len("_BaseColor.png")] for p in folder.glob("*_BaseColor.png")]
    for name in sorted(names, key=len, reverse=True):
        if name.lower() in material.lower():
            return name
    sys.exit(f"There are no pictures for the material {material}.")


def picture_file(folder, name, kind):
    """One of a material's pictures. A nebula somebody chose is left out here, so its plain color shows."""
    if (folder / f"{name}_PlainColor.png").is_file():
        kind = {"BaseColor": "PlainColor", "MetallicSmoothness": "PlainMetallicSmoothness", "Emission": "PlainEmission"}.get(kind, kind)
    return folder / f"{name}_{kind}.png"


def sample(source, box, width, height):
    """The part `box` (in picture coordinates, may repeat) of a picture, at a new size."""
    h, w = source.shape[:2]
    u0, v0, u1, v1 = box
    # Averaging a few spots for each new pixel keeps fine detail from sparkling.
    n = max(1, min(4, math.ceil(max((u1 - u0) * w / width, (v1 - v0) * h / height))))
    xs = np.floor((u0 + (np.arange(width * n) + 0.5) / (width * n) * (u1 - u0)) * w).astype(int) % w
    ys = np.floor((v0 + (np.arange(height * n) + 0.5) / (height * n) * (v1 - v0)) * h).astype(int) % h
    total = 0
    for dy in range(n):
        total = total + sum(source[ys[dy::n]][:, xs[dx::n]] for dx in range(n))
    return total / (n * n)


def shelves(sizes):
    """Places for rectangles in the atlas, or None if they don't fit."""
    places, x, y, tall = [None] * len(sizes), 0, 0, 0
    for i in sorted(range(len(sizes)), key=lambda i: -sizes[i][1]):
        w, h = sizes[i][0] + 2 * PAD, sizes[i][1] + 2 * PAD
        if x + w > ATLAS:
            x, y, tall = 0, y + tall, 0
        if x + w > ATLAS or y + h > ATLAS:
            return None
        places[i] = (x + PAD, y + PAD)
        x, tall = x + w, max(tall, h)
    return places


def face_uvs(mesh):
    layer = mesh.data.uv_layers[0].data
    uv = np.empty(len(layer) * 2, np.float32)
    layer.foreach_get("uv", uv)
    return uv.reshape(-1, 2)


def drop_holes(mesh, folder):
    """Mobile shaders are solid only, so faces that show nothing have to go."""
    uv, doomed, pictures = face_uvs(mesh), [], {}
    spread = np.array([(i, j, 9 - i - j) for i in range(10) for j in range(10 - i)]) / 9  # spots all over
    for face in mesh.data.polygons:
        name = pictures_of(mesh.data.materials[face.material_index].name, folder)
        if name not in pictures:
            pictures[name] = load(folder / f"{name}_BaseColor.png")[:, :, 3]
        alpha = pictures[name]
        if alpha.min() > 0.5:
            continue
        corners = uv[list(face.loop_indices)]
        spots = np.vstack([spread @ corners[[0, i, i + 1]] for i in range(1, len(corners) - 1)])
        h, w = alpha.shape
        if alpha[np.floor(spots[:, 1] * h).astype(int) % h, np.floor(spots[:, 0] * w).astype(int) % w].mean() < 0.25:
            doomed.append(face.index)
    if doomed:
        delete_faces(mesh, doomed)
        say(f"Removed {len(doomed)} faces that are mostly see-through")


def make_atlas(mesh, folder, out, name):
    """One set of pictures for the whole mesh, with each material's used area in it."""
    uv = face_uvs(mesh).copy()
    faces = {}
    for face in mesh.data.polygons:
        material = mesh.data.materials[face.material_index].name
        faces.setdefault(pictures_of(material, folder), []).append(face)
    pieces = []
    for picture, mine in faces.items():
        loops, area, flat = [], 0.0, 0.0
        for face in mine:
            index = list(face.loop_indices)
            uv[index] -= np.floor(uv[index].min(0) + 1e-4)  # bring repeats back to one place
            c = uv[index]
            flat += 0.5 * abs(np.dot(c[:, 0], np.roll(c[:, 1], 1)) - np.dot(c[:, 1], np.roll(c[:, 0], 1)))
            area += face.area
            loops += index
        low, high = uv[loops].min(0), uv[loops].max(0)
        source = load(folder / f"{picture}_BaseColor.png")
        size = np.array([source.shape[1], source.shape[0]])
        pieces.append(dict(picture=picture, loops=loops, low=low, span=np.maximum(high - low, 1 / size),
                           native=size, density=math.sqrt(area / max(flat, 1e-6))))

    def sizes(sharp):  # pixels per metre, never finer than the game's own picture
        return [np.clip(p["span"] * p["density"] * sharp, 8, np.minimum(p["span"] * p["native"], ATLAS - 2 * PAD))
                .clip(8).astype(int) for p in pieces]

    least, most = 1.0, 100000.0
    for _ in range(40):
        middle = math.sqrt(least * most)
        least, most = (middle, most) if shelves(sizes(middle)) else (least, middle)
    chosen = sizes(least)
    places = shelves(chosen)
    if places is None:
        sys.exit("The pictures don't fit into one.")

    for kind, blank in MAPS.items():
        sheet = np.empty((ATLAS, ATLAS, 4), np.float32)
        sheet[:] = blank
        found = False
        for piece, (w, h), (x, y) in zip(pieces, chosen, places):
            path = picture_file(folder, piece["picture"], kind)
            if not path.is_file():
                continue
            found = True
            step = piece["span"] / (w, h) * PAD  # a border, so neighbours don't bleed in
            low, high = piece["low"] - step, piece["low"] + piece["span"] + step
            sheet[y - PAD:y + h + PAD, x - PAD:x + w + PAD] = sample(
                load(path), (low[0], low[1], high[0], high[1]), w + 2 * PAD, h + 2 * PAD)
        if found:
            write_png(out / f"{name}_{kind}.png", sheet, kind == "MetallicSmoothness")

    for piece, (w, h), (x, y) in zip(pieces, chosen, places):
        uv[piece["loops"]] = ((uv[piece["loops"]] - piece["low"]) / piece["span"] * (w, h) + (x, y)) / ATLAS
    layers = mesh.data.uv_layers
    layers[0].data.foreach_set("uv", uv.astype(np.float32).ravel())
    while len(layers) > 1:
        layers.remove(layers[-1])
    material = bpy.data.materials.new(name)
    mesh.data.materials.clear()
    mesh.data.materials.append(material)
    for face in mesh.data.polygons:
        face.material_index = 0
    say(f"One {ATLAS} picture from {len(pieces)} materials")


# --- Swaying parts -------------------------------------------------------

def choose_movement(movement, mesh, rig, limits):
    """Fits the swaying parts into the limits: first a little for each, biggest first, then more.

    A strand without physics of its own follows its nearest neighbor that has it.
    """
    count = {}
    for bone in main_bones(mesh):
        count[bone] = count.get(bone, 0) + 1

    def size(part):
        return sum(count.get(b, 0) for s in part["strands"] for b in s["bones"])

    def groups(part):
        out = {}
        for strand in part["strands"]:
            out.setdefault(strand["hangsFrom"], []).append(strand)
        return out

    def chosen(part, many, joints):
        """Up to `many` evenly spaced strands for each bone they hang from, with up to `joints` joints."""
        out = []
        for strands in groups(part).values():
            n = min(many, len(strands))
            for i in range(n):
                strand = strands[int((i + 0.5) * len(strands) / n)]
                step = max(1, math.ceil(len(strand["bones"]) / joints))
                out.append((strand, strand["bones"][::step]))
        return out

    def cost(taken):
        """Physics parts and moving bones: an empty on top of each set, every joint and each end."""
        roots = {(number, s["hangsFrom"]) for number, (many, joints) in taken.items()
                 for s in movement["parts"][number]["strands"]}
        bones = sum(len(chain) + 1 for number, how in taken.items()
                    for _, chain in chosen(movement["parts"][number], *how))
        return len(roots), len(roots) + bones

    def fits(taken):
        parts, moving = cost(taken)
        return parts <= limits["parts"] and moving <= limits["moving"]

    order = sorted((n for n, p in enumerate(movement["parts"])
                    if p["kind"] != "still" and p["show"] != "never" and p["strands"]),
                   key=lambda n: -size(movement["parts"][n]))
    taken = {}
    for number in order:
        if fits({**taken, number: (1, 1)}):
            taken[number] = (1, 1)
    changed = True
    while changed:
        changed = False
        for number in list(taken):
            many, joints = taken[number]
            for more in sorted([(many + 1, joints), (many, joints + 1)], key=sum):
                before = chosen(movement["parts"][number], many, joints)
                if len(sum((c for _, c in chosen(movement["parts"][number], *more)), [])) > \
                        len(sum((c for _, c in before), [])) and fits({**taken, number: more}):
                    taken[number], changed = more, True
                    break

    moves, checks, shapes = {}, 0, set()
    for number, part in enumerate(movement["parts"]):
        if not part["strands"] or part["show"] == "never":
            continue
        if number not in taken:
            if part["kind"] != "still":
                say(f"Holds still: {part['name']}")
            part["kind"] = "still"
            if part["show"] == "always":  # needs no bones of its own
                for strand in part["strands"]:
                    moves.update({bone: strand["hangsFrom"] for bone in strand["bones"]})
                part["strands"] = []
            continue
        picked = chosen(part, *taken[number])
        for strand in part["strands"]:
            nearest, chain = min((p for p in picked if p[0]["hangsFrom"] == strand["hangsFrom"]),
                                 key=lambda p: (rig.data.bones[p[0]["root"]].head_local
                                                - rig.data.bones[strand["root"]].head_local).length)
            for i, bone in enumerate(strand["bones"]):
                target = chain[i * len(chain) // len(strand["bones"])]
                if bone != target:
                    moves[bone] = target
        was = sum(len(s["bones"]) for s in part["strands"])
        for strand, chain in picked:
            strand["bones"] = chain
        part["strands"] = [strand for strand, _ in picked]
        now = sum(len(c) for _, c in picked)
        if now < was:
            say(f"Fewer swaying bones: {part['name']}, {was} to {now}")
    for number in sorted(taken, key=order.index):
        part = movement["parts"][number]
        touched = {t for s in part["strands"] for t in s.get("touches") or []}
        need = sum((len(s["bones"]) + 1) * len(s.get("touches") or []) for s in part["strands"])  # ends count
        if len(shapes | touched) <= limits["shapes"] and checks + need <= limits["checks"]:
            shapes |= touched
            checks += need
        else:
            for strand in part["strands"]:
                strand["touches"] = []
    parts, moving = cost({n: (999, 999) for n in taken})
    say(f"Swaying: {parts} physics parts, {moving} moving bones, {len(shapes)} body shapes, {checks} checks")
    return moves

def hand_points(mesh):
    """The points full hands protect, chosen the same way the export's own step does."""
    bones = {g.index for g in mesh.vertex_groups if re.fullmatch(prep.FOREARM_BONES.format("[LR]"), g.name)}
    return {v.index for v in mesh.data.vertices if sum(g.weight for g in v.groups if g.group in bones) > 0.5}


def hand_triangles(mesh):
    mine = hand_points(mesh)
    mesh.data.calc_loop_triangles()
    return sum(all(v in mine for v in t.vertices) for t in mesh.data.loop_triangles)


def trim_hands(mesh, most):
    """Simplifies only the hands and forearms, down to about `most` triangles."""
    spare = mesh.vertex_groups.new(name="May be simplified")
    spare.add(list(hand_points(mesh)), 1, "REPLACE")
    prep.select_only(mesh)
    dec = mesh.modifiers.new("Decimate", "DECIMATE")
    dec.ratio = (tris(mesh) - hand_triangles(mesh) + most) / tris(mesh)
    dec.vertex_group = spare.name
    dec.use_collapse_triangulate = True
    bpy.ops.object.modifier_move_to_index(modifier=dec.name, index=0)
    bpy.ops.object.modifier_apply(modifier=dec.name)
    mesh.vertex_groups.remove(mesh.vertex_groups["May be simplified"])


def riders(rig, movement):
    """Loose bones under a swaying bone would be swung and counted too: their points join it instead."""
    swaying = {b for p in movement["parts"] if p["kind"] != "still" and p["show"] != "never"
               for s in p["strands"] for b in s["bones"]}
    named = {b for p in movement["parts"] for s in p["strands"] for b in s["bones"] + [s["hangsFrom"]]}
    return {bone.name: bone.parent.name for bone in rig.data.bones
            if bone.name not in named and any(a.name in swaying for a in bone.parent_recursive)}


def main():
    args = sys.argv[sys.argv.index("--") + 1:]
    source, out = Path(args[0]).resolve(), Path(args[1]).resolve()
    rank = (args[2] if len(args) > 2 else "medium").lower()
    limits = LIMITS[rank]
    if source == out:
        sys.exit("The Quest version needs a folder of its own.")
    choices = source / "my_movement.json"
    if not (choices.is_file() or (source / "moving_parts.json").is_file()):
        sys.exit("This export is too old for a Quest version. Export the warframe again first.")
    movement = json.loads((choices if choices.is_file() else source / "moving_parts.json").read_text("utf-8-sig"))
    name = movement["name"] + " Quest"

    rig = next(o for o in bpy.data.objects if o.type == "ARMATURE")
    meshes = [o for o in bpy.data.objects if o.type == "MESH"]
    before = sum(map(tris, meshes))
    if len(meshes) > 1:
        prep.select_only(meshes[0], *meshes[1:])
        bpy.ops.object.join()
    mesh = meshes[0]
    mesh.name = "Body"

    # A phone avatar may have two meshes: the body and one part with a menu button.
    count = {}
    for bone in main_bones(mesh):
        count[bone] = count.get(bone, 0) + 1
    buttons = sorted((p for p in movement["parts"] if p["show"] not in ("always", "never")),
                     key=lambda p: -sum(count.get(b, 0) for s in p["strands"] for b in s["bones"]))
    for part in buttons[1:]:
        part["show"] = "never"
        say(f"Left off, only one menu button fits: {part['name']}")
    hidden = {b for p in movement["parts"] if p["show"] == "never" for s in p["strands"] for b in s["bones"]}
    if hidden:
        top = main_bones(mesh)
        delete_faces(mesh, [f.index for f in mesh.data.polygons
                            if sum(top[v] in hidden for v in f.vertices) * 2 > len(f.vertices)])
    for part in movement["parts"]:
        if part["show"] == "never":
            part["strands"] = []
    drop_holes(mesh, source / "textures")

    moves = choose_movement(movement, mesh, rig, limits)
    for part in movement["parts"]:  # a bone that something else hangs from has to stay
        for strand in part["strands"]:
            moves.pop(strand["hangsFrom"], None)
    fold(mesh, moves)
    remove_bones(rig, moves)
    moves = riders(rig, movement)
    fold(mesh, moves)
    remove_bones(rig, moves)
    weighted = {b for b in main_bones(mesh) if b}
    used = {mesh.vertex_groups[g.group].name for v in mesh.data.vertices for g in v.groups if g.weight > 0}
    spare = len(used) + ADDED_BY_UNITY - limits["bones"]
    if spare > 0:  # fold the least used helper bones into the ones they hang from
        kept = {b for p in movement["parts"] for s in p["strands"] for b in s["bones"] + [s["hangsFrom"]]}
        helpers = [b for b in used if b not in kept and b not in weighted and rig.data.bones[b].parent]
        helpers += [b for b in used if b in weighted and b not in kept and re.search("TWIST|BLADE|ATT_", b)]
        if len(helpers) < spare:
            sys.exit(f"This warframe has {spare} bones too many for a phone avatar.")
        moves = {b: rig.data.bones[b].parent.name for b in helpers[:spare]}
        fold(mesh, moves)
        remove_bones(rig, moves)

    if tris(mesh) > limits["triangles"]:
        mesh["full_hands"] = True
        original = mesh.copy()  # its shading is copied back afterwards
        original.data = mesh.data.copy()
        hands = hand_triangles(mesh)
        say(f"Hands and forearms are {hands} of the {limits['triangles']} triangles allowed")
        if hands > 0.4 * limits["triangles"]:
            trim_hands(mesh, int(0.4 * limits["triangles"]))
            say(f"Hands and forearms simplified to {hand_triangles(mesh)}")
        for _ in range(4):
            prep.simplify(mesh, limits["triangles"] - 20)
            if tris(mesh) <= limits["triangles"]:
                break
        else:
            sys.exit(f"Could not get down to {limits['triangles']} triangles; got {tris(mesh)}.")
    else:
        original = None
        prep.select_only(mesh)
        prep.limit_bones()
    if original:
        bpy.context.scene.collection.objects.link(original)
        prep.select_only(mesh)
        transfer = mesh.modifiers.new("Shading", "DATA_TRANSFER")
        transfer.object = original
        transfer.use_loop_data = True
        transfer.data_types_loops = {"CUSTOM_NORMAL"}
        transfer.loop_mapping = "NEAREST_POLYNOR"
        bpy.ops.object.modifier_move_to_index(modifier=transfer.name, index=0)
        bpy.ops.object.modifier_apply(modifier=transfer.name)
        bpy.data.objects.remove(original)
    say(f"Triangles {before} to {tris(mesh)}")

    (out / "textures").mkdir(parents=True, exist_ok=True)
    for old in (out / "textures").glob("*.png"):
        old.unlink()
    make_atlas(mesh, source / "textures", out / "textures", name.replace(" ", ""))
    used = {mesh.vertex_groups[g.group].name for v in mesh.data.vertices for g in v.groups if g.weight > 0}
    say(f"Bones that move something: {len(used) + ADDED_BY_UNITY}")

    movement["name"] = name
    (out / "moving_parts.json").write_text(json.dumps(movement, indent=1), encoding="utf-8")
    bpy.ops.wm.save_as_mainfile(filepath=str(out / f"{name}_avatar.blend"))
    bpy.ops.export_scene.fbx(filepath=str(out / f"{name}_avatar.fbx"), object_types={"ARMATURE", "MESH"},
                             add_leaf_bones=False, apply_scale_options="FBX_SCALE_ALL")
    say("Done")


if __name__ == "__main__":
    try:
        main()
    except SystemExit as error:
        if error.code not in (None, 0):
            print("PROBLEM: " + str(error.code), flush=True)
            sys.exit(1)
    except Exception as error:
        import traceback
        traceback.print_exc()
        print(f"PROBLEM: The Quest step stopped unexpectedly: {error}", flush=True)
        sys.exit(1)
