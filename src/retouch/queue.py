"""Retouching several videos, one after another, in the background."""

import subprocess
import threading
import time
import traceback
from dataclasses import asdict, dataclass
from pathlib import Path

from .problem import Problem, Stopped
from .process import NoFace, retouch_file
from .settings import Settings


@dataclass
class Item:
    id: str
    path: Path
    frames: int
    settings: Settings
    words: str = ""  # which wording and position was saved
    status: str = "waiting"  # then running, and one of: done, noface, failed, stopped
    done: int = 0
    message: str = ""
    output: Path | None = None

    def describe(self):
        return {"id": self.id, "status": self.status, "p": min(1, self.done / max(self.frames, 1)),
                "message": self.message, "output": self.output and self.output.name,
                "v": asdict(self.settings), "words": self.words}


class Queue:
    def __init__(self, retouch=retouch_file):
        self._retouch = retouch
        self._stop = threading.Event()
        self._thread = None
        self._current, self._pace = None, None
        self.items: list[Item] = []

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self, items: list[Item], folder: Path | None):
        if self.running:
            raise Problem("The queue is already running.")
        self._stop.clear()
        self.items, self._pace = items, None
        self._thread = threading.Thread(target=self._work, args=(folder,))
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join()

    def seconds_left(self) -> float | None:
        """From the pace so far. Time per frame barely depends on the video's size."""
        if self._pace is None:
            return None
        return self._pace * sum(max(0, i.frames - i.done) for i in self.items
                                if i.status in ("waiting", "running"))

    def _work(self, folder):
        awake = subprocess.Popen(["caffeinate", "-i"])  # don't let the Mac fall asleep
        try:
            for item in self.items:
                if self._stop.is_set():
                    item.status = "stopped"
                else:
                    self._one(item, folder)
        finally:
            awake.terminate()
            awake.wait()

    def _one(self, item, folder):
        item.status, since, first = "running", None, 0

        def progress(done, _):
            nonlocal since, first
            if self._stop.is_set():
                raise Stopped
            item.done = done
            if since is None and done >= 15:  # the first frames wait for the models to load
                since, first = time.monotonic(), done
            elif since and done > first + 15:
                self._pace = (time.monotonic() - since) / (done - first)

        try:
            item.output = self._retouch(item.path, folder, item.settings, progress)
            item.status = "done"
        except Stopped:
            item.status = "stopped"
        except NoFace:
            item.status = "noface"
        except Problem as problem:
            item.status, item.message = "failed", str(problem)
        except Exception as error:
            traceback.print_exc()
            item.status, item.message = "failed", f"Something went wrong: {error}"
