"""The trouble report: one file with the error, the outfit and the logs.

It starts with a few plain words naming the piece that caused the failure, when the logs
say which. It holds no game files and nothing is sent anywhere.
"""
import json
import re
import time
from pathlib import Path

import exporter
import steady
import unity

FOLDER = exporter.ROOT / "Trouble-Reports"


def item_name(catalogue, choice, slot):
    """What the person picked for this slot, by the name the app shows."""
    wanted = choice.get(slot)
    if catalogue is not None and wanted:
        items = [*catalogue.accessories.get(slot, []), *catalogue.sigils.get(slot, [])]
        for skin in catalogue.frames.get(choice.get("frame", ""), {}).get("skins", []):
            items.append(skin)
        found = next((i.get("name") for i in items if i.get("id") == wanted), None)
        if found:
            return found
    return None


def piece_at_fault(problem, lines, parts):
    """The part the failure belongs to, or None."""
    ids = {p["id"]: p for p in parts}
    named = re.search(r"\(part: ([^)]+)\)", problem) or re.search(r"\b(\w+_\d+|body) has ", problem)
    if named and named.group(1) in ids:
        return ids[named.group(1)]
    for part in parts:
        if Path(part["file"]).stem in problem:
            return part
    steps = [l[6:] for l in lines if l.startswith("STEP: ")]
    if steps and steps[-1].startswith("Placing "):
        return ids.get(steps[-1][8:])
    return None


def plain_words(catalogue, choice, problem, lines, parts):
    if not problem:
        return ["No export has failed since the app was started, so there is no culprit to name. The logs below are from the last work done."]
    part = piece_at_fault(problem, lines, parts)
    if part is None:
        steps = [l[6:] for l in lines if l.startswith("STEP: ")]
        where = f" It happened while: {steps[-1].lower()}." if steps else ""
        return ["The logs don't point to one piece." + where, "What went wrong: " + problem]
    slot = part.get("piece") or part.get("slot", "")
    title = item_name(catalogue, choice, slot) or item_name(catalogue, choice, part.get("slot", ""))
    what = f"the {slot.replace('_', ' ')} piece" + (f", {title}" if title else "")
    return [f"The piece that caused it is {what} (file {Path(part['file']).name}).",
            "Try the export again without it. What went wrong: " + problem]


def tail(path, count=60):
    try:
        lines = Path(path).read_text(encoding="utf-8-sig", errors="replace").splitlines()
    except OSError:
        return []
    return lines[-count:]


def write(catalogue, choice, colours, problem, last):
    """Writes the report and returns its path."""
    lines, parts = last.get("lines", []), last.get("parts", [])
    if not problem:
        for name in ("warframe_log.txt", "warframe_build_log.txt"):
            said = next((l for l in tail(unity.reports() / name) if "PROBLEM:" in l), None)
            if said:
                problem = "Unity: " + said.split("PROBLEM:", 1)[1].strip()
                lines, parts = [], []
                break
    out = ["WARFRAME APP TROUBLE REPORT", time.strftime("%Y-%m-%d %H:%M"), ""]
    out += plain_words(catalogue, choice, problem, lines, parts)
    out += ["", "--- This PC ---", *steady.this_pc(exporter.ROOT), f"Warframe: {exporter.CACHE}",
            f"Extractor: {exporter.CLI}", f"Blender: {exporter.BLENDER}"]
    out += ["", "--- Outfit ---", json.dumps(choice, indent=1), "", "--- Colors ---", json.dumps(colours, indent=1)]
    out += ["", "--- Pieces ---"] + [f"{p['id']}: {p['file']}" for p in parts]
    out += ["", "--- Blender ---"] + lines[-250:]
    out += ["", "--- Extractor ---", *last.get("extractor", [])] if last.get("extractor") else []
    out += ["", "--- Fault in the app ---", last["fault"]] if last.get("fault") else []
    for name in ("warframe_log.txt", "warframe_build_log.txt", "did_last.txt", "compile_log.txt"):
        found = tail(unity.reports() / name)
        if found:
            out += ["", f"--- Unity: {name} ---"] + found
    FOLDER.mkdir(exist_ok=True)
    path = FOLDER / f"trouble_{time.strftime('%Y%m%d-%H%M%S')}.txt"
    path.write_text(steady.hide_person("\n".join(out) + "\n"), encoding="utf-8")
    return path
