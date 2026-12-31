"""The local page behind `touchme`. Only this Mac can reach it."""

import json
import secrets
import subprocess
import threading
import traceback
import webbrowser
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import count
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import cv2

from .lettering import Lettering
from .play import Player
from .preview import Clip, Previewer
from .problem import Problem, Stopped
from .queue import Item, Queue
from .settings import NATURAL, PROFILES, Profiles, Settings
from .transcript import Transcript

PAGE = Path(__file__).with_name("ui")
FILES = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
         "/captions.js": ("captions.js", "text/javascript"),
         "/style.css": ("style.css", "text/css")}
PORT = 8765  # or any free one if this is taken


def ask(script: str) -> list[str]:
    """Show a normal Mac file dialog. Returns the chosen paths, or none if cancelled."""
    done = subprocess.run(["osascript", "-l", "JavaScript", "-e", script],
                          capture_output=True, text=True)
    if done.returncode:
        if "-128" in done.stderr:  # the person pressed Cancel
            return []
        raise Problem("The file window couldn't be opened.")
    return json.loads(done.stdout)


_DIALOG = """const app = Application.currentApplication(); app.includeStandardAdditions = true;
app.activate(); JSON.stringify([].concat(app.%s).map(String))"""
PICK_VIDEOS = _DIALOG % """chooseFile({withPrompt: "Choose videos to retouch",
    ofType: ["public.movie"], multipleSelectionsAllowed: true})"""
PICK_FOLDER = _DIALOG % 'chooseFolder({withPrompt: "Choose where to save results"})'


