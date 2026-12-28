"""Brings an avatar's bones and swaying parts within VRChat's Good rank.

Used by moving_parts.write(). An avatar already within the limits is left exactly as it
is. Otherwise it works in this order, stopping as soon as everything fits:
  1. drop bones that never move by themselves;
  2. rest each swaying part on fewer body shapes, to lower the collision checks;
  3. thin long ropes to fewer joints;
  4. join similar parts and neighboring strands;
  5. keep the smallest parts still.
"""
import re

GOOD = {"bones": 150, "parts": 8, "swaying": 64, "colliders": 8, "checks": 128}
# Which body shapes matter most; the last ones are given up first.
SHAPE_ORDER = ["thigh L", "thigh R", "torso", "hips", "forearm L", "forearm R",
               "upper arm L", "upper arm R", "head", "shin L", "shin R"]
MAIN_BONE = re.compile(r"GAME_[LRC]1_(HIP|SPINE|NECK|HEAD|CLAV|ARM|LEG|FINGER)\d\w*")


def moving(parts):
    return [p for p in parts if p["kind"] != "still" and p["show"] != "never" and p["strands"]]


def groups(parts):
    """The same grouping as the Unity tool: one set of physics for each."""
    found = {}
    for part in moving(parts):
        rests = part["kind"] not in ("fin", "limb")
        for strand in part["strands"]:
            key = (id(part), strand["hangsFrom"], tuple(strand["touches"]) if rests else ())
            found.setdefault(key, []).append(strand)
    return found


def joints(strand):
    """The bones of a strand, with the end marker Unity adds to a short one."""
    return len(strand["bones"]) + (len(strand["bones"]) <= 6)


def segments(strands):
    """What VRChat checks against each body shape: the pieces between joints. Where several strands
    share one root, the step from the root to each strand doesn't count."""
    return sum(map(joints, strands)) - (len(strands) if len(strands) > 1 else 0)


def counts(parts, bones):
    found = groups(parts)
    return {"bones": len(bones), "parts": len(found),
            "swaying": sum(1 + sum(map(joints, strands)) for strands in found.values()),
            "colliders": len({name for key in found for name in key[2]}),
            "checks": sum(len(key[2]) * segments(strands) for key, strands in found.items())}


def over(now, *which):
    return any(now[k] > GOOD[k] for k in which or GOOD)


