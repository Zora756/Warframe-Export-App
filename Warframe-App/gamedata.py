"""Read Warframe's item index (Packages.bin) and English names (Languages.bin).

Both files are copied out of the game cache by the exporter's --write-raw; this
module only parses those copies. Layouts were worked out from the files, so every
section is checked and a game update that changes them gives a clear error.
"""
import re
import struct

import zstandard

DICT_MAGIC = bytes.fromhex("37a430ec")
FRAME_MAGIC = bytes.fromhex("28b52ffd")  # the game leaves this out of every block


class FormatError(Exception):
    pass


def u32(data, at):
    return struct.unpack_from("<I", data, at)[0]


def text(data, at):
    size = u32(data, at)
    if size > 4096 or at + 4 + size > len(data):
        raise FormatError("The game's item list has a layout this app does not know.")
    return data[at + 4:at + 4 + size].decode("utf-8", "replace"), at + 4 + size


def uleb(data, at):
    value = shift = 0
    while True:
        byte = data[at]
        at += 1
        value |= (byte & 127) << shift
        shift += 7
        if byte < 128:
            return value, at


def unpack(decompressor, data):
    size, at = uleb(data, 0)
    return decompressor.decompress(FRAME_MAGIC + data[at:], max_output_size=size) if size else b""


class Index:
    """Every type in the game: its parent type and its own settings."""

    def __init__(self, data):
        self.parent, self.where, self._cache = {}, {}, {}
        at = self._after_references(data)
        flags, flags_size = self._find_flags(data, at)
        sizes_at = flags + flags_size + 5
        dict_size = u32(data, sizes_at)
        sizes_at += 4
        dict_at = data.find(DICT_MAGIC, sizes_at)
        blob = u32(data, dict_at - 4)
        entities = dict_at + blob
        total = u32(data, entities)
        bits = int.from_bytes(data[flags:flags + flags_size], "little")
        bits = bin(bits)[:1:-1].ljust(flags_size * 8, "0")
        self._data = data
        self._unzip = zstandard.ZstdDecompressor(
            dict_data=zstandard.ZstdCompressionDict(data[dict_at:dict_at + dict_size]))

        at, bit, body = entities + 5, 0, dict_at + dict_size
        count = 0
        while at < len(data):
            folder, at = text(data, at)
            children = u32(data, at + 1)
            at += 5
            for _ in range(children):
                name, at = text(data, at)
                at += 3
                parent, at = text(data, at)
                count += 1
                path = folder + name
                if parent:
                    self.parent[path] = parent if parent.startswith("/") else folder + parent
                if bits[bit] == "1":
                    size, sizes_at = uleb(data, sizes_at)
                    self.where[path] = (body, size, bits[bit + 1] == "1")
                    body += size
                    bit += 2
                else:
                    bit += 1
        if count != total or body != entities:
            raise FormatError("The game's item list did not add up. A game update may have changed it.")

    @staticmethod
    def _after_references(data):
        # A signature of unknown length comes first; then a count and that many names.
        first = data.find(b"/EE/Types/", 0, 4096)
        if first < 8:
            raise FormatError("The game's item list has a layout this app does not know.")
        at = first - 8
        for _ in range(u32(data, at)):
            _, end = text(data, at + 4)
            at = end - 2
        return at + 4

    @staticmethod
    def _find_flags(data, start):
        for at in range(start, start + 8192):
            size = u32(data, at)
            end = at + 4 + size
            if 1000 < size < len(data) // 8 and u32(data, end + 5) in (1 << 18, 1 << 19, 1 << 20, 1 << 21):
                magic = data.find(DICT_MAGIC, end, end + len(data) // 8)
                if magic > 0:
                    return at + 4, size
        raise FormatError("The game's item list has a layout this app does not know.")

    def own(self, path):
        """Settings written on this type itself."""
        if path not in self._cache:
            found = self.where.get(path)
            if found is None:
                self._cache[path] = {}
            else:
                at, size, packed = found
                raw = self._data[at:at + size]
                raw = unpack(self._unzip, raw) if packed else raw
                self._cache[path] = parse(raw.decode("utf-8", "replace"))
        return self._cache[path]

    def chain(self, path):
        seen = []
        while path and path not in seen:
            seen.append(path)
            path = self.parent.get(path)
        return seen

    def get(self, path, key, default=None):
        """A setting, inherited from parent types when not set here.

        Returns (value, path of the type it was written on)."""
        for step in self.chain(path):
            value = self.own(step)
            if key in value:
                return value[key], step
        return default, path

    def is_a(self, path, ancestor):
        return ancestor in self.chain(path)

    def exists(self, path):
        return path in self.parent or path in self.where


def absolute(value, owner):
    """Game paths may be written relative to the folder of the type naming them."""
    if not value or value.startswith("/"):
        return value
    return owner.rsplit("/", 1)[0] + "/" + value


TOKEN = re.compile(r'\s*(?:("(?:[^"\\]|\\.)*")|([{}=,])|([^\s{}=,"]+))')


def parse(source):
    """The game's settings text: key=value, with { } for lists and groups."""
    tokens = []
    for match in TOKEN.finditer(source):
        quoted, sign, word = match.groups()
        tokens.append(("s", quoted[1:-1]) if quoted is not None else ("p", sign) if sign else ("w", word))
    tokens.append(("end", None))
    at = 0

    def value():
        nonlocal at
        kind, item = tokens[at]
        if (kind, item) == ("p", "{"):
            at += 1
            return group(True)
        if kind in ("s", "w"):
            at += 1
            if kind == "w" and re.fullmatch(r"-?\d+(\.\d+)?([eE][-+]?\d+)?", item):
                return float(item)
            return item
        return ""

    def group(inside):
        nonlocal at
        named, items = {}, []
        while True:
            kind, item = tokens[at]
            if kind == "end":
                break
            if kind == "p" and item == "}":
                at += 1
                if inside:
                    break
                continue
            if kind == "p" and item in ",=":
                at += 1
                continue
            if kind in ("s", "w") and tokens[at + 1] == ("p", "="):
                at += 2
                named[item] = value()
            else:
                items.append(value())
        return named if named or not items else items

    return group(False)


def read_names(data):
    """{"/Lotus/Language/...": "English text"}"""
    try:
        at = 28
        count = u32(data, at)
        at += 4
        for _ in range(count):
            at += 4 + u32(data, at)
        size = u32(data, at)
        at += 4
        unzip = zstandard.ZstdDecompressor(
            dict_data=zstandard.ZstdCompressionDict(data[at:at + size]))
        at += size
        names = {}
        groups = u32(data, at)
        at += 4
        for _ in range(groups):
            folder, at = text(data, at)
            size = u32(data, at)
            block = data[at + 4:at + 4 + size]
            at += 4 + size
            labels = u32(data, at)
            at += 4
            for _ in range(labels):
                label, at = text(data, at)
                start, length, flags = struct.unpack_from("<IHH", data, at)
                at += 8
                raw = block[start:start + length]
                if flags & 0x200:
                    raw = unpack(unzip, raw)
                names[folder + label] = raw.decode("utf-8", "replace").strip("\0")
        return names
    except (struct.error, IndexError, zstandard.ZstdError) as error:
        raise FormatError(f"The game's language file has a layout this app does not know ({error}).")
