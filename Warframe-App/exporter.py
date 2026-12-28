"""Get files out of the game and hand them to Blender.

The game's files are only ever read, and never while the game or its launcher
is open: every read goes through extract(), which checks first and stops the
extractor if the game is started while it works.
"""
import ast
import ctypes
import json
import re
import shutil
import struct
import subprocess
import tempfile
import threading
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from ctypes import wintypes
from pathlib import Path

import numpy as np

import detail
import finder
import palettes
import steady

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CACHE = finder.warframe()
CLI = finder.extractor()
BLENDER = finder.blender()
PREP = ROOT / "Blender-Scripts" / "avatar_prep.py"
PLACING = HERE / "placing.py"  # runs PREP and moves pieces
CHECK = ROOT / "Tools" / "check_rigged.py"
EXPORT = ROOT / "Export"
RIGGED = ROOT / "Rigged"
# The last Blender run, its pieces, what the extractor complained about and the last fault, for the trouble report.
LAST = {"lines": [], "parts": [], "extractor": [], "fault": ""}
DATA = HERE / "data"
NEBULA = "/Lotus/Characters/SharedTileableTextures/HeirloomMag_d.png"  # clouds and stars, the same as in nebula.py
NO_WINDOW = subprocess.CREATE_NO_WINDOW


class Problem(Exception):
    """Something to tell the person, in plain words."""


# --- Is the game open? -------------------------------------------------------

class Process(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("usage", wintypes.DWORD), ("pid", wintypes.DWORD),
                ("heap", ctypes.c_size_t), ("module", wintypes.DWORD), ("threads", wintypes.DWORD),
                ("parent", wintypes.DWORD), ("priority", wintypes.LONG), ("flags", wintypes.DWORD),
                ("name", wintypes.WCHAR * 260)]


kernel = ctypes.WinDLL("kernel32", use_last_error=True)
kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
kernel.OpenProcess.restype = wintypes.HANDLE
for call in (kernel.Process32FirstW, kernel.Process32NextW):
    call.argtypes = [wintypes.HANDLE, ctypes.POINTER(Process)]
kernel.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                              ctypes.POINTER(wintypes.DWORD)]
kernel.CloseHandle.argtypes = [wintypes.HANDLE]


def processes():
    """(name, full path or "") of every running program. Only names are read."""
    shot = kernel.CreateToolhelp32Snapshot(2, 0)
    if shot in (None, wintypes.HANDLE(-1).value):
        raise Problem("I couldn't check whether Warframe is open, so I'm leaving its files alone.")
    found, entry = [], Process()
    entry.size = ctypes.sizeof(entry)
    more = kernel.Process32FirstW(shot, ctypes.byref(entry))
    while more:
        path = ""
        handle = kernel.OpenProcess(0x1000, False, entry.pid)
        if handle:
            buffer, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
            if kernel.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
                path = buffer.value
            kernel.CloseHandle(handle)
        found.append((entry.name, path))
        more = kernel.Process32NextW(shot, ctypes.byref(entry))
    kernel.CloseHandle(shot)
    return found


def game_running(running=None):
    """The game program that is open, or None. When unsure, the answer is yes."""
    game_folder = str(CACHE.parent).lower() + "\\"
    for name, path in processes() if running is None else running:
        low = name.lower()
        if low.startswith("warframe") and not low.startswith("warframe-exporter"):
            return name
        if path.lower().startswith(game_folder):
            return name
        if low == "launcher.exe" and (not path or "warframe" in path.lower()):
            return name
    return None


def require_closed():
    name = game_running()
    if name:
        raise Problem(f"Warframe is open ({name}). Close the game and its launcher first. "
                      "I won't touch the game's files while it runs.")


# --- Reading the game's files --------------------------------------------------

def extract(game_path, target, *switches):
    require_closed()
    if not CLI.exists():
        raise Problem(f"The extractor is missing: {CLI}. If it was there before, the virus protection may have taken it "
                      "away. Windows Security, Protection history, says so if it did.")
    if not CACHE.exists():
        raise Problem(f"Warframe's cache folder is missing: {CACHE}")
    # The extractor can't take a folder name with letters outside this PC's own alphabet. So it
    # works inside the target and is told to write "here", and the cache gets a plain name if it needs one.
    with steady.plain_path(CACHE, target) as cache:
        work = start_extractor("--cache-dir", cache, "--internal-path", game_path, "--output-path", ".", *switches, cwd=target)
        while True:
            try:
                output = work.communicate(timeout=0.5)[0].decode("utf-8", "replace")
                break
            except subprocess.TimeoutExpired:
                if game_running():
                    work.kill()
                    work.communicate()
                    require_closed()
                    raise Problem("Warframe was opened, so I stopped reading its files.")
    if work.returncode:
        note_extractor(work.returncode, game_path, output)
    return output


def start_extractor(*arguments, cwd=None):
    try:
        return subprocess.Popen([str(CLI), *arguments], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                creationflags=NO_WINDOW, cwd=cwd and str(cwd))
    except OSError as error:
        raise Problem(f"The extractor, {CLI}, could not be started. {steady.explain(error)}")


def note_extractor(code, game_path, output):
    """Keep what went wrong for the trouble report. A program that can't run at all is a reason to stop."""
    code &= 0xFFFFFFFF
    LAST["extractor"] = [*LAST["extractor"][-19:], f"{game_path}: ended with code {code:#x}. {output.strip()[-300:]}"]
    # Before version 14.40 the runtime makes the extractor crash at once, even when it is only asked its version.
    if code in (0xC0000135, 0xC0000139) or code == 0xC0000005 and game_path == "--version":
        raise Problem("The extractor needs a current Microsoft Visual C++ runtime, and this PC has none or an older one. "
                      "Microsoft offers it at https://aka.ms/vs/17/release/vc_redist.x64.exe. Install it, restart Windows "
                      "if it asks for that, and try again.")
    if code == 0xC000001D:
        raise Problem("The extractor can't run on this PC, because its processor is too old for it.")