class App:
    """What the page can ask for."""

    def __init__(self, profiles_path=PROFILES, ask=ask):
        self.ask = ask
        self.profiles = Profiles(profiles_path)
        self.preferences = profiles_path.with_name("preferences.json")
        self.clips: dict[str, Clip] = {}
        self.preview = Previewer()
        self.player = Player()
        self.queue = Queue()
        self.results: dict[str, tuple[Item, Clip | None]] = {}  # latest per video
        self.transcripts: dict[str, Transcript] = {}
        self._listening = threading.Lock()  # one video at a time
        self._moving = threading.Lock()  # one two-second preview at a time
        self._cancel, self._progress = threading.Event(), 0.0
        self._ids = count(1)
        self.session = secrets.token_hex(4)
        self.folder = self._remembered_folder()

    def _remembered_folder(self):
        try:
            folder = Path(json.loads(self.preferences.read_text())["folder"])
        except (OSError, ValueError, KeyError, TypeError):
            return None
        return folder if folder.is_dir() else None

    def clip(self, key) -> Clip:
        if key not in self.clips:
            raise Problem("This video is no longer in the list.")
        return self.clips[key]

    def close(self):
        self._cancel.set()
        self.queue.stop()
        self.player.close()

    def saved(self, key) -> Clip:
        """The finished video, for showing next to the original."""
        item, clip = self.results.get(key, (None, None))
        if item is None or item.output is None:
            raise Problem("This video hasn't been retouched yet.")
        if not item.output.exists():
            raise Problem(f"{item.output.name} has been moved or deleted.")
        if clip is None:
            clip = Clip(f"{key}-{item.output.name}", item.output)
            self.results[key] = (item, clip)
        return clip

    def idle(self):
        if self.queue.running:
            raise Problem("Previews are paused while the queue runs.")

    def number(self, clip, value) -> int:
        number = int(value)
        if not 0 <= number < len(clip.times):
            raise Problem("There is no such frame.")
        return number

    # Each of these answers one request and returns something JSON can hold.

    def state(self):
        folder = self.folder and str(self.folder).replace(str(Path.home()), "~", 1)
        return {"session": self.session, "folder": folder,
                "videos": [self.describe(c) for c in self.clips.values()],
                "default": self.profiles.default, **self.progress(),
                "profiles": [{"name": n, "builtin": n == NATURAL, "v": asdict(self.profiles.get(n))}
                             for n in self.profiles.names()]}

    @staticmethod
    def describe(clip):
        info = clip.info
        return {"id": clip.key, "name": clip.path.name, "w": info.width, "h": info.height,
                "fps": float(info.fps), "dur": info.duration}

    def progress(self):
        """How the queue and the two-second preview are getting on."""
        for item in self.queue.items:
            if item.status == "done" and self.results.get(item.id, (None,))[0] is not item:
                if item.settings.captions.on and item.id in self.clips:
                    if item.id not in self.transcripts:  # the queue listened to it and kept it
                        self.transcripts[item.id] = Transcript.of(self.clips[item.id].info)
                    item.words = self.transcripts[item.id].mark
                self.results[item.id] = (item, None)
        return {"running": self.queue.running, "left": self.queue.seconds_left(),
                "queue": [i.describe() for i in self.queue.items],
                "saved": {k: i.describe() for k, (i, _) in self.results.items()},
                "moving": self._progress}

    def run(self, videos):
        clips = [(self.clip(v["id"]), Settings(**v["settings"])) for v in videos]
        self._cancel.set()
        self.preview.forget()
        self.queue.start([Item(c.key, c.path, len(c.times), s) for c, s in clips], self.folder)
        return self.progress()

    def stop(self):
        self.queue.stop()
        return self.progress()

    def two_seconds(self, clip, number, settings):
        self.idle()
        self._cancel.set()  # the newest request wins
        with self._moving:
            self._cancel.clear()

            def progress(share):
                self._progress = share
                if self._cancel.is_set():
                    raise Stopped

            self._progress = 0.0
            return self.player.two_seconds(clip, number, settings, self.preview, progress)

    def transcript(self, id) -> Transcript:
        clip = self.clip(id)
        with self._listening:
            if id not in self.transcripts:
                self.idle()  # the speech model would crowd out the retouching
                self.transcripts[id] = Transcript.of(clip.info)
            return self.transcripts[id]

    def captions(self, id, settings, change=None):
        """The captions of a video, after making a change to them if there is one."""
        words = self.transcript(id)
        look, whole = Settings(**settings).captions, None
        if change:
            self.idle()
            kind = change["kind"]
            if kind in ("retype", "split", "join"):
                now = words.captions(look, change.get("whole"))
                at = int(change["at"])
                if not 0 <= at < len(now) or change["version"] != words.version:
                    raise Problem("The captions changed in the meantime. Try that again.")
                if kind == "retype":
                    place = words.retype(now[at], str(change["text"]))
                    whole = place if change.get("typing") and place[1] > place[0] else None
                elif kind == "split":
                    words.split(now[at], int(change["word"]))
                elif at:
                    words.join(now[at - 1], now[at])
            elif kind == "move":
                words.move(change["to"])
            elif kind in ("reset", "undo"):
                getattr(words, kind)()
            else:
                raise Problem("Bad request.")
        return {"version": words.version, "mark": words.mark, "edited": words.edited, "position": words.position,
                "whole": whole, "list": [
                    {"text": c.text, "start": c.start, "end": c.end,
                     "says": [w.start for w in c.words], "mine": any(w.mine for w in c.words)}
                    for c in words.captions(look, whole)]}

    def sticker(self, id, settings, at, said, whole=None):
        """One drawn caption: (PNG, its width and height and empty edge as shares of the frame,
        and where its middle and bottom go)."""
        info, words = self.clip(id).info, self.transcript(id)
        look = Settings(**settings).captions
        captions = words.captions(look, whole)
        if not 0 <= at < len(captions):
            raise Problem("There is no such caption.")
        scale = min(1, 1920 / max(info.width, info.height))
        width, height = round(info.width * scale), round(info.height * scale)
        letters = Lettering(captions, look, width, height, info.is_hlg, words.position)
        picture, edge = letters.sticker(at, said)
        ok, data = cv2.imencode(".png", picture[..., [2, 1, 0, 3]])
        if not ok:
            raise RuntimeError("Could not draw this caption")
        tall, wide = picture.shape[:2]
        return data.tobytes(), [wide / width, tall / height, edge / width, edge / height,
                                *letters.position]

    def cancel(self):
        self._cancel.set()
        return {}

    def reveal(self, id):
        subprocess.run(["open", "-R", str(self.saved(id).path)], check=False)
        return {}

    def add(self):
        problems, added = [], []
        known = {c.path for c in self.clips.values()}
        for path in map(Path, self.ask(PICK_VIDEOS)):
            if path in known:
                problems.append(f"{path.name} is already in the list.")
                continue
            try:
                clip = Clip(f"v{next(self._ids)}", path)
            except Problem as problem:
                problems.append(f"{path.name}: {problem}")
                continue
            self.clips[clip.key] = clip
            added.append(self.describe(clip))
        return {"added": added, "problems": problems}

    def remove(self, id):
        if self.queue.running and any(i.id == id and i.status in ("waiting", "running")
                                      for i in self.queue.items):
            raise Problem("Stop the queue before removing this video.")
        self.results.pop(id, None)
        self.transcripts.pop(id, None)
        self.clips.pop(id, None)
        return {}

    def set_folder(self, clear=False):
        if not clear:
            chosen = self.ask(PICK_FOLDER)
            if not chosen:
                return self.state()
            self.folder = Path(chosen[0])
        else:
            self.folder = None
        self.preferences.parent.mkdir(parents=True, exist_ok=True)
        self.preferences.write_text(json.dumps({"folder": self.folder and str(self.folder)}))
        return self.state()

    def save_profile(self, name, settings):
        self.profiles.save(name, Settings(**settings))
        return self.state()

    def delete_profile(self, name):
        self.profiles.delete(name)
        return self.state()

    def default_profile(self, name):
        self.profiles.set_default(name)
        return self.state()


