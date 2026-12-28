"""Keeps the app standing on PCs other than the one it was made on.

Windows' own errors in plain words, files that are never left half written, and a look
at the folder and the disk before work starts. No game file is opened here.
"""
import contextlib
import ctypes
import os
import platform
import re
import shutil
import tempfile
import uuid
from pathlib import Path

GIGABYTE = 1024 ** 3
ROOM = 2  # gigabytes that must be free beside the app; a big export takes about a quarter of one
ROOM_TEMP = 0.5  # and on the disk with Windows' temporary folder
LONG = 100  # letters in the app's own folder; the game's names add up to 150 more, and Windows stops at 260
LONG_FOR_UNITY = 78  # the VRChat SDK's names add up to 180 more, and Unity stops at 260 whatever Windows allows

FULL, BLOCKED, POLICY, BUSY, REFUSED, NOT_A_PROGRAM = (
    {39, 112}, {225, 226}, {1260, 4551}, {32, 33}, {5, 19}, {193, 216})


def explain(error):
    """What to tell the person about an error from Windows."""
    if isinstance(error, MemoryError):
        return ("This PC ran out of memory. Close other big programs, such as games, browsers with many tabs or "
                "Unity, and try again.")
    if not isinstance(error, OSError):
        return f"Something went wrong that this app didn't expect: {error}"
    code, file = getattr(error, "winerror", None), str(error.filename or "")
    where = f" The file is {file}." if file else ""
    if error.errno == 28 or code in FULL:
        return "The disk is full, so the work stopped halfway. Free some space and try again." + where
    if code in BLOCKED:
        return ("Windows' virus protection blocked a file this app needs." + where + " Open Windows Security, Protection "
                "history, to see why. Whether to allow it is your decision, so check first that it came from the right page.")
    if code in POLICY:
        return ("Windows is set to block programs it doesn't know, through Smart App Control or a rule on this PC, and it "
                "blocked one this app needs." + where)
    if code in NOT_A_PROGRAM:
        return "That file is not a program Windows can start. It may be damaged or only half downloaded, so download it again." + where
    if code in BUSY:
        return "Another program is holding a file this app needs. Close it, or wait a moment, and try again." + where
    if code == 206 or len(file) > 250:
        return ("A file name got too long for Windows. Move the whole app folder to a short place, such as "
                "C:\\Warframe-Export-App, and start it from there." + where)
    if error.errno == 13 or code in REFUSED:
        return ("Windows refused access to a file or folder. Another program may have it open, or the folder is protected. "
                "If it happens again, move the whole app folder to a place of your own, such as C:\\Warframe-Export-App." + where)
    return f"Windows reported a problem with a file: {error.strerror or error}." + where


def _spare(path):
    return path.with_name(f"{path.name[:40]}.{uuid.uuid4().hex[:6]}.part")


def _swap(spare, path):
    try:
        os.replace(spare, path)
    except OSError:
        with contextlib.suppress(OSError):
            spare.unlink()
        raise


def write(path, data):
    """Write a file whole or not at all, so that a full disk or a closed window can't leave half of one."""
    path = Path(path)
    spare = _spare(path)
    try:
        spare.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
    except OSError:
        with contextlib.suppress(OSError):
            spare.unlink()
        raise
    _swap(spare, path)


def copy(source, path):
    """The same for a copy."""
    path = Path(path)
    spare = _spare(path)
    try:
        shutil.copyfile(source, spare)
    except OSError:
        with contextlib.suppress(OSError):
            spare.unlink()
        raise
    _swap(spare, path)


def _free(folder):
    try:
        return shutil.disk_usage(folder).free / GIGABYTE
    except OSError:
        return None


def _disk(folder):
    return Path(folder).drive or str(folder)


def short_of_room(root):
    """A sentence if there is too little disk space to start an export, or None."""
    for folder, needed, why in ((root, ROOM, "where this app is"),
                                (tempfile.gettempdir(), ROOM_TEMP, "where Windows keeps temporary files")):
        free = _free(folder)
        if free is not None and free < needed:
            return (f"Disk {_disk(folder)}, {why}, has only {free:.1f} GB free, and an export needs {needed:g} GB of room "
                    "to work in. Free some space and try again. Old exports in the Rigged folder are a good place to look.")
    return None


