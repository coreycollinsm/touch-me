import json
import subprocess
import threading
from http.client import HTTPConnection
from urllib.parse import urlsplit

import pytest

from retouch import server


@pytest.fixture
def page(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "Previewer", lambda: None)  # no models needed here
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
    values = dict(redness=80, blemishes=50, evening=50, whitening=0, stains=0)
    state = json.loads(page("/api/save_profile", {"name": "Bold", "settings": values})[1])
    assert state["profiles"][1] == {"name": "Bold", "builtin": False, "v": values}
    assert page("/api/save_profile", {"name": "Natural", "settings": values})[0] == 400
    assert page("/api/save_profile", {"name": "X", "settings": {"redness": 500}})[0] == 400
    page.app.chosen = [str(tmp_path)]
    page("/api/set_folder", {})
    assert server.App(tmp_path / "s" / "profiles.json").folder == tmp_path  # remembered
    assert json.loads(page("/api/set_folder", {"clear": True})[1])["folder"] is None
