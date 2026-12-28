"""Where things are on this PC, and what is missing.

Anything in settings.txt wins. Otherwise the usual places are looked at. Only names and
dates of Warframe's folders are checked here; no game file is opened.
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SETTINGS = ROOT / "settings.txt"
BLENDER_VERSION = "4.3"
EXTRACTOR_PAGE = "https://github.com/Puxtril/Warframe-Exporter/releases/tag/v2.17.1"
EXTRACTOR_SIZE = 1833472  # version 2.17.1; the start file looks for the same
MARK = "H.Misc.toc"  # a file every complete Cache.Windows folder has


def settings():
    found = {}
    try:
        raw = SETTINGS.read_bytes()
    except OSError:
        return found
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):  # Notepad can save it in any of these ways
        text = raw.decode("utf-16", "replace")
    else:
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("mbcs", "replace")
    for line in text.splitlines():
        key, mark, value = line.partition("=")
        value = value.strip().strip('"').strip()
        if mark and not key.lstrip().startswith("#") and value:
            found[key.strip().lower()] = os.path.expandvars(value)
    return found


def registry(root, path, name):
    try:
        import winreg
        with winreg.OpenKey(getattr(winreg, root), path) as key:
            value = winreg.QueryValueEx(key, name)[0]
            return value if isinstance(value, str) else ""
    except (ImportError, OSError):
        return ""


def steam_libraries():
    homes = [registry("HKEY_CURRENT_USER", r"Software\Valve\Steam", "SteamPath"),
             registry("HKEY_LOCAL_MACHINE", r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
             os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), "Steam")]
    libraries = []
    for home in map(Path, filter(None, homes)):
        libraries.append(home)
        for listing in (home / "steamapps" / "libraryfolders.vdf", home / "config" / "libraryfolders.vdf"):
            try:
                listed = listing.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            libraries += [Path(p.replace("\\\\", "\\")) for p in re.findall(r'"(?:path|\d+)"\s+"([^"]*[\\/][^"]*)"', listed)]
    return list(dict.fromkeys(libraries))


def epic_folders():
    """Where the Epic Games launcher says it put its games."""
    found = []
    for file in (Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "Epic/EpicGamesLauncher/Data/Manifests").glob("*.item"):
        try:
            entry = json.loads(file.read_text(encoding="utf-8-sig"))
            if "warframe" in str(entry.get("DisplayName", "")).lower():
                found.append(Path(entry["InstallLocation"]))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
    return found


def cache_in(folder):
    """The Cache.Windows folder in or at a folder a person or a launcher names."""
    folder = Path(folder)
    if folder.suffix.lower() == ".exe":
        folder = folder.parent
    if folder.name.lower() == "cache.windows":
        return folder
    for inside in ("", "Downloaded/Public", "Public", "Warframe", "steamapps/common/Warframe"):
        if (folder / inside / "Cache.Windows").is_dir():
            return folder / inside / "Cache.Windows"
    for above in list(folder.parents)[:2]:  # a folder inside the game's own, such as Tools
        if (above / "Cache.Windows").is_dir():
            return above / "Cache.Windows"
    return folder / "Cache.Windows"


def warframe():
    """Warframe's Cache.Windows folder. A path that does not exist means it was not found."""
    chosen = settings().get("warframe")
    if chosen:
        return cache_in(chosen)
    usual = [library / "steamapps" / "common" / "Warframe" for library in steam_libraries()]
    usual += epic_folders()
    own = registry("HKEY_CURRENT_USER", r"Software\Digital Extremes\Warframe\Launcher", "DownloadDir")
    local = os.environ.get("LOCALAPPDATA")
    usual += [Path(own)] if own else []
    usual += [Path(local) / "Warframe"] if local else []  # the game's own launcher, without Steam
    found = []
    for place in usual:
        cache = cache_in(place)
        try:
            found.append(((cache / MARK).stat().st_mtime, cache))
        except OSError:
            continue
    # An old copy can be left behind on another disk, so the one updated last wins.
    return max(found, key=lambda f: f[0])[1] if found else usual[0] / "Cache.Windows"


def blender():
    """The Blender whose Python runs this app. The start file has already found the right one."""
    home = Path(sys.executable).resolve().parents
    if len(home) > 3 and home[2].name == BLENDER_VERSION and (home[3] / "blender.exe").is_file():
        return home[3] / "blender.exe"
    chosen = settings().get("blender")
    if chosen:
        chosen = Path(chosen)
        return chosen if chosen.name.lower() == "blender.exe" else chosen / "blender.exe"
    programs = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
    return programs / "Blender Foundation" / f"Blender {BLENDER_VERSION}" / "blender.exe"