def cannot_write(*folders):
    """A sentence if this app may not write in its own folders, or None."""
    for folder in folders:
        test = Path(folder) / f"write-test-{uuid.uuid4().hex[:6]}.txt"
        try:
            Path(folder).mkdir(parents=True, exist_ok=True)
            test.write_text("This file only checks that the app can write here. It can be deleted.", encoding="utf-8")
            test.unlink()
        except OSError as error:
            if error.errno == 28 or getattr(error, "winerror", None) in FULL:
                return explain(error)
            return (f"This app can't write in its own folder, {folder}. It keeps its files and your exports there. Move the "
                    "whole app folder to a place of your own, such as C:\\Warframe-Export-App, and start it from there. "
                    "Program Files doesn't allow it, and the ransomware protection in Windows Security can block Documents and the Desktop.")
    return None


def long_names_allowed():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\FileSystem") as key:
            return winreg.QueryValueEx(key, "LongPathsEnabled")[0] == 1
    except (ImportError, OSError):
        return False


def advice(root):
    """Things that don't stop the app, but that are better changed early."""
    found, text = [], str(root)
    clouds = {os.environ.get(name) for name in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial")} - {None, ""}
    if any(text.lower().startswith(cloud.lower().rstrip("\\") + "\\") for cloud in clouds):
        found.append("This app is in a OneDrive folder. OneDrive would upload every export, and it can hold files while the app "
                     "needs them. A folder outside OneDrive, such as C:\\Warframe-Export-App, saves you the trouble.")
    if len(text) > LONG and not long_names_allowed():
        found.append(f"The name of this app's folder is {len(text)} letters long, and Windows stops at 260 for a whole file name. "
                     "Some game files won't fit. Move the app folder to a shorter place, such as C:\\Warframe-Export-App.")
    return found


def too_long_for_unity(root):
    """A sentence if Unity could not open the VRChat SDK's files here, or None."""
    if len(str(root)) <= LONG_FOR_UNITY:
        return None
    return (f"The name of this app's folder is {len(str(root))} letters long, and Unity can't open files whose whole name passes 260. "
            f"With the VRChat SDK in it, {LONG_FOR_UNITY} is the most that fits. Close Unity and this app, move the whole app folder to a "
            "shorter place, such as C:\\Warframe-Export-App, start the app from there and press Set up Unity again.")


@contextlib.contextmanager
def plain_path(folder, near):
    """The folder under a name of plain letters, as seen from the folder `near`.

    The extractor can't open names with letters outside this PC's own alphabet. For those, a
    junction (a signpost Windows keeps) stands in for the time of one call. Only the signpost
    is removed afterward; what it points to is never touched."""
    if str(folder).isascii():
        yield str(folder)
        return
    import _winapi
    link = Path(tempfile.gettempdir()) / f"wf-link-{uuid.uuid4().hex[:8]}"
    _winapi.CreateJunction(str(folder), str(link))
    try:
        yield os.path.relpath(link, near)
    finally:
        os.rmdir(link)  # refuses to remove anything but the signpost


def hide_person(text):
    """A report without the name of the person's Windows account."""
    home = os.path.expanduser("~")
    for name in {home, home.replace("\\", "/"), home.replace("\\", "\\\\")}:
        if len(name) > 3:
            text = re.sub(re.escape(name), lambda _: "(your user folder)", text, flags=re.IGNORECASE)
    account = os.environ.get("USERNAME", "")
    if len(account) > 2:
        text = re.sub(r"(?i)([\\/]Users[\\/]+)" + re.escape(account) + r"(?=[\\/\"'\s]|$)", lambda m: m[1] + "(you)", text)
    return text


def this_pc(root):
    """What a helper needs to know about the PC, for the trouble report."""
    free = _free(root)
    return [f"Windows: {platform.version()} {platform.machine()}, Python {platform.python_version()}",
            f"App folder: {root} ({len(str(root))} letters)",
            f"Temporary folder: {tempfile.gettempdir()}",
            f"Free space beside the app: {'unknown' if free is None else f'{free:.1f} GB'}",
            f"Long file names allowed: {'yes' if long_names_allowed() else 'no'}"]


def keep_window_awake():
    """Clicking in the black window normally freezes the program in it until a key is pressed.
    This turns that off for this one window."""
    with contextlib.suppress(Exception):
        kernel = ctypes.WinDLL("kernel32")
        kernel.GetStdHandle.restype = ctypes.c_void_p
        handle, mode = ctypes.c_void_p(kernel.GetStdHandle(-10)), ctypes.c_ulong()
        if kernel.GetConsoleMode(handle, ctypes.byref(mode)):
            kernel.SetConsoleMode(handle, (mode.value & ~0x40) | 0x80)
