"""The "Set up Unity" button: finds Unity and the VRChat SDK, and makes a project of our own.

Everything comes from this PC. Nothing is downloaded or installed, and signing in stays
with the person. The project is Warframe-Unity, beside the app.
"""
import json
import os
import shutil
import subprocess
import zipfile
from pathlib import Path

import exporter
from exporter import Problem

VERSION = "2022.3.22f1"
PROJECT = exporter.ROOT / "Warframe-Unity"
TOOLS = exporter.HERE / "unity"
PACKAGES = ("com.vrchat.base", "com.vrchat.avatars")
RESOLVER = "com.vrchat.core.vpm-resolver"  # nice to have; the SDK works without it
UNITY_PACKAGES = {"com.unity.ugui": "1.0.0", "com.unity.textmeshpro": "2.1.6", "com.unity.timeline": "1.7.5",
                  "com.unity.test-framework": "1.1.29"}
MODULES = ("ai androidjni animation assetbundle audio cloth director imageconversion imgui jsonserialize "
           "particlesystem physics physics2d screencapture terrain terrainphysics tilemap ui uielements umbra "
           "unityanalytics unitywebrequest unitywebrequestassetbundle unitywebrequestaudio "
           "unitywebrequesttexture unitywebrequestwww vehicles video vr wind xr").split()
COMPANION = Path(os.environ.get("LOCALAPPDATA", "")) / "VRChatCreatorCompanion"


def read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}


def find_unity():
    """Unity 2022.3.22f1, from the Hub's folder, a second folder set in the Hub, or the Companion."""
    places = [Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Unity" / "Hub" / "Editor"]
    second = read_json(Path(os.environ.get("APPDATA", "")) / "UnityHub" / "secondaryInstallPath.json")
    if isinstance(second, str) and second:
        places.append(Path(second))
    found = [place / VERSION / "Editor" / "Unity.exe" for place in places]
    settings = read_json(COMPANION / "settings.json")
    for path in [*settings.get("preferredUnityEditors", {}).values(), *settings.get("unityEditors", []),
                 settings.get("pathToUnityExe", "")]:
        if isinstance(path, str) and VERSION in path:
            found.append(Path(path))
    return next((f for f in found if f.is_file()), None)


def version_of(name):
    return tuple(int(n) if n.isdigit() else 0 for n in name.split("-")[0].split("."))


def find_package(name):
    """The newest copy of a VRChat package on this PC: a folder in a project, or the Companion's zip."""
    found = []
    projects = [Path(p) for p in read_json(COMPANION / "settings.json").get("userProjects", [])]
    projects += [p for p in exporter.ROOT.iterdir() if p.is_dir()]
    for project in projects:
        folder = project / "Packages" / name
        version = read_json(folder / "package.json").get("version")
        if version:
            found.append((version_of(version), folder))
    for archive in (COMPANION / "Repos" / name).glob(f"{name}-*.zip"):
        found.append((version_of(archive.stem[len(name) + 1:]), archive))
    return max(found, key=lambda f: f[0], default=(None, None))[1]


def missing():
    """What is not on this PC, in words for the page."""
    lines = []
    if find_unity() is None:
        lines.append(f"Unity {VERSION} is missing. Install exactly that version with the Unity Hub or the "
                     "VRChat Creator Companion.")
    if any(find_package(name) is None for name in PACKAGES):
        lines.append("The VRChat SDK is missing. Open the VRChat Creator Companion and make any avatar "
                     "project once; that fetches it.")
    return lines


def add_package(name, source, target):
    if target.is_dir() and read_json(target / "package.json").get("version"):
        return
    if source.is_dir():
        shutil.copytree(source, target, dirs_exist_ok=True)
    else:
        with zipfile.ZipFile(source) as archive:
            archive.extractall(target)


def copy_tools(project):
    """Our own tools, brought up to date every time."""
    shutil.copytree(TOOLS, project / "Assets" / "Warframe-Tools", dirs_exist_ok=True)
    (project / "Reports").mkdir(exist_ok=True)


def make():
    """Creates or completes the project. Returns lines saying what was done."""
    problems = missing()
    if problems:
        raise Problem(" ".join(problems))
    new = not (PROJECT / "ProjectSettings" / "ProjectVersion.txt").is_file()
    (PROJECT / "Packages").mkdir(parents=True, exist_ok=True)
    (PROJECT / "ProjectSettings").mkdir(exist_ok=True)
    versions = {}
    for name in (*PACKAGES, RESOLVER):
        source = find_package(name)
        if source is not None:
            add_package(name, source, PROJECT / "Packages" / name)
            versions[name] = read_json(PROJECT / "Packages" / name / "package.json").get("version")
    if new:
        dependencies = {**UNITY_PACKAGES, **{f"com.unity.modules.{m}": "1.0.0" for m in MODULES}}
        (PROJECT / "Packages" / "manifest.json").write_text(
            json.dumps({"dependencies": dependencies}, indent=2), encoding="utf-8")
        locked = {name: {"version": v, "dependencies": {}} for name, v in versions.items()}
        (PROJECT / "Packages" / "vpm-manifest.json").write_text(json.dumps(
            {"dependencies": {n: {"version": v} for n, v in versions.items()}, "locked": locked}, indent=2),
            encoding="utf-8")
        (PROJECT / "ProjectSettings" / "ProjectVersion.txt").write_text(
            f"m_EditorVersion: {VERSION}\n", encoding="utf-8")
    copy_tools(PROJECT)
    return ["Made the Warframe-Unity project, beside this app." if new else "Warframe-Unity was there already and is up to date."]


def is_open(project):
    """Unity holds its lock file for as long as it has the project open."""
    lock = project / "Temp" / "UnityLockfile"
    if not lock.exists():
        return False
    try:
        with open(lock, "a+b"):
            pass
        import msvcrt
        with open(lock, "r+b") as handle:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        return False
    except OSError:
        return True


def start(project):
    """Starts Unity on the project, unless it is open already. It is left open."""
    if is_open(project):
        return False
    unity = find_unity()
    if unity is None:
        raise Problem(missing()[0])
    subprocess.Popen([str(unity), "-projectPath", str(project)],
                     creationflags=subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS)
    return True
