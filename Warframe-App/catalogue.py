"""Turn the game's item list into warframes, looks, helmets and accessories,
and work out which models each one is made of and where they attach."""
import re

from gamedata import absolute

SKINS = "/Lotus/Upgrades/Skins/"
SUIT = "/Lotus/Types/Game/PowerSuits/PlayerPowerSuit"
CUSTOM = "/Lotus/Types/Game/LotusSuitCustomization"
LIMB = "/Lotus/Types/Game/SuitCustomizationAttachment"
SIGIL = "/Lotus/Types/Game/LotusSigil"
MESH_TYPES = ("/EE/Types/GraphicsRes/SkeletalMesh", "/EE/Types/GraphicsRes/Mesh",
              "/EE/Types/GraphicsRes/DualColorMesh")

# Slot in this app -> the game's slot names, the colours it uses, its title.
SLOTS = {
    "shoulders": (("ArmLeft", "ArmRight"), "attachments", "Shoulders"),
    "chest": (("Chest",), "attachments", "Chest"),
    "legs": (("LegLeft", "LegRight"), "attachments", "Legs"),
    "syandana": (("Neckwear",), "syandana", "Syandana"),
    "signa": (("Crown",), "attachments", "Signa"),
    "badges": (("CustomEmblem", "EventEmblem"), "attachments", "Badges"),
}
SIDES = {"shoulders": ("ArmLeft", "ArmRight"), "legs": ("LegLeft", "LegRight"),
         "badges": ("", "")}  # chosen side by side
# Pictures laid on the body: the game's slot name, and the title here.
SIGILS = {"front_sigil": ("SigilChest", "Front sigil"), "back_sigil": ("SigilBack", "Back sigil")}


# Enemies that can be exported like a warframe: the game's type for each body.
ENEMIES = ("/Lotus/Types/Enemies/WF1999Lasrian/LasrianChemStrikeNox/LasrianChemStrikeNox1999Avatar",
           "/Lotus/Types/Enemies/Tau/Grineer/TauGrineerTrapper/EmpireTauGrineerTrapperAvatar",
           "/Lotus/Types/Enemies/WF1999Lasrian/LasrianGoonadier/LasrianGoonadier1999Avatar")

# Things a warframe's own files show and hide end with one of these.
DECORATIONS = ("/EE/Types/Engine/Decoration", "/LotusEffectDecoration")


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, (dict, list)):
        for inner in value.values() if isinstance(value, dict) else value:
            yield from strings(inner)


def side_of(piece, slot, compatible):
    """Which side a shoulder or leg piece is for: its bone says, or the slot it
    fits, or the hand it is listed under (the game's main hand is the right)."""
    found = re.search(r"_([LR])\d+_", piece["bone"])
    if found:
        return "left" if found[1] == "L" else "right"
    fits = [side for side, name in zip(("left", "right"), SIDES[slot]) if name in compatible]
    if len(fits) == 1:
        return fits[0]
    return "left" if piece.get("hand") == "OFF_HAND" else "right"


def items(value):
    return value if isinstance(value, list) else []


def group(value):
    return value if isinstance(value, dict) else {}


