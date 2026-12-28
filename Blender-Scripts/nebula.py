"""Skin like glass with a nebula inside: the game's PARALLAX_ENERGY materials.

avatar_prep.py calls this for every material; those without the effect pass through untouched.
The picture the material names has clouds in red and stars in green. It shows wherever the
material's own layers let it: fully on the untinted skin, and on layer i by EnergyLayerStrength[i].
Unity draws it moving, with depth (nebula.json). Blender and the picker show it standing still.

The game names its numbers but does not explain them. How they are read here is a guess:
    ParallaxEnergyParams  = strength, cloud repeats, star repeats, depth
    ParallaxEnergyParamsB = drift sideways, drift up, (not used), star brightness
Cloud contrast and brightness were matched by eye to pictures of Valkyr Heirloom in the game and its trailer.

Any warframe can also have the nebula poured into color areas, chosen beside them in the color picker and
saved as "nebula": ["secondary"] in a color group. Those areas become dark glass over the same picture.
"""
import base64
import json

import numpy as np

SIZE = 1024  # the largest the nebula picture is kept
# Each sheet: repeats (times the game's), depth (times the game's), drift (times the game's), where it
# starts, how much it counts. The shader and the picker hold the same numbers.
CLOUDS = ((1.0, 1.0, 1.0, 0.0, 0.6), (0.6, 3.0, -0.6, 0.37, 0.6))
STARS = ((1.0, 0.5, 1.0, 0.0, 1.0), (0.7, 2.0, 0.6, 0.53, 0.8), (1.6, 3.5, 0.3, 0.21, 0.6))
STAR_LIMIT = 4.0
CLOUD_CONTRAST, CLOUD_LIGHT, STAR_LIGHT = 1.5, 1.25, 0.2

AREAS = ("primary", "secondary", "tertiary", "accents")  # the four layers, in the order of the shares
DARK = 0.95  # how much of its own color a filled area loses; the shader and the picker hold it too
# Valkyr Heirloom's own picture, numbers and colors, for areas filled by choice.
STOCK_MAP = "/Lotus/Characters/SharedTileableTextures/HeirloomMag_d.png"
STOCK = {"numbers": [1, 4, 5.5, 0.02], "more": [0.009, 0.01, 3, 65], "bright": [0.67, 0.046, 0.3], "deep": [0.34, 0.014, 0.17]}

found = {}  # material name: what Unity needs to draw it


def energies(prep, slots, stock):
    """The two energy colors. As in the game: with no second one, the first does both."""
    chosen = [prep.tint_values({"primary": slots[s]})["TintColor0"] if s in slots else None
              for s in ("energy_1", "energy_2")]
    if chosen[0] and not chosen[1]:
        chosen[1] = chosen[0]
    return chosen[0] or stock[0], chosen[1] or stock[1]


def areas(slots):
    """1 for each of the four areas the person filled with a nebula."""
    return [float(a in slots.get("nebula", [])) for a in AREAS]


def sample(prep, root):
    """What the picker needs to show a nebula in any area, or None without the picture."""
    file = prep.find_texture(root, STOCK_MAP)
    if file is None:
        return None
    picture = prep.shrink(prep.load_pixels(file)[..., :3], 512)
    return {"map": base64.b64encode(prep.png_bytes(picture)).decode(), **STOCK}


def pour(prep, name, root, look, slots, images, glow, out):
    """Fill the chosen areas of a material that has no nebula of its own. True when it did.

    The pictures without it are kept as Plain..., for the Quest version and for people who block shaders."""
    on = [a * (k not in look["slots"]) for a, k in zip(areas(slots), AREAS)]
    if not any(on) or look["alpha"] is not None or look.get("glow_piece"):
        return False
    where = np.clip((look["share"] * np.array(on, np.float32)).sum(-1, keepdims=True), 0, 1)
    if where.max() < 0.02:
        return False
    file = prep.find_texture(root, STOCK_MAP)
    if file is None:
        print(f"CHECK {name} keeps its plain colors, because the nebula picture is not exported.")
        return False
    bright, deep = energies(prep, slots, (STOCK["bright"], STOCK["deep"]))
    sky = {"name": name, "map": f"{file.stem}_NebulaMap.png", "file": file, "bright": bright, "deep": deep,
           "numbers": STOCK["numbers"], "more": STOCK["more"], "layers": on, "on": on, "where": where,
           "lines": 1 + (np.clip(look["bright"] / prep.NEUTRAL, 0, 1.5) - 1) * where}
    images["PlainColor"] = images["BaseColor"]
    images["PlainMetallicSmoothness"] = images["MetallicSmoothness"]
    if "Emission" in images:
        images["PlainEmission"] = images["Emission"]
    images["BaseColor"] = prep.to_srgb(look["colour"] * (1 - DARK * where))
    metal, rough = look["metal"] * (1 - where), look["rough"]
    rough = rough + (np.clip(0.08 + 0.25 * rough, 0.05, 1) - rough) * where
    images["MetallicSmoothness"] = np.concatenate((metal, metal, metal, 1 - rough), -1)
    finish(prep, sky, look, images, {}, glow, out)
    return True