def extractor():
    chosen = settings().get("extractor")
    places = [ROOT / "Tools", ROOT, ROOT / "Warframe-App"]  # the last two are easy mistakes
    if chosen:
        if Path(chosen).suffix.lower() == ".exe":
            return Path(chosen)
        places = [Path(chosen)]
    for place in places:
        found = sorted(f for f in (*place.glob("*.exe"), *place.glob("*/*.exe"))
                       if re.match(r"warframe[-_ ]?exporter[-_ ]?cli", f.name, re.I))
        found.sort(key=lambda f: f.stat().st_size != EXTRACTOR_SIZE)  # a half download or another version comes last
        if found:
            return found[0]
    return places[0] / "Warframe-Exporter-CLI_Windows.exe"


def wrong_extractor():
    """The version with a window, or for Linux, or one of the project's zip files, if that is what is there."""
    if (ROOT / "Tools").is_dir():
        for file in sorted((ROOT / "Tools").iterdir()):
            if file.name.lower().startswith("warframe-exporter") and file.suffix != ".part":  # .part: the start file's own
                return file.name
    return None


def port():
    chosen = settings().get("port", "")
    return int(chosen) if chosen.isdigit() and 1024 <= int(chosen) <= 65535 else 8765


def missing():
    """What the app cannot work without and did not find, in plain words."""
    lines = []
    if not blender().is_file():
        lines.append(f"Blender {BLENDER_VERSION} was not found at {blender()}. Write the folder it is in on the blender= line of "
                     f"{SETTINGS}, then close the black window and start this app again.")
    if not extractor().is_file():
        wrong = wrong_extractor()
        lines.append((f"There is a {wrong} in the Tools folder, but this app needs the version for Windows without a window. "
                      if wrong else "The extractor is not here yet. ")
                     + "The easy way: close the black window, start this app again and press Y, and it gets the right one. "
                     f"By hand: download Warframe-Exporter-CLI_Windows.exe from {EXTRACTOR_PAGE} and put it in {ROOT / 'Tools'}. "
                     "If you did that and it is gone, virus protection may have taken it away. Windows Security, "
                     "Protection history, says so if it did.")
    cache = warframe()
    if not cache.is_dir():
        lines.append(f"Warframe was not found (looked for {cache}). Open {SETTINGS} with Notepad, write the folder Warframe is "
                     "installed in after warframe= and save it. In Steam, right-click Warframe, Manage, Browse local files "
                     "shows you that folder.")
    elif not (cache / MARK).is_file():
        lines.append(f"The Warframe in {cache} is not complete. Start its launcher once, let it finish downloading, and close it. "
                     f"If your Warframe is somewhere else, write its folder after warframe= in {SETTINGS}.")
    return lines


def problem():
    """The same for the page, which looks again by itself."""
    lines = missing()
    return "\n\n".join([*lines, "This page looks again every few seconds and carries on by itself once everything is there."]) if lines else ""


def report():
    """The first-run check, for the black window."""
    cache = warframe()
    lines = ["Checking this PC:"]
    for what, path, there in (("Blender", blender(), blender().is_file()),
                              ("Extractor", extractor(), extractor().is_file()),
                              ("Warframe", cache, (cache / MARK).is_file())):
        lines.append(f"  {'found  ' if there else 'MISSING'}  {what}: {path}")
    wanting = missing()
    lines += [f"\n  {line}" for line in wanting]
    if wanting:
        lines.append("\nThe page in your browser says the same, and carries on by itself once everything is there.")
    return "\n".join(lines)


def lacks_runtime():
    """Does the extractor fail for want of a current Microsoft Visual C++ runtime? Asked by the start file."""
    import ctypes
    ctypes.windll.kernel32.SetErrorMode(0x8003)  # no error box from Windows; the start file explains it
    try:
        code = subprocess.run([str(extractor()), "--version"], capture_output=True, timeout=60,
                              creationflags=subprocess.CREATE_NO_WINDOW).returncode & 0xFFFFFFFF
    except (OSError, subprocess.SubprocessError):
        return False  # missing or blocked, which the app itself explains
    return code in (0xC0000135, 0xC0000139, 0xC0000005)  # missing, too old to have a function, too old and crashing


if __name__ == "__main__" and sys.argv[1:] == ["runtime"]:
    sys.exit(3 if lacks_runtime() else 0)
