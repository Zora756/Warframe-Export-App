"""Build for Quest, from the app: makes <export>/Quest with Blender, then hands it to Unity.

Only the newest export is used, and only its files are read, never the game's.
"""
import subprocess

import exporter
import steady
import unity
from exporter import Problem

SCRIPT = exporter.ROOT / "Blender-Scripts" / "quest_prep.py"


def build(say, rank="medium"):
    source = unity.newest()
    if source is None:
        raise Problem("There is no finished export yet. Press Export first.")
    if any(name.lower() in ("vrchat.exe", "vrserver.exe") for name, _ in exporter.processes()):
        raise Problem("Close VRChat and SteamVR before building the Quest version.")
    blend = next(source.glob("*_avatar.blend"), None)
    if blend is None:
        raise Problem("That export has no Blender file. Export the warframe again.")
    short = steady.short_of_room(exporter.ROOT)
    if short:
        raise Problem(short)
    say(f"Making the Quest version of {source.name}. Your export itself stays as it is")
    run = subprocess.run([str(exporter.BLENDER), "--background", "--factory-startup", str(blend), "--python-exit-code", "1",
                          "--python", str(SCRIPT), "--", str(source), str(source / "Quest"), rank],
                         capture_output=True, text=True, errors="replace",
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    for line in run.stdout.splitlines():
        if line.startswith("QUEST "):
            say(line[6:])
    problem = next((l for l in run.stdout.splitlines() if l.startswith("PROBLEM:")), None)
    if problem or run.returncode:
        raise Problem(problem[8:].strip() if problem else "Blender could not make the Quest version.")
    unity.ask("quest")
    say("Now Unity builds it. Its answer shows under After the export")
