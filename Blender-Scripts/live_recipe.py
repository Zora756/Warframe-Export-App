"""Tells Unity how to draw a warframe's fine patterns live, instead of from one baked picture.

avatar_prep.py calls write(). It makes live_layers.json, which names the game pictures and the
chosen colors for each material. Kinds of material it does not know are left out, and Unity
uses the baked pictures for those.
"""
import json

import nebula

# The game's names for the four layers, in the order of the mask's channels.
LAYERS = ("Black", "Red", "Green", "Blue")
CHANNELS = ("Red", "Green", "Blue", "Alpha")


def look_of(prep, path, slots, packs, bumps):
    values, textures = prep.read_material(path)
    values.update(prep.tint_values(slots))
    root = prep.export_root(path)

    def find(key):
        file = prep.find_texture(root, textures[key]) if key in textures else None
        return str(file) if file else None

    def number(store, file):
        if file not in store:
            store.append(file)
        return store.index(file)

    if values.get("LAYERS") != "X4":
        return None
    layered = "CharacterTintMask" in textures
    if layered:
        # Two different masks need the baked pictures: the live drawing has room for one.
        own = values.get("MATERIAL_MASK", "").startswith("MATERIAL_MASK")
        if own and textures.get("MaterialMask") != textures["CharacterTintMask"]:
            return None
        mask, shine, details = find("CharacterTintMask"), None, find("DetailsAoMap")
        scales = values["UvScale01"] + values["UvScale23"]
        tiles = [(find(n + "PackMap"), find(n + "NormalMap")) for n in LAYERS]
        needed = [mask, details] + [t for pair in tiles for t in pair]
    elif "MacroPackMap" in textures and prep.full_mask(root, values, textures):
        mask, shine, details = find(prep.full_mask(root, values, textures)), find("MacroPackMap"), None
        scales = values["UvScaleRedGreen"] + values["UvScaleBlueAlpha"]
        tiles = [(None, find(n + "NormalMap")) for n in CHANNELS]
        needed = [mask, shine] + [bump for _, bump in tiles]
    else:
        return None
    normal = find("NormalMap")
    if None in needed or normal is None:
        return None
    lit = values.get("EMISSIVE_MAP") == "1"
    layers = []
    for i, (pack, bump) in enumerate(tiles):
        dirt = values["GrimeTintColor" + LAYERS[i]] if layered else [0, 0, 0, 0]
        layers.append({
            "pack": number(packs, pack) if pack else -1, "bump": number(bumps, bump),
            "scale": scales[i * 2:i * 2 + 2], "strength": values["LayerNormalStrength"][i],
            "tint": values[f"TintColor{i}"][:3], "dirt": dirt[:4],
            "dirtRough": values["GrimeRoughness" + LAYERS[i]][0] if layered else 0})
    return {
        "name": path.stem, "mask": mask, "normal": normal, "details": details or "", "shine": shine or "",
        "glow": (find("EmissiveMap") or "") if lit else "",
        "noFourth": layered and values.get("TINT_PACK", "").endswith("_RGB"),
        "shade": layered and values.get("AO_FROM_DETAILS_BLUE", "1") == "1",
        "metal": values["UntintableMetalness"][0] if layered else 0, "rough": values["Roughness"][0],
        "untinted": prep.base_colour(values),
        "glowLow": values.get("EmissiveTintColorLo", [0, 0, 0])[:3],
        "glowHigh": values.get("EmissiveTintColorHi", [0, 0, 0])[:3],
        "layers": layers}


def write(prep, materials, chosen, out):
    """materials: pairs of a material file and the color group it takes its colors from."""
    packs, bumps, looks = [], [], {}
    for path, group in materials:
        try:
            look = look_of(prep, path, chosen.get(group, {}), packs, bumps)
        except (KeyError, IndexError) as missing:  # an unusual material; the baked one still works
            print(f"{path.stem} stays baked: {missing!r}")
            look = None
        sky = nebula.found.get(path.stem, {})
        if look and sky.get("on"):  # an area filled with a nebula by choice
            look["nebula"] = sky
        if look and path.stem in looks:  # one file in two color groups; only baked names tell them apart
            looks[path.stem] = None
        else:
            looks[path.stem] = look
    ready = [look for look in looks.values() if look]
    (out / "live_layers.json").write_text(
        json.dumps({"packs": packs, "bumps": bumps, "materials": ready}, indent=1), encoding="utf-8")
    print(f"Live patterns for {len(ready)} of {len(looks)} materials")
