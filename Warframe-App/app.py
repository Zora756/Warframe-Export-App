"""Warframe export app: a page in the browser, served only to this PC.

Started by "Start Warframe App.cmd", with the Python inside Blender 4.3.
"""
import http.client
import json
import secrets
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import exporter
import finder
import quest
import steady
import trouble
import unity
from catalogue import SIDES, SIGILS, SLOTS, Catalogue
from exporter import Problem
from gamedata import FormatError, Index, read_names

PORT = finder.port()
KEY = secrets.token_urlsafe(16)  # stops other web pages from pressing buttons here
SAVED = exporter.DATA / "outfit.json"
COLOUR_SETS = ("main", "attachments", "syandana")
FILLABLE = ("primary", "secondary", "tertiary", "accents")  # areas that can hold a nebula
state = {"catalogue": None, "problem": None, "advice": [], "busy": False, "lines": [], "result": None, "failed": None}
lock = threading.Lock()
loading = threading.Lock()


def words(error):
    """What the page says about an error: this app's own words as they are, Windows' errors explained."""
    return str(error) if isinstance(error, (Problem, FormatError, ValueError)) else steady.explain(error)


def unexpected(error):
    traceback.print_exc()
    exporter.LAST["fault"] = traceback.format_exc()
    return steady.explain(error)


def load():
    if loading.acquire(blocking=False):  # two tabs may ask at once
        try:
            read_game()
        finally:
            loading.release()


def read_game():
    try:
        # Looked for each time, so that whatever was missing can be put there while the app is open.
        exporter.CACHE, exporter.CLI, exporter.BLENDER = finder.warframe(), finder.extractor(), finder.blender()
        if finder.problem():
            raise Problem(finder.problem())
        stop = steady.cannot_write(exporter.DATA) or steady.short_of_room(exporter.ROOT)
        if stop:
            raise Problem(stop)
        state["advice"] = [*filter(None, [exporter.check_extractor()]), *steady.advice(exporter.ROOT)]
        packages, languages = exporter.game_files()
        state["catalogue"] = Catalogue(Index(packages), read_names(languages))
        state["problem"] = None
    except (Problem, OSError, MemoryError) as error:
        state["problem"] = words(error)
    except Exception as error:
        if not isinstance(error, FormatError):
            unexpected(error)
        (exporter.DATA / "copied_from.txt").unlink(missing_ok=True)  # so the next try takes a fresh copy
        state["problem"] = (f"The game's item list could not be read. {error}\nLet Warframe's launcher finish updating, close it, "
                            "and start this app again. If that doesn't help, a game update has changed the list, and this app needs "
                            "an update too. Look for a newer version where you got it.")


