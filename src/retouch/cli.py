"""The touchme command."""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import replace
from pathlib import Path

from .captions import STYLES
from .problem import Problem
from .settings import Profiles


def clock(seconds: float) -> str:
    minutes, seconds = divmod(int(seconds + 0.5), 60)
    return f"{minutes}:{seconds:02d}"


class Progress:
    def __init__(self, total: int):
        self.total, self.start, self.last = total, time.monotonic(), 0.0
        self.settled = self.start, 0
        self.live = sys.stdout.isatty()

    def __call__(self, done: float, touched: int):
        now = time.monotonic()
        if done <= 15:
            self.settled = now, done
        if not self.live or (now - self.last < 0.2 and done < self.total):
            return
        self.last = now
        share = done / max(self.total, 1)
        bar = ("#" * int(share * 30)).ljust(30, "-")
        # The first frames wait for the models to load, so time from after those.
        if done <= 15:
            left = "estimating time"
        else:
            since, before = self.settled
            left = clock((now - since) / (done - before) * (self.total - done)) + " left"
        print(f"\r  [{bar}] {share:4.0%}  {left}".ljust(70), end="", flush=True)

    def finish(self):
        if self.live:
            print("\r" + " " * 72 + "\r", end="", flush=True)


def leave(code: int):
    """Exit without the chatter some libraries print while closing."""
    sys.stdout.flush()
    sys.stderr.flush()
    os.dup2(os.open(os.devnull, os.O_WRONLY), 2)
    sys.exit(code)


class quiet:
    """Send library chatter to a log file, to be shown only if something breaks."""

    def __enter__(self):
        sys.stderr.flush()
        self.log = tempfile.TemporaryFile(mode="w+")
        self.saved = os.dup(2)
        os.dup2(self.log.fileno(), 2)
        return self

    def __exit__(self, *_):
        sys.stderr.flush()
        os.dup2(self.saved, 2)
        os.close(self.saved)

    def tail(self) -> str:
        self.log.seek(0)
        return "".join(self.log.readlines()[-15:])


def retouch_one(source: Path, folder: Path | None, settings):
    from .process import retouch_file
    from .video import open_video

    progress = Progress(open_video(source).frames)
    try:
        output = retouch_file(source, folder, settings, progress)
    finally:
        progress.finish()
    print(f"  Saved {output}  ({clock(time.monotonic() - progress.start)})")


def main():
    parser = argparse.ArgumentParser(
        prog="touchme",
        description="Natural-looking color correction and face retouching for video. Your original is never changed.")
    parser.add_argument("--version", action="version", version="touchme 0.4.0")
    parser.add_argument("videos", nargs="*", type=Path, metavar="VIDEO",
                        help="leave this out to open the interface in your browser")
    parser.add_argument("-o", "--output", type=Path, metavar="FOLDER",
                        help="save somewhere other than next to the original")
    parser.add_argument("--no-teeth", action="store_true", help="leave teeth as they are")
    parser.add_argument("--no-color", action="store_true",
                        help="leave light and color as they are, and only retouch faces")
    parser.add_argument("--captions", choices=STYLES, metavar="STYLE",
                        help=f"add captions: {', '.join(STYLES)}")
    parser.add_argument("--no-captions", action="store_true", help="leave captions out")
    parser.add_argument("--srt", action="store_true", help="also save the captions as a separate file")
    parser.add_argument("--profile", metavar="NAME",
                        help="use saved settings (without this, your default profile)")
    args = parser.parse_args()

    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            sys.exit("FFmpeg is missing. Run: brew install ffmpeg")
    if not args.videos:
        if args.output or args.no_teeth or args.no_color or args.profile \
                or args.captions or args.no_captions or args.srt:
            parser.error("these options need a video")
        from .server import serve
        log = quiet()
        try:
            with log:
                serve()
        except KeyboardInterrupt:
            print("\nClosed.")
            leave(0)
        except Exception as error:
            sys.exit(f"Something went wrong: {error}\n{log.tail()}")
    if args.output and not args.output.is_dir():
        sys.exit(f"There is no folder at {args.output}")
    try:
        profiles = Profiles()
        settings = profiles.get(args.profile)
    except ValueError as error:
        sys.exit(str(error))
    except KeyError:
        sys.exit(f"There is no profile called {args.profile}. "
                 f"You have: {', '.join(profiles.names())}")
    if args.no_teeth:
        settings = settings.without_teeth()
    if args.no_color:
        settings = settings.without_color()
    captions = settings.captions
    if args.captions:
        captions = replace(captions, on=True, style=args.captions)
    if args.srt:
        if not captions.on:
            parser.error("--srt needs captions. Add --captions clean, for example.")
        captions = replace(captions, file=True)
    if args.no_captions:
        captions = replace(captions, on=False)
    settings = replace(settings, captions=captions)
    if shutil.which("caffeinate"):  # keep the Mac awake until we finish
        subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())])

    failed = 0
    for source in args.videos:
        print(source.name)
        log = quiet()
        try:
            with log:
                retouch_one(source, args.output, settings)
        except KeyboardInterrupt:
            print("  Stopped. Nothing was saved for this video.")
            leave(130)
        except Problem as problem:
            failed += 1
            print(f"  {problem}")
        except Exception as error:
            failed += 1
            print(f"  Something went wrong: {error}\n{log.tail()}", file=sys.stderr)
    leave(1 if failed else 0)
