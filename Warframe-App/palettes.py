"""The game's color palettes, read from this PC's own copy of Warframe.

None come with the app. They are read on the first export and then kept in data.
"""
import json
import struct
import tempfile
from pathlib import Path

import exporter



def colors(data):
    """A palette file ends with a count, that many colors, and four empty bytes."""
    for count in range(1, 400):
        start = len(data) - 4 - 4 * count
        if start < 4:
            break
        if struct.unpack_from("<I", data, start - 4)[0] == count:
            return "".join(f"{data[i + 2]:02X}{data[i + 1]:02X}{data[i]:02X}" for i in range(start, start + 4 * count, 4))
    return ""


def load(catalogue, say):
    """[[name, "RRGGBB..."], ...] for the color picker. Empty if they can't be read."""
    kept, stamp_file = exporter.DATA / "palettes.json", exporter.DATA / "copied_from.txt"
    stamp = stamp_file.read_text() if stamp_file.is_file() else ""
    try:
        old = json.loads(kept.read_text(encoding="utf-8"))
        if old["stamp"] == stamp and old["palettes"]:
            return old["palettes"]
    except (OSError, ValueError, KeyError):
        pass
    say("Reading the game's color palettes. This happens once")
    index, found = catalogue.index, {}
    wanted = {}
    for path in index.parent:
        picture = index.own(path).get("PickerImage") if path.startswith("/Lotus/") else None
        if isinstance(picture, str):
            wanted[path] = picture if picture.startswith("/") else path.rsplit("/", 1)[0] + "/" + picture
    with tempfile.TemporaryDirectory(prefix="wf-app-") as folder:
        for path, picture in wanted.items():
            exporter.extract(picture, folder, "--package", "Misc", "--write-raw")
            file = next(Path(folder).rglob(picture.rsplit("/", 1)[1] + "_H"), None)
            hexes = colors(file.read_bytes()) if file else ""
            if hexes:
                found[catalogue.title(path) or path.rsplit("/", 1)[1]] = hexes
    palettes = sorted(([name, hexes] for name, hexes in found.items()),
                      key=lambda p: (not p[0].startswith("Classic"), p[0]))
    if palettes:
        exporter.DATA.mkdir(exist_ok=True)
        kept.write_text(json.dumps({"stamp": stamp, "palettes": palettes}), encoding="utf-8")
    return palettes
