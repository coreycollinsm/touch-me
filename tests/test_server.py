import json
import subprocess
import threading
import time
from http.client import HTTPConnection
from unittest.mock import Mock
from urllib.parse import urlsplit

import pytest

from retouch import server
from retouch.problem import Problem
from retouch.process import NoFace
from retouch.queue import Queue


@pytest.fixture
def page(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "Previewer", Mock)  # no models needed here
    app = server.App(tmp_path / "s" / "profiles.json", ask=lambda script: app.chosen)
    app.chosen = []
    running, address = server.start(app, 0)
    threading.Thread(target=running.serve_forever, daemon=True).start()
    url = urlsplit(address)
    cookie = f"touchme{url.port}={url.query.removeprefix('key=')}"

    def ask(path, data=None, **headers):
        sent = {"Cookie": cookie, "Origin": f"http://127.0.0.1:{url.port}", **headers}
        link = HTTPConnection("127.0.0.1", url.port)
        link.request("GET" if data is None else "POST", path,
                     None if data is None else json.dumps(data), sent)
        reply = link.getresponse()
        return reply.status, reply.read()

    ask.app, ask.address, ask.port = app, url, url.port
    yield ask
    running.shutdown()
    running.server_close()
    app.close()


def test_only_our_page_gets_in(page):
    assert page("/api/state")[0] == 200
    assert page("/api/state", Cookie="")[0] == 403
    assert page("/api/state", Cookie=f"touchme{page.port}=wrong")[0] == 403
    assert page("/api/state", Host="evil.example")[0] == 403
    assert page("/api/remove", {"id": "v1"}, Origin="http://localhost:3000")[0] == 403
    assert page("/", Cookie="")[0] == 403
    assert page("/?key=wrong", Cookie="")[0] == 403
    assert page(f"/?{page.address.query}", Cookie="")[0] == 303
    assert page("/../server.py")[0] == 404


def test_adding_videos(page, tmp_path):
    video, text = tmp_path / "a clip.mp4", tmp_path / "notes.mov"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=320x240:r=10:d=1",
                    str(video)], check=True)
    text.write_text("hello")
    page.app.chosen = [str(video), str(text)]
    added = json.loads(page("/api/add", {})[1])
    assert [v["name"] for v in added["added"]] == ["a clip.mp4"] and len(added["problems"]) == 1
    key = added["added"][0]["id"]
    assert len(page.app.clips[key].times) == 10
    assert page(f"/api/strip?id={key}")[1][:2] == b"\xff\xd8"
    assert "already" in json.loads(page("/api/add", {})[1])["problems"][0]
    for bad in ("/api/frame?id=v99&n=0", f"/api/frame?id={key}&n=10", f"/api/frame?id={key}"):
        assert page(bad)[0] == 400
    page("/api/remove", {"id": key})
    assert json.loads(page("/api/state")[1])["videos"] == []


def test_profiles_and_folder(page, tmp_path):
    values = dict(light=50, color=0, pop=20, redness=80, blemishes=50, evening=50, whitening=0, stains=0)
    state = json.loads(page("/api/save_profile", {"name": "Bold", "settings": values})[1])
    saved = state["profiles"][1]
    assert saved["name"] == "Bold" and not saved["builtin"] and values.items() <= saved["v"].items()
    assert saved["v"]["captions"]["on"] is False
    assert page("/api/save_profile", {"name": "Natural", "settings": values})[0] == 400
    assert page("/api/save_profile", {"name": "X", "settings": {"redness": 500}})[0] == 400
    assert page("/api/save_profile", {"name": "X", "settings": {"captions": {"style": "?"}}})[0] == 400
    page.app.chosen = [str(tmp_path)]
    page("/api/set_folder", {})
    assert server.App(tmp_path / "s" / "profiles.json").folder == tmp_path  # remembered
    assert json.loads(page("/api/set_folder", {"clear": True})[1])["folder"] is None


def make_video(path, frames=10):
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    f"testsrc=s=320x240:r=10:d={frames / 10}", str(path)], check=True)
    return str(path)