class Catalogue:
    def __init__(self, index, names):
        self.index, self.names = index, names
        self.frames = self._frames()
        self._sort_items()
        self._add_enemies()
        self._offered = None

    # --- Lists for the page ------------------------------------------------

    def title(self, path):
        tag, _ = self.index.get(path, "LocalizeTag")
        name = self.names.get(tag, "") if isinstance(tag, str) else ""
        name = re.sub(r"<[^>]*>|\|[A-Z_]+\|", "", name).strip()
        if name.isupper() and len(name) > 4:
            name = name.title()
        return name

    def entry(self, path):
        icon, owner = self.index.get(path, "Icon")
        return {"id": path, "name": self.title(path) or path.rsplit("/", 1)[1],
                "icon": absolute(icon, owner) if isinstance(icon, str) else ""}

    def family(self, suit):
        """The base type shared by a warframe and its Prime."""
        chain = self.index.chain(suit)
        return chain[chain.index(SUIT) - 1] if SUIT in chain[1:] else None

    def _frames(self):
        frames = {}
        for path in self.index.parent:
            if (not path.startswith("/Lotus/Powersuits/") or "/Operator/" in path
                    or "/NpcPowersuits/" in path or not self.index.is_a(path, SUIT)):
                continue
            if self.index.get(path, "MarketMode")[0] != "MM_VISIBLE" or not self.title(path):
                continue
            family = self.family(path)
            if family:
                frames[family] = {**self.entry(path), "id": family, "suit": path,
                                  "skins": [], "helmets": []}
        return frames

    def _sort_items(self):
        self.accessories = {slot: [] for slot in SLOTS}
        self.sigils = {slot: [] for slot in SIGILS}
        for path in self.index.parent:
            if path.startswith(SKINS) and self.index.is_a(path, SIGIL) and self.title(path) and self.sigil_material(path):
                fits = items(self.index.get(path, "CompatibleSlots")[0])
                for slot, (game_slot, _) in SIGILS.items():
                    if game_slot in fits:
                        self.sigils[slot].append(self.entry(path))
            if not path.startswith(SKINS) or not self.index.is_a(path, CUSTOM):
                continue
            if not self.title(path):
                continue
            slots = items(self.index.get(path, "CompatibleSlots")[0])
            weapon, owner = self.index.get(path, "Weapon")
            weapon = absolute(weapon, owner) if isinstance(weapon, str) else ""
            if weapon and not self.index.is_a(weapon, SUIT) and not (
                    "EventEmblem" in slots and weapon.endswith("/PowerSuit")):
                continue  # for companions, horses or weapons
            for slot, (game_slots, _, _) in SLOTS.items():
                if any(s in slots for s in game_slots) and self.pieces(path):
                    entry = self.entry(path)
                    if slot in SIDES:
                        entry["sides"] = sorted({side_of(p, slot, slots) for p in self.pieces(path)})
                    self.accessories[slot].append(entry)
            frame = self.frames.get(self.family(weapon)) if weapon else None
            if frame is None:
                continue
            if "BodySkin" in slots:
                frame["skins"].append(self.entry(path))
            elif not slots and self.is_helmet(path):
                frame["helmets"].append(self.entry(path))
        for found in [*self.accessories.values(), *self.sigils.values(),
                      *(f[k] for f in self.frames.values() for k in ("skins", "helmets"))]:
            found.sort(key=lambda e: e["name"].lower())
        for frame in self.frames.values():
            frame["skin"] = self.default(frame["suit"], "BodySkin", frame["skins"])
            for skin in frame["skins"]:
                skin["helmet"] = self.matching_helmet(skin["id"], frame)

    def _add_enemies(self):
        """An enemy is listed with the warframes. It has one look and nothing to wear."""
        for path in ENEMIES:
            tag = self.index.get(path, "LocTag")[0]
            name = self.names.get(tag, "") if isinstance(tag, str) else ""
            if name and self.index.get(path, "Mesh")[0]:
                look = {**self.entry(path), "name": name}
                self.frames[path] = {**look, "suit": path, "enemy": True,
                                     "skins": [dict(look)], "helmets": [], "skin": path}

    def is_helmet(self, path):
        return any("helmet" in t.lower() for t in self.index.chain(path)[:1]) or any(
            "/Lotus/Characters/Tenno/WarframeHelmetDeco" in self.index.chain(p["type"])
            for p in self.pieces(path))

    def default(self, suit, slot, options):
        value, owner = self.index.get(suit, "DefaultCustomization")
        for step in self.index.chain(suit):
            chosen = group(group(self.index.own(step).get("DefaultCustomization")).get(slot)).get("ItemType")
            if chosen:
                chosen = absolute(chosen, step)
                if any(o["id"] == chosen for o in options):
                    return chosen
        return options[0]["id"] if options else None

    def matching_helmet(self, skin, frame):
        known = {h["id"] for h in frame["helmets"]}
        extra, owner = self.index.get(skin, "AdditionalItems")
        weapon, weapon_owner = self.index.get(skin, "Weapon")
        suit = absolute(weapon, weapon_owner)
        more, more_owner = self.index.get(suit, "AdditionalItems")
        for value, source in ((extra, owner), (more, more_owner)):
            for item in items(value):
                if absolute(item, source) in known:
                    return absolute(item, source)
        return self.default(frame["suit"], "Helmet", frame["helmets"])

    # --- What an item is made of -------------------------------------------

    def children(self, value, owner):
        found = []
        for child in items(value):
            kind = group(child).get("Type")
            if kind:
                found.append({"type": absolute(kind, owner), "bone": child.get("BoneName") or "",
                              "position": child.get("LocalPosition") or [0, 0, 0],
                              "rotation": child.get("LocalRotation") or [0, 0, 0, 1],
                              "scale": child.get("Scale") or 1})
        return found

    def attachments(self, holder, owner):
        for key in ("THIRD_PERSON_Attachment", "THIRD_PERSON_ATTACHMENT"):
            found = self.children(group(group(holder).get(key)).get("UpgradeAutoChildren"), owner)
            if found:
                return found
        return []

    def pieces(self, item):
        """The decorations an accessory or helmet hangs on the warframe."""
        for step in self.index.chain(item):
            own = self.index.own(step)
            sides = group(own.get("GraphicsOverrides"))
            found = [{**p, "hand": side} for side in ("MAIN_HAND", "OFF_HAND")
                     for p in self.attachments(sides.get(side), step)]
            found = found or self.attachments(own, step)
            if found:
                return found
        return []

    def sigil_material(self, path):
        material, owner = self.index.get(path, "Material")
        return absolute(material, owner) if isinstance(material, str) and material else None

    def fitted(self, suit, skin, slot, hand):
        """Where the game puts a badge or sigil on this warframe: the look's own spot, or the suit's."""
        for start, key in ((skin, "DefaultCustomizationOverrides"), (suit, "DefaultCustomization")):
            for step in self.index.chain(start):
                spots = items(group(group(self.index.own(step).get(key)).get(slot)).get(hand))
                spot = group(spots[0]) if spots else {}
                if spot and spot.get("BoneOverride") != "INVALID":
                    return {"bone": spot.get("BoneOverride") or "", "position": spot.get("PosOffset") or [0, 0, 0],
                            "rotation": spot.get("RotOffset") or [0, 0, 0, 1], "scale": spot.get("Scale") or 1}
        return None

    def sigil_place(self, item, slot, suit, skin):
        """Where the projector for a front or back sigil sits, and how wide its picture is."""
        place = self.fitted(suit, skin, SIGILS[slot][0], "MAIN_HAND")
        if not place:
            return None
        kind = next((c["type"] for c in self.pieces(item)), None)
        width = (self.index.get(kind, "Width")[0] if kind else None) or 0.4
        return {**place, "bone": place["bone"] or "GAME_C1_SPINE5", "scale": 1, "width": width * place["scale"]}

    def on_shoulder(self, piece, side, suit, skin):
        """A badge at this warframe's own spot for that shoulder."""
        at = self.fitted(suit, skin, *(("EventEmblem", "OFF_HAND") if side == "left" else ("CustomEmblem", "MAIN_HAND")))
        if not at:
            return piece
        a, b, c, d = at["rotation"]
        x, y, z, w = piece["rotation"]
        return {**piece, "bone": at["bone"] or piece["bone"], "scale": piece["scale"] * at["scale"],
                "position": [n + m for n, m in zip(at["position"], piece["position"])],
                "rotation": [d * x + a * w + b * z - c * y, d * y - a * z + b * w + c * x,
                             d * z + a * y - b * x + c * w, d * w - a * x - b * y - c * z]}

    def mesh_of(self, kind):
        mesh, owner = self.index.get(kind, "Mesh")
        if not isinstance(mesh, str) or not mesh:
            return None
        mesh = absolute(mesh, owner)
        return mesh if self.index.parent.get(mesh) in MESH_TYPES else None

    def expand(self, piece, slot, parent, colour_set, parts, notes, depth=0):
        """Add a decoration's own model and everything hanging from it."""
        kind = piece["type"]
        if depth > 6 or not self.index.exists(kind):
            return
        mesh = self.mesh_of(kind)
        materials, owner = self.index.get(kind, "OverrideMaterial")
        materials = [absolute(m, owner) if isinstance(m, str) else "" for m in items(materials)]
        hidden = any(materials) and all(m.endswith("/Hidden") for m in materials if m)
        effect = mesh is None or mesh.startswith(("/Lotus/Fx/", "/EE/"))
        table, table_owner = self.index.get(kind, "OverrideTable")
        name = f"{slot}_{len(parts) + 1}"
        parts.append({
            "id": name, "slot": slot, "parent": parent, "type": kind,
            "mesh": None if hidden or effect else mesh,
            "materials": materials, "colour_set": colour_set,
            "bone": piece["bone"], "position": piece["position"],
            "rotation": piece["rotation"], "scale": piece["scale"],
            "own_size": self.index.get(kind, "MeshScale")[0] or 1,
            "table": absolute(table, table_owner) if isinstance(table, str) and table else None,
            "cloth": any("cloth" in t.lower() for t in self.index.chain(kind)) or "/cloth/" in (mesh or "").lower(),
        })
        below, below_owner = self.index.get(kind, "AutoSimChildren")
        for child in self.children(below, below_owner):
            self.expand(child, slot, name, colour_set, parts, notes, depth + 1)

    def body(self, frame, skin):
        """The body model for a look: (mesh, materials, suit, attached pieces)."""
        index = self.index
        if frame.get("enemy"):  # the game names its helmet and cloth on the enemy itself
            mesh, owner = index.get(skin, "Mesh")
            worn, worn_owner = index.get(skin, "AutoSimChildren")
            return absolute(mesh, owner), [], skin, self.children(worn, worn_owner)
        weapon, owner = index.get(skin, "Weapon")
        suit = absolute(weapon, owner) if isinstance(weapon, str) else frame["suit"]
        if suit == frame["id"]:
            suit = frame["suit"]
        mesh = materials = None
        other, owner = index.get(skin, "UpgradeSkinOverride")
        if isinstance(other, str) and other:
            other = absolute(other, owner)
            mesh, mesh_owner = index.get(other, "TpMeshOverride")
            mesh = absolute(mesh, mesh_owner) if mesh else None
            materials, mat_owner = index.get(other, "TpMaterialOverrides")
            materials = [absolute(m, mat_owner) if isinstance(m, str) else "" for m in items(materials)]
        if not mesh:
            mesh, owner = index.get(skin, "THIRD_PERSON_MeshOverride")
            mesh = absolute(mesh, owner) if mesh else None
        if not mesh:
            mesh, owner = index.get(suit, "Mesh")
            mesh = absolute(mesh, owner) if mesh else None
        # A skin can replace what the warframe itself wears (skirts, fins).
        if index.get(skin, "OverrideAttachedFx")[0]:
            worn, owner = index.get(skin, "AttachedFxOverrides")
        else:
            worn, owner = index.get(suit, "AttachedFX")
        attached = self.children(worn, owner)
        for step in index.chain(skin):
            more = self.attachments(index.own(step), step)
            if more:
                attached += more
                break
        # Extra limbs that the warframe's own scripts show and hide, such as
        # Oraxia's spider legs, are only named in this list. The other things
        # in it are ability props and swap-in versions, so only limbs count.
        have = {piece["type"] for piece in attached}
        for source in (skin, suit):
            named, owner = index.get(source, "ResourceOverrides")
            for entry in items(named):
                kind = group(entry).get("Resource")
                kind = absolute(kind, owner) if isinstance(kind, str) and kind else ""
                if kind and kind not in have and index.exists(kind) and LIMB in index.chain(kind)[1:]:
                    have.add(kind)
                    attached.append({"type": kind, "bone": "", "position": [0, 0, 0],
                                     "rotation": [0, 0, 0, 1], "scale": 1})
        return mesh, materials or [], suit, attached

    def extras(self, frame, skin):
        """Leftover pieces in a warframe's own files that nothing else here offers:
        claws, wings or tails that its abilities show for a while.

        A piece counts if the warframe, this look or one of its abilities or weapons
        names it, and its model is kept with the warframes' own models."""
        index = self.index
        if frame.get("enemy"):
            return []
        mesh, _, suit, attached = self.body(frame, skin)
        if self._offered is None:
            offered = [p["type"] for found in self.accessories.values() for e in found for p in self.pieces(e["id"])]
            offered += [p["type"] for f in self.frames.values() for h in f["helmets"] for p in self.pieces(h["id"])]
            self._offered = set(offered)
        have, look = set(), [p["type"] for p in attached]
        while look:
            kind = look.pop()
            if kind not in have:
                have.add(kind)
                below, owner = index.get(kind, "AutoSimChildren")
                look += [c["type"] for c in self.children(below, owner)]
        worn = {mesh, *(self.mesh_of(k) for k in have)}
        suits = index.chain(suit)
        folder = frame["id"].rsplit("/", 1)[0] + "/"
        own = [p for p in index.parent if p.startswith(folder) and not index.is_a(p, SUIT)
               and not re.search("Avatar|Diorama", p)]
        looks = [p for p in index.chain(skin) if p.startswith(SKINS)]
        found, tags = {}, {}
        for source in [*looks, *(s for s in suits if s.startswith(folder)), *own]:
            for text in strings(index.own(source)):
                if len(text) < 4 or " " in text:
                    continue
                kind = absolute(text, source)
                if not index.exists(kind) or kind in have or kind in self._offered:
                    continue
                if not index.chain(kind)[-1].endswith(DECORATIONS):
                    continue
                model = self.mesh_of(kind)
                if not model or model in worn or not model.startswith("/Lotus/Characters/Tenno/"):
                    continue
                tag = index.get(kind, "Tag")[0]
                if tag and tags.setdefault(tag, source in looks) and source not in looks:
                    continue  # this look has its own version
                worn.add(model)
                name = kind.rsplit("/", 1)[1].removesuffix("Deco")
                for part in reversed(model.split("/")[4:-1]):
                    name = name.removeprefix(part) or name
                name = re.sub(r"(?<=[a-z])(?=[A-Z0-9])|(?<=[A-Z])(?=[A-Z][a-z])", " ", name)
                found[kind] = {"id": kind, "name": name, "mesh": model}
        return sorted(found.values(), key=lambda e: e["name"])

    def by_side(self, choice):
        """The choice with shoulders and legs told apart. Older saves name one
        set for both sides; it goes on every side it has a piece for."""
        choice = dict(choice)
        for slot in SIDES:
            both = choice.pop(slot, None)
            entry = next((e for e in self.accessories[slot] if e["id"] == both), None)
            for side in entry["sides"] if entry else ():
                choice.setdefault(f"{slot}_{side}", both)
        return choice

    def outfit(self, choice):
        """Every model for a choice: {frame, skin, helmet, shoulders_left, ...}."""
        choice = self.by_side(choice)
        frame = self.frames.get(choice.get("frame"))
        if frame is None:
            raise ValueError("Pick a warframe first.")
        if frame.get("enemy"):  # it wears only its own things
            choice = {"frame": choice["frame"], "skin": choice.get("skin")}
        skin = choice.get("skin")
        if not any(s["id"] == skin for s in frame["skins"]):
            raise ValueError("Pick a look for this warframe.")
        mesh, materials, suit, attached = self.body(frame, skin)
        if not mesh or self.index.parent.get(mesh) not in MESH_TYPES:
            raise ValueError(f"This app can't find a body model for {self.title(skin)}.")
        parts = [{"id": "body", "slot": "body", "parent": None, "type": skin, "mesh": mesh,
                  "materials": materials, "colour_set": "main", "bone": "", "position": [0, 0, 0],
                  "rotation": [0, 0, 0, 1], "scale": 1, "table": None, "cloth": False}]
        notes = []
        for piece in attached:
            self.expand(piece, "body", "body", "main", parts, notes)
        chosen = [("helmet", choice.get("helmet"), "main", None)]
        for slot, (_, colours, _) in SLOTS.items():
            if slot not in SIDES:
                chosen.append((slot, choice.get(slot), colours, None))
                continue
            right, left = choice.get(f"{slot}_right"), choice.get(f"{slot}_left")
            if right == left:
                chosen.append((slot, right, colours, ("left", "right")))
            else:
                chosen += [(slot, right, colours, ("right",)), (slot, left, colours, ("left",))]
        for slot, item, colours, wanted in chosen:
            if not item:
                continue
            if slot == "helmet":
                known = frame["helmets"]
            else:
                known = self.accessories[slot]
            if not any(k["id"] == item for k in known):
                raise ValueError(f"The {slot} choice is not in the game's list.")
            before = len(parts)
            compatible = items(self.index.get(item, "CompatibleSlots")[0])
            for piece in self.pieces(item):
                side = side_of(piece, slot, compatible) if wanted else None
                if wanted and side not in wanted:
                    continue
                if slot == "badges":
                    piece = self.on_shoulder(piece, side, suit, skin)
                start = len(parts)
                self.expand(piece, slot, "body", colours, parts, notes)
                for part in parts[start:]:
                    part["piece"] = f"{slot}_{side}" if side else slot
            if not any(p["mesh"] for p in parts[before:]):
                notes.append(f"{self.title(item)} has no model of its own, only an effect. It is left out.")
        wanted = set(filter(None, (choice.get("extras") or "").split("|")))
        for extra in self.extras(frame, skin) if wanted else ():
            if extra["id"] in wanted:
                start = len(parts)
                self.expand({"type": extra["id"], "bone": "", "position": [0, 0, 0], "rotation": [0, 0, 0, 1],
                             "scale": 1}, "extras", "body", "main", parts, notes)
                for part in parts[start:]:
                    part["extra"] = extra["name"]
        return parts, suit, notes
