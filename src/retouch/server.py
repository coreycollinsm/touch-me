"""The local page behind `touchme`. Only this Mac can reach it."""

import json
import secrets
import subprocess
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import count
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .preview import Clip, Previewer
from .problem import Problem
from .settings import NATURAL, PROFILES, Profiles, Settings

PAGE = Path(__file__).with_name("ui")
FILES = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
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
                "default": self.profiles.default,
                "profiles": [{"name": n, "builtin": n == NATURAL, "v": vars(self.profiles.get(n))}
                             for n in self.profiles.names()]}

    @staticmethod
    def describe(clip):
        info = clip.info
        return {"id": clip.key, "name": clip.path.name, "w": info.width, "h": info.height,
                "fps": float(info.fps), "dur": info.duration}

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


POSTS = {"add", "remove", "set_folder", "save_profile", "delete_profile", "default_profile"}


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
                         "default-src 'self'; img-src 'self' blob:; frame-ancestors 'none'")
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
        if path == "/api/strip":
            clip = self.app.clip(query["id"])
            data, thumbs = clip.strip()
            return self.reply(data, "image/jpeg",
                              headers=[("X-Thumbs", thumbs), ("X-Frames", len(clip.times))])
        if path == "/api/frame":
            clip = self.app.clip(query["id"])
            number = self.app.number(clip, query["n"])
            return self.reply(self.app.preview.still(clip, number), "image/jpeg")
        self.reply({"error": "Not found"}, status=404)

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > 100_000:
            self.close_connection = True
            return self.reply({"error": "Too large"}, status=413)
        body = self.rfile.read(length)
        self.answer(lambda: self.post(urlsplit(self.path).path, json.loads(body or b"{}")))

    def post(self, path, data):
        name = path.removeprefix("/api/")
        if name == "preview":
            clip = self.app.clip(data["id"])
            found = self.app.preview.retouched(clip, self.app.number(clip, data["n"]),
                                               Settings(**data["settings"]))
            if found is None:
                return self.reply({"face": False})
            box, picture = found
            return self.reply(picture, "image/jpeg", headers=[("X-Box", ",".join(map(str, box)))])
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
    server, address = start(App())
    print(f"touch-me is open in your browser.\n\nIf you don't see it, open this link:\n  {address}"
          "\n\nKeep this window open. Press Ctrl-C to quit.", flush=True)
    webbrowser.open(address)
    server.serve_forever()