POSTS = {"captions", "add", "remove", "run", "stop", "cancel", "reveal", "set_folder", "save_profile", "delete_profile",
         "default_profile"}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    app: App
    key: str

    def log_message(self, *_):
        pass

    def reply(self, body, kind="application/json", status=200, headers=()):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; img-src 'self' blob:; media-src blob:; frame-ancestors 'none'")
        for header in headers:
            self.send_header(*header)
        self.end_headers()
        self.wfile.write(body)

    def allowed(self) -> bool:
        """Only our own page, opened with the secret key, may talk to us."""
        here = f"127.0.0.1:{self.server.server_port}"
        if self.headers.get("Host") != here:
            return False
        if self.command == "POST" and self.headers.get("Origin") != f"http://{here}":
            return False
        cookies = (self.headers.get("Cookie") or "").split("; ")
        return any(secrets.compare_digest(c.encode(), f"{self.cookie}={self.key}".encode())
                   for c in cookies)

    @property
    def cookie(self):
        return f"touchme{self.server.server_port}"

    def answer(self, work):
        try:
            if not self.allowed():
                self.close_connection = True
                return self.reply({"error": "Open touch-me from Terminal by typing touchme."},
                                  status=403)
            work()
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except (Problem, ValueError, TypeError, KeyError) as problem:
            text = str(problem) if isinstance(problem, (Problem, ValueError)) else "Bad request."
            self.reply({"error": text}, status=400)
        except Exception as error:
            traceback.print_exc()
            self.reply({"error": f"Something went wrong: {error}"}, status=500)

    def do_GET(self):
        url = urlsplit(self.path)
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        here = f"127.0.0.1:{self.server.server_port}"
        if url.path == "/" and "key" in query and self.headers.get("Host") == here \
                and secrets.compare_digest(query["key"].encode(), self.key.encode()):
            # Swap the key in the address for a cookie, so it isn't left in the address bar.
            return self.reply(b"", "text/plain", 303, [("Location", "/"), (
                "Set-Cookie", f"{self.cookie}={self.key}; HttpOnly; SameSite=Strict; Path=/")])
        self.answer(lambda: self.get(url.path, query))

    def get(self, path, query):
        if path in FILES:
            name, kind = FILES[path]
            return self.reply((PAGE / name).read_bytes(), f"{kind}; charset=utf-8")
        if path == "/favicon.ico":
            return self.reply(b"", "image/x-icon")
        if path == "/api/state":
            return self.reply(self.app.state())
        if path == "/api/progress":
            return self.reply(self.app.progress())
        if path == "/api/play":
            return self.play(query)
        if path == "/api/strip":
            clip = self.app.clip(query["id"])
            data, thumbs = clip.strip()
            return self.reply(data, "image/jpeg",
                              headers=[("X-Thumbs", thumbs), ("X-Frames", len(clip.times))])
        if path == "/api/frame":
            clip = self.app.clip(query["id"])
            if "saved" in query:
                clip = self.app.saved(query["id"])
            number = self.app.number(clip, query["n"])
            return self.reply(self.app.preview.still(clip, number), "image/jpeg")
        self.reply({"error": "Not found"}, status=404)

    def play(self, query):
        clip = self.app.clip(query["id"])
        number = self.app.number(clip, query["n"])
        saved = self.app.saved(query["id"]) if "saved" in query else None
        process, codecs = self.app.player.stream(clip, number, saved)
        try:
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("X-Codecs", codecs)
            self.send_header("Transfer-Encoding", "chunked")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            while data := process.stdout.read1(1 << 18):
                self.wfile.write(b"%x\r\n%b\r\n" % (len(data), data))
            self.wfile.write(b"0\r\n\r\n")
        finally:  # also when the page stops listening
            process.kill()
            process.stdout.close()
            process.wait()

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > 100_000:
            self.close_connection = True
            return self.reply({"error": "Too large"}, status=413)
        body = self.rfile.read(length)
        self.answer(lambda: self.post(urlsplit(self.path).path, json.loads(body or b"{}")))

    def post(self, path, data):
        name = path.removeprefix("/api/")
        if name == "two_seconds":
            clip = self.app.clip(data["id"])
            try:
                file, first, frames, face = self.app.two_seconds(
                    clip, self.app.number(clip, data["n"]), Settings(**data["settings"]))
            except Stopped:
                return self.reply({"stopped": True})
            video = file.read_bytes()
            file.unlink()
            if not face:
                return self.reply({"face": False})
            return self.reply(video, "video/mp4", headers=[("X-First", first), ("X-Frames", frames)])
        if name == "preview":
            self.app.idle()
            clip = self.app.clip(data["id"])
            found = self.app.preview.retouched(clip, self.app.number(clip, data["n"]),
                                               Settings(**data["settings"]))
            if found is None:
                return self.reply({"face": False})
            box, picture = found
            return self.reply(picture, "image/jpeg", headers=[("X-Box", ",".join(map(str, box)))])
        if name == "sticker":
            image, place = self.app.sticker(data["id"], data["settings"], int(data["at"]),
                                            int(data.get("said", 0)), data.get("whole"))
            return self.reply(image, "image/png",
                              headers=[("X-Place", ",".join(f"{x:.6f}" for x in place))])
        if name in POSTS:
            return self.reply(getattr(self.app, name)(**data))
        self.reply({"error": "Not found"}, status=404)


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, address):
        """A browser dropping a connection is normal; other errors are answered in Handler."""


def start(app: App, port=PORT) -> tuple[Server, str]:
    """Returns the server and the address that opens the page."""
    handler = type("Handler", (Handler,), {"app": app, "key": secrets.token_urlsafe(24)})
    try:
        server = Server(("127.0.0.1", port), handler)
    except OSError:
        server = Server(("127.0.0.1", 0), handler)
    return server, f"http://127.0.0.1:{server.server_port}/?key={handler.key}"


def serve():
    app = App()
    server, address = start(app)
    print(f"touch-me is open in your browser.\n\nIf you don't see it, open this link:\n  {address}"
          "\n\nKeep this window open. Press Ctrl-C to quit.", flush=True)
    webbrowser.open(address)
    try:
        server.serve_forever()
    finally:
        app.close()