def saved():
    try:
        return json.loads(SAVED.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save(**changes):
    exporter.DATA.mkdir(exist_ok=True)
    with lock:
        steady.write(SAVED, json.dumps({**saved(), **changes}, indent=1))


def split_by_frame():
    """Older versions kept one outfit and one set of colours for everything."""
    old = saved()
    if old.get("choice") and "outfits" not in old:
        frame = old["choice"].get("frame")
        save(outfits={frame: old["choice"]}, frame_colours={frame: old["colours"]} if "colours" in old else {})


def places(frame):
    """Where this warframe's pieces were moved to. Before these were kept for
    each warframe, only the signa's height was saved."""
    old = saved()
    if frame in old.get("places", {}):
        return old["places"][frame]
    if old.get("choice", {}).get("frame") == frame and old["choice"].get("signa") and "signa_y" in old:
        return {"signa": {"x": 0.5, "y": old["signa_y"]}}
    return {}


def valid_places(value):
    return isinstance(value, dict) and all(
        piece in exporter.MOVABLE and isinstance(spot, dict) and {"x", "y"} <= set(spot)
        and all(valid_setting(piece, k, v) for k, v in spot.items()) for piece, spot in value.items())


def valid_setting(piece, name, value):
    if name == "color" and piece in SIGILS:
        return valid_code(value)
    ends = {"x": (0, 1), "y": (0, 1)}
    if piece in SIGILS:
        ends.update(size=exporter.SIGIL_SIZE, turn=(-180, 180))
    return (name in ends and isinstance(value, (int, float)) and not isinstance(value, bool)
            and ends[name][0] <= value <= ends[name][1])


def colours(frame):
    """The colours chosen for this warframe. Others start in the game's default colours."""
    chosen = saved().get("frame_colours", {})
    if frame in chosen:
        return chosen[frame]
    return {}


def valid_code(code):
    return (isinstance(code, str) and len(code) == 7 and code[0] == "#"
            and all(c in "0123456789abcdefABCDEF" for c in code[1:]))


def valid_colours(value):
    return isinstance(value, dict) and all(
        group in COLOUR_SETS and isinstance(slots, dict)
        and all(isinstance(c, list) and all(a in FILLABLE for a in c) if k == "nebula"
                else valid_code(c) or c == "none" and str(k).startswith("energy") for k, c in slots.items())
        for group, slots in value.items())


def work(choice, budget, picker_only, decals, level):
    def say(line):
        state["lines"].append(line)
    try:
        started = time.time()
        result = exporter.run(state["catalogue"], choice, colours(choice.get("frame", "")), budget, picker_only,
                              places(choice.get("frame", "")), decals, level, say)
        result.update(seconds=round(time.time() - started), picker_only=picker_only)
        if result["picker"]:
            save(picker_folder=result["folder"], picker_frame=choice["frame"])
        state["result"] = result
    except (Problem, ValueError) as error:
        state["failed"] = str(error)
    except Exception as error:
        state["failed"] = unexpected(error)
    finally:
        state["busy"] = False


# The colour picker saves through the browser's file window. Here its Save
# button sends the colours to this app instead.
PICKER_HOOK = """<script>
window.showSaveFilePicker=async()=>({createWritable:async()=>{let t="";return{write:async x=>{t+=x},close:async()=>{
const r=await fetch("/api/colours?frame=%s",{method:"POST",headers:{"X-Key":"%s","Content-Type":"application/json"},
body:JSON.stringify({colours:JSON.parse(t),places:window.places||{}})}).catch(()=>0);
if(!r||!r.ok){alert("Not saved. If the app was restarted, close this tab and press Colors and positions in the app again. If its black window is closed, start the app first.");throw new DOMException("","AbortError")}}}}});
</script>"""


# The movement page works the same way. It opens with what was saved before.
MOVEMENT_HOOK = """<script>
window.showSaveFilePicker=async()=>({createWritable:async()=>{let t="";return{write:async x=>{t+=x},close:async()=>{
const r=await fetch("/api/movement?export=%s",{method:"POST",headers:{"X-Key":"%s","Content-Type":"application/json"},body:t}).catch(()=>0);
if(!r||!r.ok){alert("Not saved. If the app was restarted, close this tab and press Check movement in the app again. If its black window is closed, start the app first.");throw new DOMException("","AbortError")}}}}});
</script>"""
MOVEMENT_START = """<script>
{const p=[...document.querySelectorAll("aside p")].find(p=>p.textContent.startsWith("Save as"));
if(p)p.textContent="Save movement keeps this with the export you opened. Then go back to the app and press Send to Unity, even if you sent it before, because Unity only learns of it that way. Without a save, Unity uses the guesses."}
{const old=%s;if(old&&Array.isArray(old.parts)){parts=old.parts;refresh();say("Showing the movement you saved before. Change what you like, then save again to replace it.")}}
</script>"""


# The look of the pages: colors, edges and light. It holds no pictures.
LOOK = {"/ocean.css": "text/css", "/ocean.js": "text/javascript"}
THEME = '<link rel="stylesheet" href="/ocean.css">'


def themed(text, caption):
    """The color and movement pages, with the app's look. An older export gets it too."""
    return (text.replace("</head>", THEME + "</head>", 1)
            .replace("</body>", f'<script src="/ocean.js"></script><script>window.sea?.workshop("{caption}")</script></body>', 1))


def notice(text):
    """A page that only has something to say."""
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Warframe export</title>{THEME}</head>'
            f'<body class="home notice"><p>{text}</p></body></html>')


def export_folder(name):
    """A finished export, by its folder's name, and nothing outside Rigged."""
    return next((f.parent for f in exporter.RIGGED.glob("*/moving_parts.json") if f.parent.name == name), None)