def find(prep, name, root, values, textures, slots):
    """What the material says about its nebula, or None when it has none."""
    if values.get("UNIQUE_TEXTURE") != "PARALLAX_ENERGY" or "ParallaxEnergyMap" not in textures:
        return None
    file = prep.find_texture(root, textures["ParallaxEnergyMap"])
    if file is None:
        print(f"CHECK {name} should have a nebula inside, but its picture is not exported.")
        return None
    stock = [values["TintColor"][:3], values.get("SecondaryTintColor", values["TintColor"])[:3]]
    bright, deep = energies(prep, slots, stock)
    numbers = values.get("ParallaxEnergyParams", [])
    if name.startswith("Lasrian"):  # Scaldra fluid: read as for warframes it washes out to white
        numbers = [1.5, *numbers[1:]]
    own = (values.get("EnergyLayerStrength", []) + [0] * 4)[:4]
    return {
        "name": name, "map": f"{file.stem}_NebulaMap.png", "file": file, "stock": stock, "bright": bright, "deep": deep,
        "numbers": (numbers + [1, 4, 5.5, 0.02][len(numbers):])[:4],
        "more": (values.get("ParallaxEnergyParamsB", []) + [0.009, 0.01, 3, 65][len(values.get("ParallaxEnergyParamsB", [])):])[:4],
        "own": own, "poured": areas(slots), "layers": [max(pair) for pair in zip(own, areas(slots))],
        "coat": values.get("ClearCoatParams", [0, 0.08])[1] if values.get("CLEARCOAT") == "1" else None,
    }


def dress(prep, sky, look):
    """Work out where the nebula shows, and lay clear glass over it instead of black metal."""
    share = look["share"]
    left = np.clip(1 - share.sum(-1, keepdims=True), 0, 1)
    sky["where"] = where = np.clip(left + (share * np.array(sky["layers"], np.float32)).sum(-1, keepdims=True), 0, 1)
    # The drawing on the skin, such as veins, darkens the nebula behind it.
    sky["lines"] = 1 + (np.clip(look["bright"] / prep.NEUTRAL, 0, 1.5) - 1) * where
    look["metal"] = look["metal"] * (1 - where)
    if any(sky["poured"]):
        look["colour"] = look["colour"] * (1 - DARK * (share * np.array(sky["poured"], np.float32)).sum(-1, keepdims=True))
    if sky["coat"] is not None:
        glass = np.clip(sky["coat"] + 0.25 * look["rough"], 0.05, 1)
        look["rough"] = look["rough"] + (glass - look["rough"]) * where
    look["slots"] = {**look["slots"], "energy_1": "energy_1", "energy_2": "energy_2"}
    look["defaults"] = {**look["defaults"], "energy_1": sky["stock"][0], "energy_2": sky["stock"][1]}


def still(prep, sky, size):
    """The nebula seen straight on, at one moment."""
    picture = prep.load_pixels(sky["file"])

    def sheets(channel, repeats, which):
        total = np.zeros((size, size, 1), np.float32)
        for times, _, _, start, counts in which:
            moved = np.roll(picture[..., channel:channel + 1],
                            [round(start * picture.shape[0]), -round(start * picture.shape[1])], (0, 1))
            total += prep.tile(moved, repeats * times, repeats * times, size) ** (1.5 if channel else 1) * counts
        return total

    strength, cloud_repeats, star_repeats, _ = sky["numbers"]
    clouds = np.clip(sheets(0, cloud_repeats, CLOUDS), 0, 1)
    stars = sheets(1, star_repeats, STARS)
    bright, deep = (np.array(sky[k], np.float32) for k in ("bright", "deep"))
    light = (deep + (bright - deep) * clouds) * clouds ** CLOUD_CONTRAST * CLOUD_LIGHT
    return (light + np.minimum(bright * stars * sky["more"][3] * STAR_LIGHT, STAR_LIMIT)) * strength * sky["lines"]


def finish(prep, sky, look, images, picker, glow, out):
    """Add the still nebula to the glow, and write what Unity and the picker need."""
    where = sky["where"]
    light = still(prep, sky, where.shape[0]) * where / max(glow, 1e-3)  # Blender multiplies the glow again
    picture = prep.shrink(prep.load_pixels(sky["file"])[..., :3], SIZE)
    picker["nebula"] = {
        "map": base64.b64encode(prep.png_bytes(prep.shrink(picture, 512))).decode(),
        "layers": sky.get("own", sky["layers"]), "numbers": sky["numbers"], "more": sky["more"]}
    if "Emission" in images:
        light = light + prep.from_srgb(images["Emission"])
    images["Emission"] = prep.to_srgb(light)
    # Where it shows in red, shade in green, the drawing in blue. Unity uses this in place of the shade picture.
    images["Nebula"] = prep.shrink(np.concatenate((where, look["occlusion"], sky["lines"] / 1.5), -1), 1024)
    if out is not None:
        out.mkdir(parents=True, exist_ok=True)
        (out / sky["map"]).write_bytes(prep.png_bytes(picture))
        found[sky["name"]] = {k: sky[k] for k in ("name", "map", "bright", "deep", "numbers", "more", "on") if k in sky}
        print(f"Nebula inside {sky['name']}, over {where.mean():.0%} of its picture")


def write(out):
    (out / "nebula.json").write_text(json.dumps({"materials": list(found.values())}, indent=1), encoding="utf-8")
