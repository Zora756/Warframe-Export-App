"""The Blender step of the app: avatar_prep.py, plus moved pieces.

Runs avatar_prep.py as it is and adds two things to it:
- a part with "move" (metres: right, back, up) is shifted by that much;
- the picker page keeps each accessory apart, so it can be moved there too.
"""
import base64
import json
import sys
import traceback
import importlib.util
from pathlib import Path

import numpy as np
from mathutils import Matrix, Vector

JOB = json.loads(Path(sys.argv[sys.argv.index("--job") + 1]).read_text(encoding="utf-8"))
PREP = Path(JOB["prep"])
spec = importlib.util.spec_from_file_location("avatar_prep", PREP)
prep = importlib.util.module_from_spec(spec)
sys.modules["avatar_prep"] = prep  # live_recipe.py looks it up by name
spec.loader.exec_module(prep)

SIDED = ("shoulders", "legs", "badges")
OWN_PIECES = {"left_badge": "badges_left", "right_badge": "badges_right"}  # fitted pictures, by slot
now = {"part": None, "bones": set()}
axes = {}  # piece -> which way one whole slider goes, for pieces with their own directions

flat = {}  # sigil -> its middle, right, up and facing, for turning it live in the picker
real_import, real_placement, real_match = prep.import_part, prep.placement, prep.match_pose
real_bake_decal, real_make_decal = prep.bake_decal, prep.make_decal


def turn_outward(data):
    """The extractor reads the Orokin-era Grineer inside out: every face looks inward,
    which Blender shows anyway but Unity does not. A negative volume tells."""
    volume = sum(data.vertices[p.vertices[0]].co.dot(data.vertices[p.vertices[i]].co.cross(data.vertices[p.vertices[i + 1]].co))
                 for p in data.polygons for i in range(1, len(p.vertices) - 1))
    if volume < 0:
        data.flip_normals()


def import_part(rig, part):
    now["part"] = part
    rig, meshes = real_import(rig, part)
    if "TauPrequelGrineer" in str(part["file"]):
        for mesh in meshes:
            turn_outward(mesh.data)
    now["bones"] = now["bones"] or set(rig.data.bones.keys())  # the body's own
    return rig, meshes


def placement(rig, model):
    place = real_placement(rig, model)
    if model["bone"] not in now["bones"]:
        return place  # hangs from a piece that has already been moved
    if model.get("slider"):  # moved along its bone's directions, by its position
        turn = (rig.data.bones[model["bone"]].matrix_local
                @ rig.data.bones[prep.ROOT_BONE].matrix_local.inverted() @ prep.GAME_TO_BLENDER).to_3x3()
        axes[model["piece"]] = [list(turn @ Vector(way)) for way in model["slider"]]
    return Matrix.Translation(model.get("move", (0, 0, 0))) @ place


def match_pose(rig, part_rig, mesh):
    real_match(rig, part_rig, mesh)
    move = Vector(now["part"].get("move", (0, 0, 0)))
    if move.length:
        for v in mesh.data.vertices:
            v.co += move


def bake_decal(decal, root, out):
    if chosen_spot(decal).get("color"):
        decal = {**decal, "colour": chosen_spot(decal)["color"], "own_colours": False}
        decal.pop("trim", None)
    return real_bake_decal(decal, root, out)


def chosen_spot(decal):
    return JOB.get("places", {}).get(OWN_PIECES.get(decal["name"], decal["name"]), {})


def make_decal(rig, body, decal, alpha):
    """Lay a sigil where the game's projector would, moved, sized and turned as chosen."""
    decal, spot, surface = dict(decal), chosen_spot(decal), body
    if "place" in decal:
        model = {**decal["place"], "id": decal["name"]}
        at = real_placement(rig, {**model, "local": prep.own_offset(model)})
        # The projector looks along one of its own directions: the one that leaves the body.
        out = Vector((0, -1 if decal["name"] == "front_sigil" else 1, 0))
        ways = [at.to_3x3() @ Vector(w) for w in ((1, 0, 0), (0, 1, 0), (0, 0, 1))]
        way = max(ways, key=lambda w: abs(w.dot(out))).normalized()
        way = way if way.dot(out) > 0 else -way
        reach = decal["reach"]
        decal.update(centre=list(at.translation + way * reach / 2), facing=list(way), depth=reach / 2)
        surface = with_chest(body)
    step = Vector(((spot.get("x", 0.5) - 0.5) * 0.2, 0, (0.5 - spot.get("y", 0.5)) * 0.2))
    decal["centre"] = list(Vector(decal["centre"]) + step)
    decal["width"] *= spot.get("size", 1)
    decal["turn"] = spot.get("turn", 0)
    facing = Vector(decal["facing"]).normalized()
    side = Vector((0, 0, 1)).cross(facing).normalized()
    flat[OWN_PIECES.get(decal["name"], decal["name"])] = [list(v) for v in (decal["centre"], side, facing.cross(side), facing)]
    try:
        return real_make_decal(rig, surface, decal, alpha)
    finally:
        if surface is not body:
            prep.bpy.data.objects.remove(surface)


