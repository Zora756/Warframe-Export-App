"""Where things are on this PC, and what is missing.

Anything in settings.txt wins. Otherwise the usual places are looked at. Only the
existence of Warframe's folder is checked here; nothing in it is opened.
"""
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SETTINGS = ROOT / "settings.txt"
BLENDER_VERSION = "4.3"
EXTRACTOR_PAGE = "https://github.com/Puxtril/Warframe-Exporter/releases/tag/v2.17.1"


def settings():
    found = {}
    try:
        lines = SETTINGS.read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeDecodeError):
        return found
    for line in lines:
        key, mark, value = line.partition("=")
        if mark and not key.lstrip().startswith("#") and value.strip():
            found[key.strip().lower()] = os.path.expandvars(value.strip().strip('"'))
    return found


def steam_libraries():
    homes = []
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            homes.append(Path(winreg.QueryValueEx(key, "SteamPath")[0]))
    except (ImportError, OSError):
        pass
    homes.append(Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Steam")
    libraries = []
    for home in homes:
        libraries.append(home)
        try:
            listed = (home / "steamapps" / "libraryfolders.vdf").read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        libraries += [Path(p.replace("\\\\", "\\")) for p in re.findall(r'"path"\s+"([^"]+)"', listed)]
    return libraries


def warframe():
    """Warframe's Cache.Windows folder. A path that does not exist means it was not found."""
    usual = [library / "steamapps" / "common" / "Warframe" / "Cache.Windows" for library in steam_libraries()]
    local = os.environ.get("LOCALAPPDATA")
    if local:  # the game's own launcher, without Steam
        usual.append(Path(local) / "Warframe" / "Downloaded" / "Public" / "Cache.Windows")
    chosen = settings().get("warframe")
    if chosen:
        chosen = Path(chosen)
        return chosen if chosen.name.lower() == "cache.windows" else chosen / "Cache.Windows"
    return next((place for place in usual if place.is_dir()), usual[0])


def blender():
    chosen = settings().get("blender")
    if chosen:
        chosen = Path(chosen)
        return chosen if chosen.name.lower() == "blender.exe" else chosen / "blender.exe"
    programs = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
    return programs / "Blender Foundation" / f"Blender {BLENDER_VERSION}" / "blender.exe"


def extractor():
    chosen = settings().get("extractor")
    if chosen:
        return Path(chosen)
    usual = ROOT / "Tools" / "Warframe-Exporter-CLI_Windows.exe"
    return next(iter(sorted((ROOT / "Tools").rglob("Warframe-Exporter-CLI*.exe"))), usual)


def port():
    chosen = settings().get("port", "")
    return int(chosen) if chosen.isdigit() and 1024 <= int(chosen) <= 65535 else 8765


def missing():
    """What the app cannot work without and did not find, in plain words."""
    lines = []
    if not blender().is_file():
        lines.append(f"Blender {BLENDER_VERSION} was not found at {blender()}.")
    if not extractor().is_file():
        lines.append("The extractor is not here yet. Download Warframe-Exporter-CLI_Windows.exe from "
                     f"{EXTRACTOR_PAGE} and put it in {ROOT / 'Tools'}.")
    if not warframe().is_dir():
        lines.append(f"Warframe was not found (looked for {warframe()}). Write the folder it is installed "
                     f"in on the warframe= line of {SETTINGS}.")
    return lines


def report():
    """The first-run check, for the black window."""
    lines = ["Checking this PC:"]
    for what, path, there in (("Blender", blender(), blender().is_file()),
                              ("Extractor", extractor(), extractor().is_file()),
                              ("Warframe", warframe(), warframe().is_dir())):
        lines.append(f"  {'found  ' if there else 'MISSING'}  {what}: {path}")
    lines += [f"  {line}" for line in missing()]
    if missing():
        lines.append("Fix what is missing, then close this window and start the app again.")
    return "\n".join(lines)
