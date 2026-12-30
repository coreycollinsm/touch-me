"""Repair the iPhone spatial audio track after FFmpeg copies it.

FFmpeg keeps the audio but drops the decoder header ("dapa"), which leaves the track
unplayable, and the sample groups that say where the sound starts, which makes it play
about 43 ms early. This copies both over from the original.
"""

import struct
from pathlib import Path

_PATH = [b"moov", b"trak", b"mdia", b"minf", b"stbl", b"stsd"]


def _boxes(data, start, end):
    while start + 8 <= end:
        size, kind = struct.unpack(">I4s", data[start:start + 8])
        if size < 8 or start + size > end:
            return
        yield kind, start, size
        start += size


def _moov(path):
    """(offset, bytes, is_last) of the index at the top level of the file."""
    total = path.stat().st_size
    with path.open("rb") as file:
        at = 0
        while at + 8 <= total:
            file.seek(at)
            size, kind = struct.unpack(">I4s", file.read(8))
            if size == 1:
                size = struct.unpack(">Q", file.read(8))[0]
            elif size == 0:
                size = total - at
            if kind == b"moov":
                file.seek(at)
                return at, file.read(size), at + size == total
            if size < 8:
                break
            at += size
    raise ValueError(f"No index found in {path}")


def _find(data, start, end, path, parents=()):
    """Every spatial audio description, with the boxes that contain it."""
    for kind, at, size in _boxes(data, start, end):
        if path and kind == path[0]:
            inner = at + (16 if kind == b"stsd" else 8)
            yield from _find(data, inner, at + size, path[1:], (*parents, at))
        elif not path and kind == b"apac":
            yield at, size, parents


def _groups(data, table):
    size = struct.unpack(">I", data[table:table + 4])[0]
    return [(at, n) for kind, at, n in _boxes(data, table + 8, table + size)
            if kind in (b"sgpd", b"sbgp")]


def _resize(data, parents, change):
    for parent in parents:
        old = struct.unpack(">I", data[parent:parent + 4])[0]
        data[parent:parent + 4] = struct.pack(">I", old + change)


def repair(original: Path, output: Path) -> bool:
    """Returns False if there is a spatial track that could not be repaired."""
    _, source, _ = _moov(original)
    offset, moov, last = _moov(output)
    good = list(_find(source, 0, len(source), _PATH))
    found = list(_find(moov, 0, len(moov), _PATH))
    if not found:
        return True
    if not last or len(good) != len(found) or not all(b"dapa" in source[a:a + n] for a, n, _ in good):
        return False
    moov = bytearray(moov)
    # Last track first, and back to front within a track, so earlier positions stay valid.
    for (at, size, parents), (from_at, from_size, from_parents) in reversed(list(zip(found, good))):
        table = parents[4]  # moov, trak, mdia, minf, stbl, stsd
        for group, n in reversed(_groups(moov, table)):
            if group < at:
                return False
            del moov[group:group + n]
            _resize(moov, parents[:5], -n)
        groups = b"".join(source[g:g + n] for g, n in _groups(source, from_parents[4]))
        end = table + struct.unpack(">I", moov[table:table + 4])[0]
        moov[end:end] = groups
        _resize(moov, parents[:5], len(groups))
        moov[at:at + size] = source[from_at:from_at + from_size]
        _resize(moov, parents, from_size - size)
    # The index is the last thing in the file, so growing it moves nothing else.
    with output.open("r+b") as file:
        file.seek(offset)
        file.write(moov)
    return True
