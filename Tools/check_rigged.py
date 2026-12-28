"""Open a rigged .blend or import a .fbx, and fail if it is not a usable rig.

Run:  blender --background --factory-startup --python-exit-code 1 --python check_rigged.py -- file
"""
import math
import sys
from pathlib import Path

import bpy

path = Path(sys.argv[sys.argv.index("--") + 1]).resolve()
if path.suffix.lower() == ".blend":
    bpy.ops.wm.open_mainfile(filepath=str(path))
else:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.fbx(filepath=str(path))

rigs = [o for o in bpy.data.objects if o.type == "ARMATURE"]
meshes = [o for o in bpy.data.objects if o.type == "MESH"]
if len(rigs) != 1 or not meshes:
    sys.exit(f"{path.name}: expected one skeleton and some meshes, "
             f"found {len(rigs)} and {len(meshes)}")

bones = rigs[0].data.bones
triangles = 0
for mesh in meshes:
    if not any(m.type == "ARMATURE" and m.object == rigs[0] for m in mesh.modifiers):
        sys.exit(f"{path.name}: {mesh.name} is not attached to the skeleton")
    names = {g.index: g.name for g in mesh.vertex_groups}
    for v in mesh.data.vertices:
        if not all(math.isfinite(c) for c in v.co):
            sys.exit(f"{path.name}: {mesh.name} has broken vertex positions")
        if not any(g.weight > 0 and names[g.group] in bones for g in v.groups):
            sys.exit(f"{path.name}: {mesh.name} has vertices no bone moves")
    triangles += sum(len(p.vertices) - 2 for p in mesh.data.polygons)



def colour_images(node, seen):
    """All images that feed a node, however far back."""
    if node in seen:
        return []
    seen.add(node)
    if node.type == "TEX_IMAGE":
        return [node.image]
    return [i for s in node.inputs for link in s.links
            for i in colour_images(link.from_node, seen)]


problems = []
for mesh in meshes:
    used = {p.material_index for p in mesh.data.polygons}
    for index in used:
        mat = mesh.material_slots[index].material if index < len(mesh.material_slots) else None
        if mat is None or not mat.use_nodes:
            problems.append(f"{mesh.name} has no material")
            continue
        shader = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
        links = shader.inputs["Base Color"].links if shader else ()
        images = [i for link in links for i in colour_images(link.from_node, set())]
        if not images:
            problems.append(f"{mesh.name}: {mat.name} has no color texture")
        for image in images:
            # Reading a pixel loads the file, so a missing one is caught.
            if image is None or not image.size[0] or not len(image.pixels):
                problems.append(f"{mesh.name}: {mat.name} has a color texture that won't load")
if problems:
    sys.exit(f"{path.name}: colors missing: " + "; ".join(sorted(set(problems))))

print(f"CHECKED {path.name}: {len(meshes)} meshes, {triangles} triangles, {len(bones)} bones")