def with_chest(body):
    """A copy of the body wearing its chest piece, because the game's sigils lie on top of that too."""
    chest = prep.bpy.data.objects.get("chest")
    if chest is None:
        return body
    copies = []
    for mesh in (body, chest):
        copy = mesh.copy()
        copy.data = mesh.data.copy()
        prep.bpy.context.scene.collection.objects.link(copy)
        copies.append(copy)
    prep.select_only(*copies)
    prep.bpy.ops.object.join()
    return copies[0]


def sides(shape):
    """Split a picker shape into its left and right half (her left is +x)."""
    points = np.frombuffer(base64.b64decode(shape["p"]), "<f4").reshape(-1, 3)
    faces = np.frombuffer(base64.b64decode(shape["i"]), "<u4").reshape(-1, 3)
    left = points[faces][:, :, 0].mean(1) > 0
    for side, chosen in (("left", faces[left]), ("right", faces[~left])):
        if len(chosen):
            yield side, {"i": base64.b64encode(chosen.tobytes()).decode(), "count": chosen.size}


def write_picker(meshes, picked, out, chosen, name, root):
    if not prep.PICKER_TEMPLATE.is_file():
        print(f"No {prep.PICKER_TEMPLATE.name} beside the script, so no color picker was made.")
        return
    page = prep.PICKER_TEMPLATE.read_text(encoding="utf-8")
    parts, seen = [], set()
    for mat, picker in picked.items():
        first = None  # later parts with this material borrow its pictures
        for mesh in meshes:
            if not any(s.material == mat for s in mesh.material_slots):
                continue
            shape = prep.picker_shape([mesh], mat)
            if not shape["count"]:
                continue
            halves = ([(f"{mesh.name}_{side}", {**shape, **half}) for side, half in sides(shape)]
                      if mesh.name in SIDED else [(OWN_PIECES.get(mesh.name, mesh.name), shape)])
            for piece, geometry in halves:
                seen.add(piece)
                if first is None:
                    first = len(parts)
                    parts.append({**picker, **geometry, "piece": piece})
                else:
                    parts.append({"like": first, **geometry, "piece": piece})
    model = {"name": name or "Warframe", "chosen": chosen, "parts": parts,
             "sky": prep.nebula.sample(prep, Path(root)),
             "palettes": JOB.get("palettes", []), "places": JOB.get("places", {}), "axes": axes, "flat": flat,
             "movable": [p for p in JOB.get("movable", []) if p in seen]}
    marker = "/*MODEL*/null"
    if page.count(marker) != 1:
        sys.exit(f"{prep.PICKER_TEMPLATE.name} is damaged.")
    text = ("(m=>{m.parts=m.parts.map(p=>p.like===undefined?p:{...m.parts[p.like],...p});return m})("
            + json.dumps(model) + ")")
    (out / JOB.get("picker", "colour_picker.html")).write_text(page.replace(marker, text), encoding="utf-8")
    print("Color picker written.")


real_bake_packed = prep.bake_packed


def bake_packed(name, root, values, textures, pack_key, mask_key=None):
    """The Orokin-era Grineer are painted: the game lays each tint over a picture
    (colour = tint x 2 x picture), which avatar_prep leaves out. Only their materials change."""
    look = real_bake_packed(name, root, values, textures, pack_key, mask_key)
    painted = textures.get("DiffuseMap", "")
    if "/TauPrequelGrineer/" in painted and values.get("DIFFUSE_MAP") == "1":
        files = prep.load_maps(name, root, textures, ["DiffuseMap"], values)
        picture = prep.resize(prep.load_pixels(files["DiffuseMap"]), look["colour"].shape[0])[..., :3]
        look["colour"] = np.clip(look["colour"] * 2 * prep.from_srgb(picture), 0, 1).astype(np.float32)
    return look