class Page(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    def reply(self, body, kind="application/json", code=200, keep=False):
        if not isinstance(body, bytes):
            body = (body if isinstance(body, str) else json.dumps(body)).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", kind + ("" if kind.startswith("image") else "; charset=utf-8"))
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "max-age=86400" if keep else "no-store")
        self.end_headers()
        self.wfile.write(body)

    def local(self):
        return self.headers.get("Host") in (f"127.0.0.1:{PORT}", f"localhost:{PORT}")

    def do_GET(self):
        url = urlparse(self.path)
        if not self.local():
            return self.reply("", code=403)
        if url.path == "/":
            page = (exporter.HERE / "page.html").read_text(encoding="utf-8")
            return self.reply(page.replace("/*KEY*/", KEY), "text/html")
        if url.path in LOOK:
            return self.reply((exporter.HERE / url.path[1:]).read_bytes(), LOOK[url.path])
        if url.path == "/api/hello":  # a second start asks this, to tell this app from another program
            return self.reply({"app": APP, "home": str(exporter.ROOT)})
        if url.path == "/api/status":
            try:
                running = exporter.game_running()
            except Problem as error:
                running = str(error)
            last = unity.newest()
            return self.reply({"game": running, "latest": last and last.name,
                               "movement": bool(last) and (last / "my_movement.json").is_file(),
                               "unity": unity.status(), "ready": state["catalogue"] is not None,
                               **{k: state[k] for k in ("problem", "advice", "busy", "lines", "result", "failed")}})
        if url.path == "/api/catalogue":
            catalogue = state["catalogue"]
            if catalogue is None:
                return self.reply({}, code=503)
            keep = {k: v for k, v in saved().items() if k in ("budget", "decals", "level")}
            keep["outfits"] = {f: catalogue.by_side(c) for f, c in saved().get("outfits", {}).items()}
            if saved().get("choice"):
                keep["choice"] = catalogue.by_side(saved()["choice"])
            keep["places"] = {f: places(f) for f in catalogue.frames if places(f)}
            return self.reply({
                "sided": list(SIDES),
                "frames": sorted(catalogue.frames.values(), key=lambda f: f["name"]),
                "slots": [{"id": s, "title": title, "items": catalogue.accessories[s]}
                          for s, (_, _, title) in SLOTS.items()]
                         + [{"id": s, "title": title, "items": catalogue.sigils[s]}
                            for s, (_, title) in SIGILS.items()],
                "saved": keep})
        if url.path == "/api/extras":
            asked = parse_qs(url.query)
            frame, skin = asked.get("frame", [""])[0], asked.get("skin", [""])[0]
            catalogue = state["catalogue"]
            if (catalogue is None or frame not in catalogue.frames
                    or not any(s["id"] == skin for s in catalogue.frames[frame]["skins"])):
                return self.reply({"error": "Pick a warframe and a look first. Extra parts belong to one look."}, code=400)
            try:
                return self.reply({"items": exporter.extra_parts(catalogue, frame, skin)})
            except (Problem, OSError) as error:
                return self.reply({"error": words(error)}, code=409)
        if url.path == "/film":
            page = unity.film_page()
            if page is None:
                return self.reply(notice("There is no movement film yet. Press Test movement in Unity in the app first, and Unity will make one."),
                                  "text/html", 404)
            return self.reply(page.read_bytes(), "text/html")
        if url.path == "/api/icon":
            try:
                image = exporter.icon(parse_qs(url.query).get("path", [""])[0])
            except (Problem, OSError):
                image = None
            return self.reply(image or b"", "image/png", 200 if image else 404, keep=bool(image))
        if url.path == "/api/look":
            picture = unity.reports() / "warframe_look.png"
            there = picture.is_file()
            return self.reply(picture.read_bytes() if there else b"", "image/png", 200 if there else 404)
        if url.path == "/movement":
            folder = export_folder(parse_qs(url.query).get("export", [""])[0]) or unity.newest()
            page = folder and folder / "sway_page.html"
            if not page or not page.is_file():
                return self.reply(notice("There is no movement page yet. Press Export in the app first, because the page is made along with the export."), "text/html", 404)
            try:
                before = json.dumps(json.loads((folder / "my_movement.json").read_text(encoding="utf-8-sig")))
            except (OSError, ValueError):
                before = "null"
            text = page.read_text(encoding="utf-8")
            text = text.replace("<head>", "<head>" + MOVEMENT_HOOK % (quote(folder.name, safe=""), KEY), 1)
            start = MOVEMENT_START % before.replace("</", "<\\/")
            return self.reply(themed(text.replace("</body>", start + "</body>", 1), "Fitting room. Mind the fins"), "text/html")
        if url.path == "/picker":
            result = state["result"] or {}
            folder = result.get("folder") or saved().get("picker_folder", "")
            page = Path(folder) / "color_picker.html"
            if not page.is_file():
                page = Path(folder) / "colour_picker.html"  # exports from older versions
            if not folder or not page.is_file():
                return self.reply(notice("There is no color picker yet. Press Colors and positions in the app, and it makes one for the outfit you have on."),
                                  "text/html", 404)
            text = page.read_text(encoding="utf-8")
            hook = PICKER_HOOK % (quote(saved().get("picker_frame", ""), safe=""), KEY)
            mover = (exporter.HERE / "mover.html").read_text(encoding="utf-8")
            text = text.replace("<head>", "<head>" + hook, 1).replace("</body>", mover + "</body>", 1)
            return self.reply(themed(text, "Paint shop. Waterproof"), "text/html")
        self.reply("", code=404)

    def do_POST(self):
        try:
            self.answer_post()
        except ConnectionError:
            raise
        except OSError as error:  # a full disk, a locked file
            self.reply({"error": unexpected(error)}, code=409)

    def answer_post(self):
        length = int(self.headers.get("Content-Length") or 0)
        if not self.local() or self.headers.get("X-Key") != KEY or length > 1_000_000:
            self.close_connection = True
            return self.reply("", code=403)
        try:
            data = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            return self.reply({"error": "That request was not readable."}, code=400)
        url = urlparse(self.path)
        if url.path == "/api/colours":
            frame = parse_qs(url.query).get("frame", [""])[0]
            chosen, moved = data.get("colours"), data.get("places")
            if (not valid_colours(chosen) or not valid_places(moved)
                    or state["catalogue"] is None or frame not in state["catalogue"].frames):
                return self.reply({"error": "Those are not colors and positions."}, code=400)
            save(frame_colours={**saved().get("frame_colours", {}), frame: chosen},
                 places={**saved().get("places", {}), frame: {**places(frame), **moved}})
            return self.reply({"ok": True})
        if url.path == "/api/movement":
            folder = export_folder(parse_qs(url.query).get("export", [""])[0])
            if folder is None or not isinstance(data, dict) or not isinstance(data.get("parts"), list):
                return self.reply({"error": "That is not a movement file for a finished export."}, code=400)
            steady.write(folder / "my_movement.json", json.dumps(data, indent=1))
            return self.reply({"ok": True})
        if self.path == "/api/unity":
            if state["busy"]:
                return self.reply({"error": "Wait until the export has finished, then press it again."}, code=409)
            try:
                with lock:
                    unity.setup() if data.get("step") == "setup" else unity.ask(data.get("step"))
            except (Problem, OSError) as error:
                return self.reply({"error": words(error)}, code=409)
            return self.reply({"ok": True})
        if self.path == "/api/trouble":
            choice = saved().get("choice", {})
            frame = choice.get("frame", "")
            try:
                path = trouble.write(state["catalogue"], choice, colours(frame), state["failed"] or state["problem"], exporter.LAST)
            except OSError as error:
                return self.reply({"error": f"The report could not be written. {steady.explain(error)}"}, code=409)
            subprocess.Popen(f'explorer /select,"{path}"')
            return self.reply({"ok": True, "file": str(path)})
        if self.path == "/api/quest":
            return self.start_quest()
        if self.path == "/api/reload":
            load()
            return self.reply({"ok": state["catalogue"] is not None})
        if self.path == "/api/export":
            return self.start(data)
        self.reply("", code=404)

    def start_quest(self):
        with lock:
            if state["busy"] or unity.status()["busy"]:
                return self.reply({"error": "Wait until the current step has finished, then press it again."}, code=409)
            state.update(busy=True, lines=[], result=None, failed=None)

        def run():
            try:
                quest.build(state["lines"].append)
            except Problem as error:
                state["failed"] = str(error)
            except Exception as error:
                state["failed"] = unexpected(error)
            finally:
                state["busy"] = False

        threading.Thread(target=run, daemon=True).start()
        self.reply({"ok": True})

    def start(self, data):
        choice = {k: v for k, v in (data.get("choice") or {}).items() if isinstance(v, str) and v}
        budget, decals = data.get("budget"), bool(data.get("decals"))
        level = data.get("level", 3)
        if level not in (1, 2, 3, 4, 5):
            return self.reply({"error": "The detail level goes from 1 to 5."}, code=400)
        if state["catalogue"] is None:
            return self.reply({"error": state["problem"] or "Still reading the item list. Try again in a moment."}, code=409)
        if not isinstance(budget, int) or not 5000 <= budget <= 500000:
            return self.reply({"error": "The triangle budget must be from 5,000 to 500,000."}, code=400)
        with lock:
            if state["busy"]:
                return self.reply({"error": "An export is already running. One at a time, please."}, code=409)
            state.update(busy=True, lines=[], result=None, failed=None)
        frame = choice.get("frame", "")
        moved = {**saved().get("places", {}), frame: places(frame)}
        outfits = {**saved().get("outfits", {}), choice.get("frame", ""): choice}
        save(choice=choice, outfits=outfits, places=moved, budget=budget, decals=decals, level=level)
        threading.Thread(target=work, daemon=True,
                         args=(choice, budget, bool(data.get("picker_only")), decals, level)).start()
        self.reply({"ok": True})