class Plan:
    """parts: from moving_parts. parent and head: by bone name. bones: those that move skin."""

    def __init__(self, parts, parent, head, bones, share_of):
        self.parts, self.parent, self.head = parts, dict(parent), head
        self.bones = set(bones)
        self.share_of = share_of  # part name -> materials only it uses, or None
        self.folded = {}          # bone -> the bone that takes over its skin
        self.notes = []

    def now(self):
        return counts(self.parts, self.bones)

    def fold(self, bone, into):
        self.folded[bone] = into
        if bone in self.bones:
            self.bones.discard(bone)
            self.bones.add(into)

    def anchor(self, name):
        """The body bone that a helper bone moves with."""
        while name in self.parent and not MAIN_BONE.fullmatch(name):
            name = self.parent[name]
        if "_CLAV" in name:
            name = self.parent.get(name, name)
        return name

    # 1
    def drop_unused(self):
        if not over(self.now(), "bones"):
            return
        before = len(self.bones)
        for part in self.parts:
            if part["kind"] != "still":
                continue
            if part["show"] == "always":
                for strand in part["strands"]:
                    for bone in strand["bones"]:
                        self.fold(bone, strand["hangsFrom"])
                part["strands"] = []
            elif part["show"] == "button" and self.share_of.get(part["name"]):
                # Its own materials say which triangles it is, so it needs no bones of its own.
                part["materials"] = self.share_of[part["name"]]
                for strand in part["strands"]:
                    for bone in strand["bones"]:
                        self.fold(bone, strand["hangsFrom"])
                part["strands"] = []
        if before > len(self.bones):
            self.notes.append(f"Dropped {before - len(self.bones)} bones that never move by themselves.")

    # 2
    def fewer_shapes(self, least):
        """Takes body shapes from whichever part checks most, keeping at least this many each."""
        lost = 0
        while over(self.now(), "checks", "colliders"):
            wide = over(self.now(), "colliders")
            found = groups(self.parts)
            options = [(len(k[2]) * sum(map(joints, s)), k, s) for k, s in found.items() if len(k[2]) > least]
            if not options:
                break
            if wide:  # give up the least important shape everywhere
                drop = max({n for _, k, _ in options for n in k[2]}, key=SHAPE_ORDER.index)
                chosen = [s for _, k, s in options if drop in k[2]]
            else:
                _, key, strands = max(options, key=lambda o: o[0])
                drop, chosen = max(key[2], key=SHAPE_ORDER.index), [strands]
            for strands in chosen:
                for strand in strands:
                    strand["touches"] = [t for t in strand["touches"] if t != drop]
                    lost += 1
        if lost:
            self.notes.append("Rested swaying parts on fewer body shapes.")

    # 3
    def thin(self, least):
        """Takes one joint at a time from the longest rope."""
        taken = 0
        while over(self.now(), "bones", "swaying", "checks"):
            chains = [s for p in moving(self.parts) for s in p["strands"] if len(s["bones"]) > least]
            if not chains:
                break
            strand = max(chains, key=lambda s: (len(s["bones"]), s["length"] / len(s["bones"])))
            bones = strand["bones"]
            # The joint whose two pieces are shortest together is missed least.
            def span(i):
                after = self.head[bones[i + 1]] if i + 1 < len(bones) else strand["end"]
                return sum((a - b) ** 2 for a, b in zip(self.head[bones[i - 1]], after))
            i = min(range(1, len(bones)), key=span)
            self.fold(bones[i], bones[i - 1])
            del bones[i]
            taken += 1
        if taken:
            self.notes.append(f"Thinned long ropes by {taken} joints.")

    # 4
    def join_groups(self):
        """Strands of one part that hang from helpers of the same body bone share one set of physics."""
        if not over(self.now(), "parts", "swaying", "checks"):
            return
        for part in moving(self.parts):
            for strand in part["strands"]:
                strand["hangsFrom"] = self.anchor(strand["hangsFrom"])
            for bone in {s["hangsFrom"] for s in part["strands"]}:
                alike = [s for s in part["strands"] if s["hangsFrom"] == bone]
                common = max((s["touches"] for s in alike), key=[s["touches"] for s in alike].count)
                for strand in alike:
                    strand["touches"] = list(common)
        while len(groups(self.parts)) > GOOD["parts"]:
            # The smallest set of physics takes the settings of another on the same bone.
            options = sorted(moving(self.parts), key=size)
            pair = next(((a, b) for a in options for b in reversed(options) if a is not b and a["show"] == b["show"]
                         and {s["hangsFrom"] for s in a["strands"]} <= {s["hangsFrom"] for s in b["strands"]}), None)
            if not pair:
                break
            small, big = pair
            for strand in small["strands"]:
                strand["touches"] = list(next(s["touches"] for s in big["strands"]
                                              if s["hangsFrom"] == strand["hangsFrom"]))
            big["strands"] += small["strands"]
            small["strands"] = []
            self.notes.append(f"{small['name']} now moves like {big['name']}.")

    def join_strands(self):
        """Two neighboring strands become one, which then carries the skin of both."""
        joined = 0
        while over(self.now(), "bones", "swaying", "checks"):
            pairs = []
            for part in moving(self.parts):
                strands = part["strands"]
                for i, a in enumerate(strands):
                    for b in strands[i + 1:]:
                        if a["hangsFrom"] == b["hangsFrom"]:
                            apart = sum((x - y) ** 2 for x, y in zip(self.head[a["root"]], self.head[b["root"]])) ** 0.5
                            pairs.append((a.get("carries", 1) + b.get("carries", 1), apart, part, a, b))
            pairs = [p for p in pairs if p[1] < 0.3 and p[0] <= 3]
            if not pairs:
                break
            total, _, part, a, b = min(pairs, key=lambda p: (p[0], p[1]))
            for n, bone in enumerate(b["bones"]):
                self.fold(bone, a["bones"][min(n, len(a["bones"]) - 1)])
            a["carries"] = total
            a["radius"] = max(a["radius"], b["radius"])
            part["strands"].remove(b)
            joined += 1
        if joined:
            self.notes.append(f"Joined {joined} neighboring strands.")

    # 5
    def keep_still(self):
        while over(self.now()):
            options = moving(self.parts)
            if not options:
                break
            part = min(options, key=size)
            part.update(kind="still", floppiness=0, pull=0, spring=0, stiffness=0, gravity=0,
                        gravityFalloff=0, immobile=0, limit=0,
                        why="It is small, and keeping it still keeps the avatar in VRChat's Good rank.")
            if over(self.now(), "bones") and part["show"] == "always":
                for strand in part["strands"]:
                    for bone in strand["bones"]:
                        self.fold(bone, strand["hangsFrom"])
                part["strands"] = []
            self.notes.append(f"Kept {part['name']} still.")

    def run(self):
        if not over(self.now()):
            return self
        self.drop_unused()
        self.fewer_shapes(2)
        self.thin(3)
        self.join_groups()
        self.join_strands()
        self.thin(2)
        self.fewer_shapes(0)
        self.keep_still()
        self.parts[:] = [p for p in self.parts if p["strands"] or p.get("materials")]
        self.drop_tails()
        return self

    def drop_tails(self):
        """Removes side bones and tails under a rope, which move next to no skin but which
        Unity would count as swaying."""
        ropes = {b for p in moving(self.parts) for s in p["strands"] for b in s["bones"]}
        kept = {b for p in self.parts for s in p["strands"] for b in s["bones"]}
        for name in [n for n in self.parent if n not in kept and n not in self.folded]:
            up = self.parent[name]
            while up in self.parent and up not in ropes and up not in kept:
                up = self.parent[up]
            if up in ropes:
                self.fold(name, self.parent[name])

    def target(self, bone):
        while bone in self.folded:
            bone = self.folded[bone]
        return bone


def size(part):
    return sum(s["length"] for s in part["strands"])


def apply(bpy, rig, meshes, plan):
    """Moves the skin of folded bones to the bones that take over, then removes them."""
    gone = {b: plan.target(b) for b in plan.folded}
    if not gone:
        return
    for mesh in meshes:
        names = {g.index: g.name for g in mesh.vertex_groups}
        moved = {}
        for v in mesh.data.vertices:
            for g in v.groups:
                into = gone.get(names[g.group])
                if into and g.weight > 0:
                    moved.setdefault(into, []).append((v.index, g.weight))
        for into, list_ in moved.items():
            group = mesh.vertex_groups.get(into) or mesh.vertex_groups.new(name=into)
            for index, weight in list_:
                group.add([index], weight, "ADD")
        for group in [g for g in mesh.vertex_groups if g.name in gone]:
            mesh.vertex_groups.remove(group)
    for obj in bpy.context.selected_objects:
        obj.select_set(False)
    rig.select_set(True)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    bones = rig.data.edit_bones
    for name in gone:
        bone = bones.get(name)
        if bone:
            for child in list(bone.children):
                child.use_connect = False
                child.parent = bone.parent
            bones.remove(bone)
    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.context.view_layer.update()