EXTRACTOR_VERSION = "2.17.1"


def check_extractor():
    """See that the extractor starts. Returns a sentence if it is not the version this app was made with."""
    if not CLI.is_file():
        return None
    work = start_extractor("--version")
    try:
        output = work.communicate(timeout=60)[0].decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        work.kill()
        raise Problem(f"The extractor, {CLI}, doesn't answer. Virus protection may still be looking at it. Wait a minute.")
    if work.returncode:
        note_extractor(work.returncode, "--version", output)
    found = re.search(r"version:\s*([\d.]+)", output)
    if not found:
        raise Problem(f"{CLI} doesn't answer like the extractor. This app needs Warframe-Exporter-CLI {EXTRACTOR_VERSION}, the "
                      "version without a window, which has CLI in its name.")
    if found[1] != EXTRACTOR_VERSION:
        return (f"The extractor is version {found[1]}. This app was made with {EXTRACTOR_VERSION}, so if exports fail or look "
                "wrong, try that version first.")
    return None


def raw_file(game_path, package="Misc"):
    with tempfile.TemporaryDirectory(prefix="wf-app-") as folder:
        extract(game_path, folder, "--package", package, "--write-raw")
        name = game_path.rsplit("/", 1)[1]
        for file in Path(folder).rglob(name + "_H"):
            return file.read_bytes()
    return None


def raw_model(game_path):
    """A model exactly as the game stores it: its _H, _B and _F files."""
    with tempfile.TemporaryDirectory(prefix="wf-app-") as folder:
        extract(game_path, folder, "--package", "Misc", "--write-raw")
        name = game_path.rsplit("/", 1)[1]
        files = [next(Path(folder).rglob(name + end), None) for end in ("_H", "_B", "_F")]
        return [f.read_bytes() if f else b"" for f in files]


def language():
    """The language to read names in: English, or the one this PC's Warframe was installed in."""
    found = sorted(p.name[7:-4] for p in CACHE.glob("H.Misc_*.toc"))
    return next((l for l in ("en", *found) if l in found and l != "xx"), "en")  # xx holds no language


def game_files():
    """The item list and names, copied out once per game update."""
    wanted = {"Packages.bin": "Misc", "Languages.bin": "Misc_en"}
    stamp_file = DATA / "copied_from.txt"
    have = all((DATA / name).is_file() for name in wanted)
    if game_running():
        if have:
            return [(DATA / name).read_bytes() for name in wanted]
        require_closed()
    wanted["Languages.bin"] = f"Misc_{language()}"
    try:
        stamp = "\n".join(str((CACHE / f"H.{package}.toc").stat().st_mtime_ns) for package in wanted.values())
    except OSError:
        raise Problem(f"I can't find Warframe's files in {CACHE}. If Warframe is newly installed or was moved, start it once "
                      "and let its launcher finish downloading. Then close both.")
    if not have or not stamp_file.is_file() or stamp_file.read_text() != stamp:
        DATA.mkdir(exist_ok=True)
        for name, package in wanted.items():
            data = raw_file("/" + name, package)
            if not data:
                raise Problem(f"The extractor couldn't read the game's {name}.")
            steady.write(DATA / name, data)
        steady.write(stamp_file, stamp)
    return [(DATA / name).read_bytes() for name in wanted]


icon_lock = threading.Semaphore(3)


def icon(game_path):
    """A small picture of an item, copied out of the game once and then kept."""
    if not re.fullmatch(r"/Lotus/Interface/[\w/ .-]+\.png", game_path) or ".." in game_path:
        return None
    kept = DATA / "icons" / game_path.strip("/").replace("/", "\\")
    if not kept.is_file():
        with icon_lock, tempfile.TemporaryDirectory(prefix="wf-app-") as folder:
            if game_running():
                return None
            extract(game_path, folder, "--extract-textures", "--texture-format", "PNG")
            found = next(Path(folder).rglob("*.png"), None)
            if found is None:
                return None
            kept.parent.mkdir(parents=True, exist_ok=True)
            steady.copy(found, kept)
    return kept.read_bytes()


# --- Models ----------------------------------------------------------------------

def on_disk(root, game_path):
    """Where an extracted file is. Models become .glb; pictures may gain .png."""
    path = root / game_path.strip("/")
    if path.suffix == ".fbx":
        path = path.with_suffix(".glb")
        return path if path.is_file() else None
    for candidate in (path, Path(str(path) + ".png"), Path(str(path) + ".txt"), path.with_suffix(".png")):
        if candidate.is_file():
            return candidate
    return None


def read_glb(path):
    """Names of a model's bones and of its materials, in the order they are used."""
    data = path.read_bytes()
    if data[:4] != b"glTF":
        raise Problem(f"{path.name} is not a readable model.")
    model = json.loads(data[20:20 + struct.unpack_from("<I", data, 12)[0]])
    used, triangles = [], {}
    names = [m.get("name", "") for m in model.get("materials", [])]
    for mesh in model.get("meshes", []):
        for piece in mesh["primitives"]:
            name = names[piece["material"]] if "material" in piece else ""
            if name not in used:
                used.append(name)
            triangles[name] = triangles.get(name, 0) + model["accessors"][piece["indices"]]["count"] // 3
    nodes = model.get("nodes", [])
    joints = {j for skin in model.get("skins", []) for j in skin["joints"]}
    below = {c for j in joints for c in nodes[j].get("children", [])}
    return {"bones": {n.get("name", "") for n in nodes},
            "roots": {nodes[j].get("name", "") for j in joints - below},
            "materials": used, "triangles": triangles}


