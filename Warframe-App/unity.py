"""Hands a finished export to the Unity project, which watches a small request file.

Unity takes the export whose moving_parts.json is newest, so newest() uses the same rule.
Nothing here uploads anything.
"""
import json
import time

import exporter
import unitysetup
from exporter import Problem


def project():
    """The project "Set up Unity" makes, beside the app."""
    return unitysetup.PROJECT


def reports():
    return project() / "Reports"


STEPS = {"bring": ("bring in newest", "warframe_log.txt", "Sending to Unity"),
         "build": ("build test", "warframe_build_log.txt", "Building the VRChat test"),
         "film": ("film", None, "Testing movement in Unity"),
         "quest": ("quest", "quest_log.txt", "Building the Quest version")}
PATIENCE = 90  # seconds an open Unity gets to take a request before it is withdrawn
STARTING = 1500  # seconds for a Unity the app started itself; the first start of a project is slow
asked = {}


def newest():
    found = [f.parent for f in exporter.RIGGED.glob("*/moving_parts.json")]
    return max(found, key=lambda d: (d / "moving_parts.json").stat().st_mtime, default=None)


def setup():
    """The "Set up Unity" button."""
    if status()["busy"]:
        raise Problem("Unity is still working on the last request.")
    lines = unitysetup.make()
    started = unitysetup.start(unitysetup.PROJECT)
    lines.append("Unity is starting. The first start takes several minutes. When it is up, "
                 "open its menu VRChat SDK, Show Control Panel, and sign in there before your first test build." if started else "Unity already has it open, so there was nothing to start.")
    asked.clear()
    asked.update(ended={"busy": False, "title": "Set up Unity", "good": True, "lines": lines, "picture": False})


def ask(step):
    if step not in STEPS:
        raise Problem("Unity has no such step.")
    if not reports().is_dir():
        raise Problem("There is no Unity project yet. Press Set up Unity first.")
    if status()["busy"]:
        raise Problem("Unity is still working on the last request.")
    if step == "bring" and newest() is None:
        raise Problem("There is no finished export to send yet. Press Export first.")
    if step == "film":
        open_now = {name.lower() for name, _ in exporter.processes()}
        for program, name in (("vrchat.exe", "VRChat"), ("vrserver.exe", "SteamVR")):
            if program in open_now:
                raise Problem(f"{name} is open. Close VRChat and SteamVR before the movement test.")
    if (reports() / "do_next.txt").exists():
        raise Problem("Another request is already waiting for Unity. Open the Unity project, or try again in a minute.")
    patience = PATIENCE
    if unitysetup.find_unity() is not None:
        if project() == unitysetup.PROJECT and not unitysetup.is_open(project()):
            unitysetup.copy_tools(project())
        if unitysetup.start(project()):
            patience = STARTING
    asked.clear()
    asked.update(step=step, at=time.time(), patience=patience)
    (reports() / "do_next.txt").write_text(STEPS[step][0], encoding="utf-8")


def fresh(name):
    """A report's text, if Unity wrote it after the request."""
    file = reports() / name
    try:
        return file.read_text(encoding="utf-8-sig") if file.stat().st_mtime >= asked["at"] - 0.01 else ""
    except OSError:
        return ""


def film_page():
    """The newest movement film: a page in Reports, and nothing outside it."""
    pages = sorted(reports().glob("* in motion.html"), key=lambda f: f.stat().st_mtime)
    return pages[-1] if pages else None


def film(answer, waited, end, now):
    """Unity answers "started", then "done, or running", then FINISHED with a page, or PROBLEM."""
    if "film: FINISHED" in answer:
        named = answer.split("film: FINISHED", 1)[1].strip()
        if not named or film_page() is None:
            return end(["Unity finished the film but didn't say where its page is. Look in the Reports folder of the Unity project."])
        now["film"] = True
        return end(["The film is ready. Unity opens it in the browser by itself. Quarter speed shows the most."], good=True)
    if "film: PROBLEM:" in answer:
        return end([f"Unity could not finish: {answer.split('film: PROBLEM:', 1)[1].strip()}"])
    if "film:" in answer and "film: started" not in answer and "done, or running" not in answer:
        return end([f"Unity could not start it: {answer.split('film:', 1)[1].strip()}."])
    if waited > 900 + asked.get("patience", 0):
        return end(["Unity has not finished after 15 minutes. Look at the Unity window for a message."])
    now["lines"] = ["Unity is filming the movements. This takes about a minute. Leave its window alone until the film opens."]
    return now


def status():
    """What to show: a title, lines, whether it is still going, and how it ended."""
    if not asked:
        return {"busy": False}
    if "ended" in asked:
        return asked["ended"]
    word, log, title = STEPS[asked["step"]]
    now = {"busy": True, "title": title, "good": False, "lines": [], "picture": False}
    waited, request = time.time() - asked["at"], reports() / "do_next.txt"

    def end(lines, good=False):
        now.update(busy=False, lines=lines, good=good, picture=good and asked["step"] in ("bring", "quest"))
        asked["ended"] = now
        return now

    if request.exists():
        if waited < asked["patience"]:
            now["lines"] = ["Waiting for Unity to take it. If it is showing a message, answer that first." if asked["patience"] == PATIENCE else
                            "Unity is starting. This takes several minutes the first time. Leave its window alone until it has loaded."]
            return now
        try:
            request.unlink()
        except OSError:
            return now  # Unity is taking it at this moment
        return end(["Unity didn't take the request, so it was withdrawn. "
                    "Look at the Unity window for a message, then press the button again."])
    if asked["step"] == "film":
        return film(fresh("did_last.txt"), waited, end, now)
    text, answer = fresh(log).splitlines(), fresh("did_last.txt")
    trouble = next((l for l in text if "PROBLEM:" in l), None)
    if trouble:
        reason = trouble.split("PROBLEM:", 1)[1].strip().removeprefix("System.Exception: ")
        return end([f"Unity could not finish: {reason}"] + [l for l in text if "issue: " in l])
    if any(l.endswith("FINISHED") for l in text):
        keep = [l.split("  ", 1)[-1] for l in text if "VRChat rank" in l or "Phone rank" in l or l.startswith("Triangles ") or "download size" in l]
        done = ("It is in Unity now. It has no VRChat ID yet: paste your old one into Pipeline Manager if you want to update an avatar you uploaded before." if asked["step"] == "bring" else
                "The test avatar is built on this PC. Nothing was uploaded. In VRChat, look under Avatars, Other.")
        if asked["step"] == "quest":  # only the phone numbers matter here
            done = "The Quest version is in Unity, in a scene of its own. Nothing was uploaded. It has no VRChat ID yet: to pair it with your PC avatar, paste that one's ID into Pipeline Manager and press Attach."
            after = next((i for i, l in enumerate(text) if "Phone rank" in l), 0)
            keep = [l for l in text[after:] if "Phone rank" in l or l.startswith("Triangles ") or "download size" in l]
        return end([done, *keep], good=True)
    if word in answer and "started" not in answer and "done, or running" not in answer:
        return end([f"Unity could not start it: {answer.split(word + ':', 1)[-1].strip()}."])
    if waited > 900 + asked.get("patience", 0):
        return end(["Unity has not finished after 15 minutes. Look at the Unity window for a message."])
    now["lines"] = ["Unity is working on it. Leave its window alone until it is done."] + [l.split("  ", 1)[-1] for l in text[-1:]]
    return now