class Server(ThreadingHTTPServer):
    allow_reuse_address = False  # on Windows, True would let two copies share the port
    daemon_threads = True

    def handle_error(self, request, address):
        if not isinstance(sys.exc_info()[1], ConnectionError):  # a closed tab is no fault
            super().handle_error(request, address)


APP = "warframe-export"


def who_has(port):
    """Who answers on that port: "us" (this same app), "old" (an earlier version of it) or None."""
    def ask(path):
        talk = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
        try:
            talk.request("GET", path)
            return talk.getresponse().read(200_000)
        finally:
            talk.close()
    try:
        try:
            hello = json.loads(ask("/api/hello"))
            if hello.get("app") == APP:
                return "us" if hello.get("home") == str(exporter.ROOT) else None
        except (ValueError, AttributeError):
            pass
        return "old" if b"<title>Warframe export</title>" in ask("/") else None
    except (OSError, http.client.HTTPException):
        return None


def open_door():
    """The server, on the usual port or the next free one. None if this app is open already."""
    global PORT
    for port in (*range(PORT, min(PORT + 10, 65536)), 0):  # 0 lets Windows pick any
        try:
            server = Server(("127.0.0.1", port), Page)
        except OSError:
            owner = port and who_has(port)
            if owner == "us":
                PORT = port
                return None
            if owner == "old":
                sys.exit("Another version of this app is still open. Close its black window first, then start this one again.")
            continue
        if port != PORT:
            print(f"Another program already uses port {PORT}, so this app took {server.server_port}. Nothing is wrong.")
        PORT = server.server_port
        return server
    sys.exit("Windows didn't let this app open a page for your browser, on any port. Security software can do that. "
             "Look there for a message about Python or Blender.")


def show_page(address):
    try:
        shown = webbrowser.open(address)
    except (OSError, webbrowser.Error):
        shown = False
    if not shown:
        print(f"No browser opened by itself. Open one and go to {address}", flush=True)


def main():
    steady.keep_window_awake()
    show = "--no-browser" not in sys.argv
    server = open_door()
    address = f"http://127.0.0.1:{PORT}/"
    if server is None:
        print("The app is already open, so its page is shown instead of starting a second one.")
        if show:
            show_page(address)
        return
    print(finder.report(), flush=True)
    try:
        split_by_frame()
    except OSError:
        pass  # read_game says what is wrong with the folder
    threading.Thread(target=load, daemon=True).start()
    print(f"Warframe export app 0.9.2 beta is running at {address}\n\n"
          "KEEP THIS WINDOW OPEN. It is the app itself. The page in your browser only shows it.\n"
          "Close it to stop the app. If the page stops responding, start the app again and reload the page.",
          flush=True)
    if show:
        show_page(address)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
