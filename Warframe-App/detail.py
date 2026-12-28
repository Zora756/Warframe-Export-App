"""The game's own lighter versions of a model.

A rigged model holds five detail levels that share the same points, so colours,
folds and bone weights stay as they are and only the list of triangles changes.
The extractor writes just the first level. The full list is split over the end
of the model's _B and _F files; the _H file says where each level starts.
"""
import copy
import json
import struct

import numpy as np

LEVELS = 5


def _whole_list(header, body, more, points):
    """Every level's triangle corners in one row, or None if this isn't a layout we know."""
    for at in range(len(header) - 43):
        total, _, count, morphs = struct.unpack_from("<4I", header, at)
        if count != points or morphs or not 0 < total < 5_000_000 or total % 3:
            continue
        points_first, first = struct.unpack_from("<2I", header, at + 35)
        if points_first > points or first > total:
            continue
        if not points_first or not more:
            first = total
        rest = total - first
        if first * 2 > len(body) or rest * 2 > len(more):
            continue
        row = np.concatenate([np.frombuffer(body, "<u2", first, len(body) - 2 * first),
                              np.frombuffer(more, "<u2", rest, len(more) - 2 * rest)])
        if row.max() < points:
            return row
    return None


def _corners(row, start, count):
    """The extractor lists each triangle's corners the other way round."""
    return row[start:start + count].reshape(-1, 3)[:, ::-1].ravel()


def read_levels(glb, header, body, more):
    """For each piece of the model, its triangle corners at all five levels.

    Returns None unless level 1 is exactly what the extractor wrote, so a model
    stored in another way is never guessed at."""
    model = json.loads(glb[20:20 + struct.unpack_from("<I", glb, 12)[0]])
    data = glb[28 + struct.unpack_from("<I", glb, 12)[0]:]
    pieces = [p for mesh in model["meshes"] for p in mesh["primitives"]]
    points = model["accessors"][pieces[0]["attributes"]["POSITION"]]["count"]
    row = _whole_list(header, body, more, points)
    if row is None:
        return None
    found, used = [], set()
    for piece in pieces:
        entry = model["accessors"][piece["indices"]]
        view = model["bufferViews"][entry["bufferView"]]
        now = np.frombuffer(data, {5123: "<u2", 5125: "<u4"}[entry["componentType"]], entry["count"],
                            view.get("byteOffset", 0) + entry.get("byteOffset", 0))
        for at in range(20, len(header) - 20):
            if at in used or struct.unpack_from("<I", header, at)[0] != len(now):
                continue
            starts = struct.unpack_from("<5I", header, at - 20)
            counts = struct.unpack_from("<5I", header, at)
            if any(s + c > len(row) or c % 3 for s, c in zip(starts, counts)):
                continue
            if np.array_equal(_corners(row, starts[0], counts[0]), now):
                used.add(at)
                levels = []
                for start, count in zip(starts, counts):
                    # A piece with fewer levels keeps its lightest one.
                    levels.append(_corners(row, start, count) if count else levels[-1])
                found.append(levels)
                break
        else:
            return None
    return found


def write_level(glb, levels, number):
    """The same model file with the triangles of one level (1 to 5)."""
    size = struct.unpack_from("<I", glb, 12)[0]
    model, data = copy.deepcopy(json.loads(glb[20:20 + size])), bytearray(glb[28 + size:])
    pieces = [p for mesh in model["meshes"] for p in mesh["primitives"]]
    for piece, rows in zip(pieces, levels):
        corners = rows[number - 1].astype("<u4").tobytes()
        data += b"\0" * (-len(data) % 4)
        model["bufferViews"].append({"buffer": 0, "byteOffset": len(data), "byteLength": len(corners),
                                     "target": 34963})
        model["accessors"].append({"bufferView": len(model["bufferViews"]) - 1, "componentType": 5125,
                                   "count": len(corners) // 4, "type": "SCALAR"})
        piece["indices"] = len(model["accessors"]) - 1
        data += corners
    model["buffers"][0]["byteLength"] = len(data)
    text = json.dumps(model).encode()
    text += b" " * (-len(text) % 4)
    return (struct.pack("<4s2I", b"glTF", 2, 28 + len(text) + len(data))
            + struct.pack("<I4s", len(text), b"JSON") + text
            + struct.pack("<I4s", len(data), b"BIN\0") + data)