def placement(table, mesh, suits):
    """The game's own fine-tuned position of an accessory on this body, if any.

    Rows naming the body model win, then rows for the warframe, then the row
    for every warframe."""
    row = re.compile(r"\{\s*LocalPosition=\{([^}]*)\}\s*LocalRotation=\{([^}]*)\}\s*"
                     r'MeshType=("[^"]*"|\S+)\s*PowerSuitType=("[^"]*"|\S+)\s*MeshScale=([-\d.e]+)')
    best = None
    for position, rotation, body, suit, scale in row.findall(table):
        body, suit = body.strip('"'), suit.strip('"')
        if (body and body != mesh) or (suit and suit not in suits):
            continue
        rank = (bool(body), -suits.index(suit) if suit else -99)
        if best is None or rank > best[0]:
            best = (rank, [float(n) for n in position.split(",")],
                    [float(n) for n in rotation.split(",")], float(scale))
    return best[1:] if best else None


class Extraction:
    """One export's files: extracted to a temporary folder, then only the ones
    not already in Export are copied there. Nothing there is ever replaced."""

    def __init__(self, folder, say):
        self.folder, self.say = Path(folder), say

    def many(self, jobs):
        # Three at a time keeps the PC usable. Each gets its own folder,
        # because the extractor writes a log beside its files.
        def one(numbered):
            number, (path, switches) = numbered
            target = Path(tempfile.mkdtemp(prefix=f"{number}_", dir=self.folder))
            extract(path, target, *switches)
            self._keep(target)

        with ThreadPoolExecutor(3) as pool:
            list(pool.map(one, enumerate(jobs)))

    def _keep(self, target):
        for file in target.rglob("*"):
            if file.is_file() and file.name != "Warframe-Exporter.log":
                final = EXPORT / file.relative_to(target)
                final.parent.mkdir(parents=True, exist_ok=True)
                if not final.exists():
                    steady.copy(file, final)

    def models(self, paths):
        need = [p for p in dict.fromkeys(paths) if not on_disk(EXPORT, p)]
        self.many((p, ["--extract-models"]) for p in need)

    def materials(self, paths):
        text = ["--extract-materials", "--material-format", "TXT"]
        need = [p for p in dict.fromkeys(paths) if not (EXPORT / (p.strip("/") + ".txt")).is_file()]
        self.many((p, text) for p in need)
        pictures = []
        for path in dict.fromkeys(paths):
            file = EXPORT / (path.strip("/") + ".txt")
            if file.is_file():
                pictures += re.findall(r"^TX:[^=\n]+ = (/\S.*?)\s*$", file.read_text("utf-8", "replace"), re.M)
        need = [p for p in dict.fromkeys(pictures)
                if not on_disk(EXPORT, p) and not p.endswith((".hdr", ".bk2"))]
        if need:
            self.say(f"Getting {len(need)} textures. This is the slow part")
        self.many((p, ["--extract-textures", "--texture-format", "PNG"]) for p in need)


def material_path(index, mesh, name):
    """A model names its materials without a folder; find the game path."""
    folder = mesh.rsplit("/", 1)[0]
    name = name.replace("\\", "/")  # a few models name a material with its folder
    while folder.count("/") > 2:
        if index.exists(f"{folder}/{name}"):
            return f"{folder}/{name}"
        folder = folder.rsplit("/", 1)[0]
    # Items for sale can have the same name as a material.
    ends = [p for p in index.parent if p.endswith("/" + name)
            and not p.startswith(("/Lotus/StoreItems/", "/Lotus/Upgrades/", "/Lotus/Powersuits/"))]

    def shared(path):
        """How many folders it has in common with the model."""
        same = [a == b for a, b in zip(path.split("/"), mesh.split("/"))]
        return same.index(False) if False in same else len(same)

    best = [p for p in ends if shared(p) == max(map(shared, ends))]
    best = [p for p in best if p.count("/") == min(q.count("/") for q in best)]
    return best[0] if len(best) == 1 else None


EFFECT_BASES = ("/Lotus/Fx/", "/EE/Materials/Effects", "/EE/Materials/Fx", "/Lotus/Materials/Fx")


def is_effect(name, index, path):
    """See-through glow surfaces, which have no colour of their own to bake."""
    if re.search(r"(fx|glow|energy)([a-z]|cards?)?$", name, re.I):
        return True
    return bool(path) and any(p.startswith(EFFECT_BASES) for p in index.chain(path)[1:])