prep.bake_packed = bake_packed
prep.import_part, prep.placement, prep.match_pose = import_part, placement, match_pose
prep.bake_decal, prep.make_decal = bake_decal, make_decal
prep.write_picker = write_picker

def is_eradicator():
    return any("LasrianGoonadierBody_skel" in str(p["file"]) for p in JOB["parts"])


def grenade_middles(data):
    """For each grenade vertex, the middle of its piece, so a grenade moves as one and keeps its shape."""
    link = {}

    def top(v):
        while link.setdefault(v, v) != v:
            link[v] = link[link[v]]
            v = link[v]
        return v

    for face in data.polygons:
        if "Grenade" in data.materials[face.material_index].name:
            for v in face.vertices[1:]:
                link[top(v)] = top(face.vertices[0])
    pieces = {}
    for v in list(link):
        pieces.setdefault(top(v), []).append(v)
    return {v: sum((data.vertices[n].co for n in piece), data.vertices[piece[0]].co * 0) / len(piece)
            for piece in pieces.values() for v in piece}


def ride_thighs(rig, meshes):
    """His front flaps lie close around thick legs, and physics alone lets a raised leg
    split them. So what hangs on the front flap bones mostly turns with the thighs."""
    def front(name):
        bone = rig.data.bones.get(name)
        while bone:
            if "FRONTCLOTH" in bone.name or bone.name in ("GAME_L1_SIDECLOTH1", "GAME_R1_SIDECLOTH1"):
                return True
            bone = bone.parent
        return False

    hip = rig.data.bones["GAME_L1_LEG1"].head_local.z
    for mesh in meshes:
        flaps = {g.index for g in mesh.vertex_groups if front(g.name)}
        if not flaps:
            continue
        thighs = {side: mesh.vertex_groups.get(f"GAME_{side}1_LEG1")
                  or mesh.vertex_groups.new(name=f"GAME_{side}1_LEG1") for side in "LR"}
        middles = grenade_middles(mesh.data)
        for vertex in mesh.data.vertices:
            at = middles.get(vertex.index, vertex.co)
            held = [(g.group, g.weight) for g in vertex.groups if g.group in flaps and g.weight > 0]
            down = min(1.0, max(0.0, (hip + 0.03 - at.z) / 0.2))  # none at the waist
            share = 0.92 * down * down * (3 - 2 * down)
            if not held or not share:
                continue
            for group, weight in held:
                mesh.vertex_groups[group].add([vertex.index], weight * (1 - share), "REPLACE")
            moved = sum(weight for _, weight in held) * share
            left = min(1.0, max(0.0, 0.5 + at.x / 0.16))  # the middle goes with both
            for side, part in (("L", left), ("R", 1 - left)):
                if part:
                    thighs[side].add([vertex.index], moved * part, "ADD")


def solid_legs():
    """Make his leg shapes as big as his legs, and let the flaps swing far."""
    file = Path(JOB["output"]) / "moving_parts.json"
    moving = json.loads(file.read_text(encoding="utf-8"))
    for shape in moving["shapes"]:
        shape["radius"] = {"thigh": 0.125, "shin": 0.11}.get(shape["name"].split()[0], shape["radius"])
    for part in moving["parts"]:
        if part["kind"] == "skirt":
            part["limit"] = 100.0
    file.write_text(json.dumps(moving, indent=1), encoding="utf-8")


if is_eradicator() and prep.moving_parts:
    real_write_parts = prep.moving_parts.write

    def write_parts(rig, meshes, *rest):
        real_write_parts(rig, meshes, *rest)
        ride_thighs(rig, meshes)

    prep.moving_parts.write = write_parts

try:
    prep.main()
    if is_eradicator() and "--picker-only" not in sys.argv:
        solid_legs()
except SystemExit as error:
    if error.code not in (None, 0):
        print("PROBLEM: " + " ".join(str(error.code).split()), flush=True)
        sys.exit(1)
except Exception as error:
    traceback.print_exc()
    print(f"PROBLEM: The Blender step stopped unexpectedly: {error!r}", flush=True)
    sys.exit(1)