def test_queue_keeps_going_after_trouble(page, tmp_path):
    names = ["good", "empty", "broken", "crash"]
    page.app.chosen = [make_video(tmp_path / f"{n}.mov") for n in names]
    ids = [v["id"] for v in json.loads(page("/api/add", {})[1])["added"]]

    def retouch(source, folder, settings, progress):
        progress(5, 5)
        if source.stem == "empty":
            raise NoFace("none")
        if source.stem == "broken":
            raise Problem("Not enough disk space.")
        if source.stem == "crash":
            raise OSError("oops")
        return source

    page.app.queue = Queue(retouch)
    settings = dict(redness=10)
    page("/api/run", {"videos": [{"id": i, "settings": settings} for i in ids]})
    while page.app.queue.running:
        time.sleep(0.01)
    now = json.loads(page("/api/progress")[1])
    assert [i["status"] for i in now["queue"]] == ["done", "noface", "failed", "failed"]
    assert now["queue"][2]["message"] == "Not enough disk space."
    assert list(now["saved"]) == ids[:1] and now["saved"][ids[0]]["v"]["redness"] == 10


def test_stopping_the_queue(page, tmp_path):
    page.app.chosen = [make_video(tmp_path / f"{n}.mov") for n in "ab"]
    ids = [v["id"] for v in json.loads(page("/api/add", {})[1])["added"]]

    def retouch(source, folder, settings, progress):
        while True:
            progress(1, 1)
            time.sleep(0.01)

    page.app.queue = Queue(retouch)
    videos = [{"id": i, "settings": {}} for i in ids]
    page("/api/run", {"videos": videos})
    assert page("/api/run", {"videos": videos})[0] == 400  # already running
    assert page("/api/remove", {"id": ids[0]})[0] == 400
    assert page("/api/preview", {"id": ids[0], "n": 0, "settings": {}})[0] == 400
    now = json.loads(page("/api/stop", {})[1])
    assert [i["status"] for i in now["queue"]] == ["stopped", "stopped"] and not now["running"]


def test_playing(page, tmp_path):
    page.app.chosen = [make_video(tmp_path / "a.mov", 30)]
    key = json.loads(page("/api/add", {})[1])["added"][0]["id"]
    status, video = page(f"/api/play?id={key}&n=10")
    assert status == 200 and video[4:8] == b"ftyp"
    assert page(f"/api/play?id={key}&n=10&saved=1")[0] == 400  # nothing saved yet


def test_editing_captions(page, tmp_path, monkeypatch):
    from retouch import speech, transcript
    from retouch.captions import Word
    monkeypatch.setattr(transcript, "FOLDER", tmp_path / "captions")
    words = "Hello there my friend. How are you today?".split()
    monkeypatch.setattr(speech, "transcribe", lambda info, progress: [
        Word(w, i * 0.1, i * 0.1 + 0.08) for i, w in enumerate(words)])
    page.app.chosen = [make_video(tmp_path / "a.mov")]
    key = json.loads(page("/api/add", {})[1])["added"][0]["id"]
    ask = {"id": key, "settings": {"captions": {"on": True}}}
    now = json.loads(page("/api/captions", ask)[1])
    assert [c["text"] for c in now["list"]] == ["Hello there my friend.", "How are you today?"]
    change = {"kind": "retype", "at": 1, "text": "How are <b>you</b>?", "version": now["version"]}
    after = json.loads(page("/api/captions", {**ask, "change": change})[1])
    assert after["list"][1]["text"] == "How are <b>you</b>?" and after["edited"]
    assert page("/api/captions", {**ask, "change": change})[0] == 400  # that version is gone
    assert page("/api/captions", {**ask, "change": {"kind": "move", "to": [2, 0]}})[0] == 400
    assert page("/api/captions", {**ask, "change": {"kind": "explode"}})[0] == 400
    status, image = page("/api/sticker", {**ask, "at": 1})
    assert status == 200 and image[1:4] == b"PNG"
    assert page("/api/sticker", {**ask, "at": 9})[0] == 400