def read_png(file):
    """Brightness of an 8-bit picture, 0 to 1, without anything installed."""
    data = Path(file).read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    at, body = 8, b""
    while at < len(data):
        size, kind = struct.unpack_from(">I4s", data, at)
        if kind == b"IHDR":
            wide, high, bits, colour, _, _, laced = struct.unpack_from(">IIBBBBB", data, at + 8)
        elif kind == b"IDAT":
            body += data[at + 8:at + 8 + size]
        at += size + 12
    if bits != 8 or laced or colour not in (0, 2, 4, 6):
        return None
    n = {0: 1, 2: 3, 4: 2, 6: 4}[colour]
    raw = np.frombuffer(zlib.decompress(body), np.uint8).reshape(high, wide * n + 1)
    rows = np.zeros((high + 1, wide, n), np.uint8)
    for y in range(high):
        line, how = raw[y, 1:].reshape(wide, n), raw[y, 0]
        above = rows[y]
        if how == 0:
            rows[y + 1] = line
        elif how == 1:
            rows[y + 1] = np.cumsum(line, 0, dtype=np.uint8)
        elif how == 2:
            rows[y + 1] = line + above
        else:
            now, up = line.astype(int).tolist(), above.astype(int).tolist()
            left, corner = [0] * n, [0] * n
            for x in range(wide):
                p, u = now[x], up[x]
                for c in range(n):
                    if how == 3:
                        p[c] = (p[c] + (left[c] + u[c]) // 2) & 255
                    else:
                        a, b, d = left[c], u[c], corner[c]
                        e = a + b - d
                        pa, pb, pc = abs(e - a), abs(e - b), abs(e - d)
                        p[c] = (p[c] + (a if pa <= pb and pa <= pc else b if pb <= pc else d)) & 255
                left, corner = p, u
            rows[y + 1] = now
    return rows[1:, :, :3 if n > 2 else 1].max(2) / 255


# Glows drawn with these take the energy color. Their pictures are plain brightness.
GLOW_SHADERS = ("WeaponEnergy.hlsl", "CombinerFXFill.hlsl", "AlchemistVial.hlsl")
SHARED_PICTURES = ("/Lotus/Fx/", "/EE/", "/Lotus/Objects/Natural/", "/Lotus/Characters/SharedTileableTextures/")


def crispness(light):
    """How much of a picture is black, and how sharply its bright parts end (both 0 to 1)."""
    step = max(1, max(light.shape) // 512)
    if step > 1:
        high, wide = light.shape[0] // step, light.shape[1] // step
        light = light[:high * step, :wide * step].reshape(high, step, wide, step).mean((1, 3))
    if not (light > 0.05).any():
        return 1.0, 0.0
    light = np.clip(light / np.percentile(light[light > 0.05], 95), 0, 1)
    change = np.maximum(np.abs(np.diff(light, axis=0))[:, :-1], np.abs(np.diff(light, axis=1))[:-1])
    border = change[change > 0.04]
    return float((light < 0.06).mean()), float(np.percentile(border, 90)) if border.size > 50 else 0.0


def is_real_glow(path):
    """Tell a glowing piece worth keeping from a mist, by what the game says about its material.

    Kept: solid glows, such as liquid in a vial, and flat ones whose picture is a crisp shape
    on black that was drawn for this item, such as a glowing hook. Clouds, flames and moving
    cut-outs are left out: outside the game they turn into ugly sheets.
    """
    text = EXPORT / (path.strip("/") + ".txt")
    if not text.is_file():
        return False
    values = dict(re.findall(r"^([A-Za-z][\w:]*) = (.*?)\s*$", text.read_text("utf-8", "replace"), re.M))
    if not values.get("Shader0", "").endswith(GLOW_SHADERS):
        return False
    if "1" in (values.get("THRESHOLD_CLIP"), values.get("LUMINOSITY_CLIP_MASK")):
        return False
    picture = values.get("TX:DiffuseMap", "")
    file = on_disk(EXPORT, picture) if picture else None
    if file is None:
        return False
    if values.get("Blend", "BLEND_OPAQUE") == "BLEND_OPAQUE" and values.get("DepthWrite") == "1":
        return True
    if picture.startswith(SHARED_PICTURES):
        return False
    light = read_png(file)
    if light is None:
        return False
    black, sharp = crispness(light)
    return black > 0.5 and sharp > 0.21


def is_mist(path):
    """A see-through sheet painted with one of the game's shared clouds or flames.

    Outside the game it is a murky disc, even on an extra part that was asked for by name.
    """
    text = EXPORT / (path.strip("/") + ".txt")
    if not text.is_file():
        return False
    values = dict(re.findall(r"^([A-Za-z][\w:]*) = (.*?)\s*$", text.read_text("utf-8", "replace"), re.M))
    picture = values.get("TX:DiffuseMap", "")
    if values.get("Blend", "BLEND_OPAQUE") == "BLEND_OPAQUE" or not picture.startswith("/Lotus/Fx/"):
        return False
    file = on_disk(EXPORT, picture)
    light = file and read_png(file)
    if light is None:
        return False
    black, sharp = crispness(light)
    return not (black > 0.5 and sharp > 0.21)


def prepare(catalogue, choice, say):
    """Get everything one outfit needs; return the job for Blender and notes."""
    index = catalogue.index
    parts, suit, notes = catalogue.outfit(choice)
    require_closed()
    suits = index.chain(suit)
    body_mesh = parts[0]["mesh"]
    with tempfile.TemporaryDirectory(prefix="wf-app-") as folder:
        work = Extraction(folder, say)
        say("Getting the models out of the game")
        work.models(p["mesh"] for p in parts if p["mesh"])
        body_file = on_disk(EXPORT, body_mesh)
        if body_file is None:
            raise Problem("The extractor couldn't read this look's body model.")
        bones = {"body": read_glb(body_file)["bones"]}

        # Where the game fine-tunes an accessory for this body, use that.
        tables = {p["table"]: None for p in parts if p["table"]}
        with ThreadPoolExecutor(3) as pool:
            for path, data in zip(tables, pool.map(raw_file, list(tables))):
                tables[path] = (data or b"").decode("latin-1")

        kept, dropped, wanted, sizes, roots = [], set(), [], {}, {}
        for part in parts:
            if part["parent"] in dropped:
                dropped.add(part["id"])
                continue
            title = part["type"].rsplit("/", 1)[1]
            size = part.get("own_size", 1) if part["mesh"] and part["slot"] != "body" else 1
            above = sizes.get(part["parent"], 1)
            if above != 1 and not part["bone"]:  # the model above is resized, what hangs from it isn't
                part["position"], part["scale"] = [n / above for n in part["position"]], part["scale"] / above
            if part["table"]:
                found = placement(tables[part["table"]], body_mesh, suits)
                if found:
                    part["position"], part["rotation"], part["scale"] = found
                    size = 1  # the table's size is the final one
            part["scale"] *= size
            sizes[part["id"]] = size
            same = [p for p in parts if p.get("piece") and p.get("piece") == part.get("piece")]
            if part["parent"] == "body" and not part["bone"] and part["slot"] not in ("body", "helmet", "extras"):
                file = part["mesh"] and on_disk(EXPORT, part["mesh"])
                if not file or "GAME_C1_HIP1" not in read_glb(file)["bones"]:
                    # It says no place of its own, so it goes with the rest of its set.
                    part["bone"] = next((p["bone"] for p in same if p["bone"]), "")
            if part["parent"] in bones and part["parent"] != "body" and (
                    part["bone"] == "GAME_C1_ROOT" or part["bone"] in roots.get(part["parent"], ()) or part["bone"] not in bones[part["parent"]]):
                # No such bone, or the piece's own root: it follows the piece itself.
                part["bone"] = ""
            if part["bone"] and part["bone"] not in bones["body"] | bones.get(part["parent"], set()):
                other = next((p["id"] for p in same if part["bone"] in bones.get(p["id"], ())), None)
                if other:  # another piece of the same set has that bone
                    part["parent"] = other
            if part["bone"] and part["bone"] not in bones["body"] | bones.get(part["parent"], set()):
                dropped.add(part["id"])
                if part["mesh"] and part["slot"] != "body":
                    notes.append(f"{title} ({part['slot']}) hangs from {part['bone']}, "
                                 "which this body doesn't have. It is left out.")
                continue
            if not part["mesh"]:
                kept.append((part, None, None))
                continue
            file = on_disk(EXPORT, part["mesh"])
            if file is None and any(p["parent"] == part["id"] for p in parts):
                kept.append((part, None, None))  # a stand-in for the cloth that hangs from it
                continue
            if file is None:
                dropped.add(part["id"])
                notes.append(f"The extractor couldn't read {title} ({part['slot']}). It is left out.")
                continue
            model = read_glb(file)
            if part.get("extra") and part["parent"] == "body" and "GAME_C1_HIP1" not in model["bones"]:
                dropped.add(part["id"])
                notes.append(f"{part['extra']} can't be placed, because the game doesn't say where it goes. It is left out.")
                continue
            bones[part["id"]], roots[part["id"]] = model["bones"], model["roots"]
            uses, skip, glows = {}, [], {}
            for number, name in enumerate(model["materials"]):
                own = part["materials"][number] if number < len(part["materials"]) else ""
                path = own or material_path(index, part["mesh"], name)
                if own.endswith("/Hidden"):
                    skip.append(name)
                elif is_effect(name, index, path):
                    skip.append(name)  # unless its material turns out to be a real glow, below
                    if path and part["slot"] not in ("body", "helmet"):
                        glows[name] = path
                elif path is None:
                    raise Problem(f"I can't find the colors ({name}) for {title} ({part['slot']}). "
                                  "Leave that piece off and try again.")
                else:
                    uses[name] = path
            wanted += [*uses.values(), *glows.values()]
            kept.append((part, file, (uses, skip, model, glows)))

        say("Getting the materials, which hold the colors and the shine")
        work.materials(wanted)

    # Pieces without a model still pass their place on to what hangs from them.
    drawn, holders, triangles = [], {}, {}
    for part, file, extra in kept:
        place = {k: part[k] for k in ("parent", "bone", "position", "rotation", "scale")}
        above = holders.get(place["parent"])
        if above:
            place = combine(above, place)
        if file is None:
            holders[part["id"]] = place
            continue
        uses, skip, model, glows = extra
        for name, path in glows.items():
            # An extra part was asked for by name, so its glow is drawn even if it is a plain one.
            if is_real_glow(path) or part.get("extra") and on_disk(EXPORT, path) and not is_mist(path):
                uses[name] = path
                skip.remove(name)
        if part.get("extra") and not uses:  # nothing but mist: draw it, or the choice does nothing
            for name, path in glows.items():
                if on_disk(EXPORT, path):
                    uses[name] = path
                    skip.remove(name)
        if not uses:
            holders[part["id"]] = place
            continue
        texts = {}
        for name, path in uses.items():
            text = EXPORT / (path.strip("/") + ".txt")
            if not text.is_file():
                raise Problem(f"The extractor couldn't read the material {name} ({part['slot']}). "
                              "Leave that piece off and try again.")
            texts[name] = str(text)
        count = sum(n for name, n in model["triangles"].items() if name not in skip)
        triangles[part["slot"]] = triangles.get(part["slot"], 0) + count
        drawn.append({"id": part["id"], "slot": part["slot"], "piece": part.get("piece", part["slot"]),
                      "file": str(file), **place,
                      "colour_set": part["colour_set"], "cloth": part["cloth"],
                      "material_files": texts, "skip_materials": skip,
                      **({"extra": part["extra"]} if part.get("extra") else {})})
    for part in drawn:  # bones that move nothing here, but that other pieces hang from
        need = {p["bone"] for p in drawn if p["parent"] == part["id"] and p["bone"]}
        if part["id"] != "body" and need:
            part["keep_bones"] = sorted(need)
    for name in dict.fromkeys(p["extra"] for p in parts if p.get("extra")):
        if not any(p.get("extra") == name for p in drawn) and not any(n.startswith(name) for n in notes):
            notes.append(f"{name} is only a glow effect. It is left out.")
    return drawn, triangles, notes


def extra_parts(catalogue, frame, skin):
    """The leftover pieces to choose from, and whether each can be placed.

    A piece can be placed if it was made on the same skeleton as the body."""
    found = catalogue.extras(catalogue.frames[frame], skin)
    if any(not on_disk(EXPORT, e["mesh"]) for e in found):
        require_closed()
        with tempfile.TemporaryDirectory(prefix="wf-app-") as folder:
            Extraction(folder, lambda _: None).models(e["mesh"] for e in found)
    for extra in found:
        file = on_disk(EXPORT, extra.pop("mesh"))
        extra["fits"] = file is not None and "GAME_C1_HIP1" in read_glb(file)["bones"]
    return found


def turn(q, v):
    x, y, z, w = q
    tx, ty, tz = 2 * (y * v[2] - z * v[1]), 2 * (z * v[0] - x * v[2]), 2 * (x * v[1] - y * v[0])
    return [v[0] + w * tx + y * tz - z * ty, v[1] + w * ty + z * tx - x * tz,
            v[2] + w * tz + x * ty - y * tx]


def combine(above, place):
    """Fold a model-less holder's position into the piece hanging from it."""
    if place["bone"] and not above["bone"]:
        return {**place, "parent": above["parent"]}
    a, b = above["rotation"], place["rotation"]
    moved = turn(a, [n * above["scale"] for n in place["position"]])
    return {"parent": above["parent"], "bone": above["bone"],
            "position": [m + n for m, n in zip(above["position"], moved)],
            "rotation": [a[3] * b[0] + a[0] * b[3] + a[1] * b[2] - a[2] * b[1],
                         a[3] * b[1] - a[0] * b[2] + a[1] * b[3] + a[2] * b[0],
                         a[3] * b[2] + a[0] * b[1] - a[1] * b[0] + a[2] * b[3],
                         a[3] * b[3] - a[0] * b[0] - a[1] * b[1] - a[2] * b[2]],
            "scale": above["scale"] * place["scale"]}


# --- Blender ------------------------------------------------------------------------

# Friendlier words for some of the Blender script's own steps. The script's lines stay as they
# are, because the trouble report reads them.
STEP_WORDS = {
    "Coloring": "Coloring it. This takes the longest",
    "Fitting the triangle budget": "Fitting it to the triangle budget",
    "Writing the color picker": "Making the Colors and positions page",
    "Finding the parts that hang or sway": "Finding the parts that hang or sway",
    "Joining everything into one mesh": "Joining everything into one piece",
    "Saving the .blend and .fbx": "Saving the Blender file and the .fbx for Unity"}


def blender(script, arguments, say, limit=2700):
    for needed, what in ((BLENDER, "Blender 4.3"), (script, "A script this app needs")):
        if not needed.is_file():
            raise Problem(f"{what} is missing: {needed}")
    try:
        work = subprocess.Popen(
            [str(BLENDER), "--background", "--factory-startup", "--python-exit-code", "1",
             "--python", str(script), "--", *arguments],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=NO_WINDOW)
    except OSError as error:
        raise Problem(f"Blender, {BLENDER}, could not be started. {steady.explain(error)}")
    late = threading.Event()
    clock = threading.Timer(limit, lambda: (late.set(), work.kill()))
    clock.start()
    lines, problem = [], None
    if script == PLACING:
        LAST["lines"] = lines
    try:
        for raw in work.stdout:
            line = raw.decode("utf-8", "replace").strip()
            lines.append(line)
            if line.startswith("STEP: "):
                say(STEP_WORDS.get(line[6:], line[6:]))
            elif line.startswith("PROBLEM: "):
                problem = line[9:]
        code = work.wait()
    finally:
        clock.cancel()
    if late.is_set():
        raise Problem(f"Blender was still working after {limit // 60} minutes, so it was stopped. Close other big programs and "
                      "try again, or choose a detail level closer to 5 and fewer pieces.")
    if code or problem:
        raise Problem(problem or "Blender stopped before it was done. This can happen when the PC runs out of memory, so close "
                      "other big programs and try once more. Its last words: "
                      + " / ".join([l for l in lines if l][-4:]))
    return lines


# Loose straps the models hold straight out: first bone, by model. They hang down.
STRAPS = {"Inf1999ArmorALCloth": "joint_straps7", "Inf1999ArmorARCloth": "joint_straps6"}


# Triangles those sigils add at levels 1 to 5, measured from finished files.
# Blender cuts them from the body's surface, so they get lighter with it. The
# exported level is counted again each time; these are for the other levels.
DECAL_TRIANGLES = (1329, 1145, 889, 708, 489)


def own_decals(skin):
    """Pictures fitted to one look by hand. None come with this package."""
    return []


SIGIL_REACH = 0.3  # metres the game's projector shines outward from the spine


def chosen_decals(catalogue, choice, own, say):
    """The sigils picked in the app, and the fitted pictures in places nothing was picked for."""
    taken = {k for k in ("front_sigil", "back_sigil", "badges_left", "badges_right") if choice.get(k)}
    decals = [d for d in own if OWN_PIECES.get(d["name"], d["name"]) not in taken]
    notes, wanted = [], {}
    for slot in ("front_sigil", "back_sigil"):
        item = choice.get(slot)
        if not item:
            continue
        if not any(s["id"] == item for s in catalogue.sigils[slot]):
            raise Problem("That sigil is not in the game's list. Pick it again.")
        wanted[slot] = (item, catalogue.sigil_material(item))
    if not wanted:
        return decals, notes
    say("Getting the sigils you picked")
    suit = catalogue.body(catalogue.frames[choice["frame"]], choice["skin"])[2]
    with tempfile.TemporaryDirectory(prefix="warframe-app-") as spare:
        Extraction(spare, say).materials([m for _, m in wanted.values()])
    for slot, (item, material) in wanted.items():
        file = EXPORT / (material.strip("/") + ".txt")
        text = file.read_text("utf-8", "replace") if file.is_file() else ""
        picture = re.search(r"^TX:Texture = (\S.*?)\s*$", text, re.M) or re.search(r"^TX:DiffuseMap = (\S.*?)\s*$", text, re.M)
        place = catalogue.sigil_place(item, slot, suit, choice["skin"])
        if not picture or not on_disk(EXPORT, picture[1]) or not place:
            notes.append(f"The extractor couldn't read the picture of {catalogue.title(item)}. It is left out.")
            continue
        tint = re.search(r"^PS:SigilTintColor = \[([^\]]+)\]", text, re.M)
        tint = [min(1, max(0, float(n))) for n in tint[1].split(",")[:3]] if tint else [1, 1, 1]
        code = "#" + "".join(f"{round(255 * (c * 12.92 if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055)):02X}" for c in tint)
        decals.append({"name": slot, "image": picture[1], "colour": code, "own_colours": True,
                       "width": place.pop("width"), "place": place, "reach": SIGIL_REACH})
    return decals, notes


# The fitted badges go by the names of the slots they stand in for.
OWN_PIECES = {"left_badge": "badges_left", "right_badge": "badges_right"}


def hands_step():
    """The Blender step's own full_hands(), so both always count the same way.

    That script can't be imported outside Blender, so full_hands and whatever it
    uses are taken from it. None if the script doesn't have the step."""
    tree = ast.parse(PREP.read_text(encoding="utf-8"))
    known, imports = {}, []
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            source = getattr(node, "module", None) or node.names[0].name
            if source.split(".")[0] not in ("bpy", "bmesh", "mathutils") and not PREP.with_name(source + ".py").is_file():
                imports.append(node)
        elif isinstance(node, ast.FunctionDef):
            known[node.name] = node
        elif isinstance(node, ast.Assign):
            known.update((t.id, node) for t in node.targets if isinstance(t, ast.Name))
    if "full_hands" not in known:
        return None
    needed, look = set(), ["full_hands"]
    while look:
        name = look.pop()
        if name in known and name not in needed:
            needed.add(name)
            look += [n.id for n in ast.walk(known[name]) if isinstance(n, ast.Name)]
    wanted = {id(known[n]) for n in needed}
    tree.body = imports + [n for n in tree.body if id(n) in wanted]
    space = {"print": lambda *_, **__: None}
    exec(compile(tree, str(PREP), "exec"), space)
    return space["full_hands"]

def use_detail(parts, level, folder):
    """Switch pieces to one of the game's lighter versions, as copies in folder.

    Returns the triangles at each level and the slots that have to stay at full detail."""
    whole_hands = hands_step()

    def shown_in(file, part):
        return sum(n for name, n in read_glb(file)["triangles"].items() if name not in part["skip_materials"])

    def one(part):
        source = Path(part["file"])
        game_path = "/" + source.relative_to(EXPORT).with_suffix(".fbx").as_posix()
        glb = source.read_bytes()
        header, body, more = raw_model(game_path)
        rows = detail.read_levels(glb, header, body, more) if header and body else None
        full = shown_in(source, part)
        if rows is None:
            return [full] * detail.LEVELS, True
        model = json.loads(glb[20:20 + struct.unpack_from("<I", glb, 12)[0]])
        names = [m.get("name", "") for m in model.get("materials", [])]
        pieces = [p for mesh in model["meshes"] for p in mesh["primitives"]]
        counts = [sum(len(r[n]) // 3 for p, r in zip(pieces, rows)
                      if (names[p["material"]] if "material" in p else "") not in part["skip_materials"])
                  for n in range(detail.LEVELS)]
        if whole_hands and part["slot"] == parts[0]["slot"] and not part["cloth"]:
            # Blender gives the body full-detail hands and forearms at every level.
            with tempfile.TemporaryDirectory(prefix="wf-app-") as spare:
                light, done = Path(spare) / source.name, Path(spare) / "done"
                done.mkdir()
                for n in range(1, detail.LEVELS):
                    light.write_bytes(detail.write_level(glb, rows, n + 1))
                    counts[n] = shown_in(whole_hands({"id": part["id"], "file": light}, done), part)
        if level > 1:
            target = folder / part["id"] / source.name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(detail.write_level(glb, rows, level))
            part["file"] = str(target)
        return counts, False

    with ThreadPoolExecutor(3) as pool:
        results = list(pool.map(one, parts))
    totals = [sum(counts[n] for counts, _ in results) for n in range(detail.LEVELS)]
    return totals, list(dict.fromkeys(p["slot"] for p, (_, full) in zip(parts, results) if full))


def fixed_colors(lines, parts):
    """What to tell the person about materials the Blender step couldn't tint."""
    slots = {p["id"]: p["slot"] for p in parts}
    found = [l[13:].split(" | ") for l in lines if l.startswith("FIXED COLOR: ")]
    return [f"Part of the {slots.get(part, part)} ({name}) uses a kind of material I don't know yet. "
            "It has a fixed color and won't follow the color picker." for part, name in found] + missing_pictures(lines)


def nebula_picture(say):
    """The clouds and stars for areas filled with a nebula. Returns a note when they can't be had."""
    if on_disk(EXPORT, NEBULA):
        return []
    say("Getting the nebula picture")
    with tempfile.TemporaryDirectory(prefix="warframe-app-") as spare:
        Extraction(spare, say).many([(NEBULA, ["--extract-textures", "--texture-format", "PNG"])])
    return [] if on_disk(EXPORT, NEBULA) else [
        "The extractor couldn't read the nebula picture, so nebula areas keep their plain colors."]


def missing_pictures(lines):
    """Warnings for materials that had to do without something."""
    found = {}
    for line in lines:
        if line.startswith(("MISSING PICTURE: ", "MISSING VALUE: ")):
            name, what = line.split(": ", 1)[1].split(" | ", 1)
            found.setdefault(name, []).append(what)
    return [f"The material {name} is missing part of its game data ({', '.join(dict.fromkeys(what))}), "
            "so a plain stand-in was used. Look at it before you keep this export." for name, what in found.items()]


def simpler_hands(lines, level):
    """What to tell the person if Blender couldn't fit full-detail hands."""
    told = [l for l in lines if l.startswith(("Full hands:", "CHECK full hands:"))]
    # A skirt or cape on the body has no hands of its own; that is no loss.
    told = [l for l in told if "no hand was found" not in l] or told
    found = [l for l in told if l.startswith("CHECK")]
    if not found:
        return []
    if all("that forearm keeps" in l for l in found):
        return [f"The hands are full detail, but a forearm keeps the simpler shape of detail level {level}, "
                "because there was no clean place to join it at the elbow. Level 1 always has full forearms."]
    return [f"The hands and forearms keep the simpler shape of detail level {level}, on one or both sides, "
            "because there was no clean place to join the full-detail ones. "
            "Pick a level closer to 1 for full hands. Level 1 always has them."]


# Pieces a person can move, with sliders from 0 to 1 and 0.5 in the middle. The
# game has these sliders for the signa only; its files don't say how far they
# reach, so this was matched to one screenshot.
MOVABLE = ("signa", "syandana", "chest", "shoulders_left", "shoulders_right", "legs_left", "legs_right",
           "front_sigil", "back_sigil", "badges_left", "badges_right")
SIGIL_SIZE = (0.25, 2)  # smallest and largest, against the game's own size
REACH = 0.2  # metres from 0 to 1


def move_pieces(parts, places):
    """Apply the sliders. X goes to the wearer's left, Y goes down, as for the signa."""
    for part in parts:
        if part["piece"] not in MOVABLE:
            continue
        spot = places.get(part["piece"], {})
        x, y = spot.get("x", 0.5), spot.get("y", 0.5)
        if part["piece"] == "signa":
            if part["parent"] == "body":
                # On the head bone, the second number is up and back, the third is to the right.
                part["position"][1] += (0.5 - y) * REACH
                part["position"][2] -= (x - 0.5) * REACH
                part["slider"] = [[0, 0, -REACH], [0, -REACH, 0]]
        elif (x, y) != (0.5, 0.5):
            part["move"] = [(x - 0.5) * REACH, 0, (0.5 - y) * REACH]


def run(catalogue, choice, colours, budget, picker_only, places, decals, level, say):
    """The whole export. Returns what the page shows when it is done.

    places: {piece: {"x": 0 to 1, "y": 0 to 1}}, or just the signa's y."""
    if not isinstance(places, dict):
        places = {"signa": {"y": places}}
    require_closed()
    LAST.update(lines=[], parts=[], extractor=[], fault="")
    stop = steady.cannot_write(EXPORT, RIGGED) or steady.short_of_room(ROOT)
    if stop:
        raise Problem(stop)
    if not PREP.is_file() or '"--job"' not in PREP.read_text(encoding="utf-8"):
        raise Problem("The Blender step can't build outfits yet. Unzip the whole package again.")
    parts, triangles, notes = prepare(catalogue, choice, say)
    move_pieces(parts, places)
    LAST.update(parts=parts, lines=[])
    for part in parts:
        for mesh, joint in STRAPS.items():
            if Path(part["file"]).name == f"{mesh}_skel.glb":
                part["hang"] = {joint: [0, 0.25, -1]}
    frame = catalogue.frames[choice["frame"]]["name"]
    if not frame.isascii():  # a name in another alphabet: files go by the game's own word for it
        frame = choice["frame"].rsplit("/", 1)[1].removesuffix("BaseSuit")
    name = re.sub(r"[^\w-]+", "_", frame).strip("_")
    base = f"{name}_{time.strftime('%Y%m%d-%H%M%S')}"
    out, number = RIGGED / base, 1
    while out.exists():
        number += 1
        out = RIGGED / f"{base}_{number}"
    out.mkdir(parents=True)
    say("Getting the lighter versions the game keeps of each piece")
    levels, full = use_detail(parts, level, out / "models")
    pictures, more_notes = chosen_decals(catalogue, choice, own_decals(choice["skin"]) if decals else [], say)
    notes += more_notes
    if picker_only or any(slots.get("nebula") for slots in colours.values()):
        notes += nebula_picture(say)
    if any(p["name"].endswith("sigil") for p in pictures):
        levels = [n + more for n, more in zip(levels, DECAL_TRIANGLES)]
    say(f"Detail level {level}: {levels[level - 1]:,} triangles")
    if levels[level - 1] > budget:
        say(f"That is over the budget of {budget:,}, so Blender will simplify it further, accessories first")
    try:
        picker_palettes = palettes.load(catalogue, say)
    except (Problem, OSError) as error:
        picker_palettes = []
        notes.append(f"The game's color palettes could not be read ({error}).")
    job = out / "job.json"
    job.write_text(json.dumps({
        "name": name, "export_root": str(EXPORT), "output": str(out), "budget": budget,
        "simplify_first": ["syandana", "shoulders", "legs"],
        "keep_at_least": {"syandana": 0.6, "shoulders": 0.6, "legs": 0.6, "everything_else": 0.5},
        "prep": str(PREP), "colours": colours, "parts": parts, "places": places, "movable": MOVABLE,
        "picker": "color_picker.html", "palettes": picker_palettes,
        "decals": pictures}, indent=1), encoding="utf-8")
    say("Starting Blender in the background. Its window stays hidden")
    lines = blender(PLACING, ["--job", str(job), *(["--picker-only"] if picker_only else [])], say)
    notes += simpler_hands(lines, level) + fixed_colors(lines, parts)
    counted = next((l for l in lines if re.fullmatch(r"Triangles before: \d+", l)), None)
    if counted:  # what Blender really had, before any simplifying for the budget
        levels[level - 1] = int(counted.rsplit(" ", 1)[1])
    result = {"folder": str(out), "notes": notes, "triangles": triangles,
              "level": level, "levels": levels, "full_detail": full,
              "picker": (out / "color_picker.html").is_file()}
    if picker_only:
        if not result["picker"]:
            raise Problem("Blender finished, but no color picker was made.")
        return result
    say("Opening the finished files again to check them")
    with ThreadPoolExecutor(2) as pool:
        for lines in pool.map(lambda kind: blender(CHECK, [str(out / f"{name}_avatar{kind}")], lambda _: None),
                              (".blend", ".fbx")):
            checked = next((l for l in lines if l.startswith("CHECKED ")), None)
            if not checked:
                raise Problem("The finished file didn't pass its check.")
            result.setdefault("checked", []).append(checked[8:])
    return result
