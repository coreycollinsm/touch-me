"""Give an encoded video exact frame times: python -m retouch.retime IN OUT < times.json"""

import json
import sys
from fractions import Fraction

import av


def main():
    wanted = json.load(sys.stdin)
    times, unit = wanted["times"], Fraction(1, wanted["unit"])
    count = 0
    with av.open(sys.argv[1]) as source, av.open(
            sys.argv[2], "w", options={"video_track_timescale": str(unit.denominator)}) as target:
        stream = source.streams.video[0]
        copy = target.add_stream_from_template(stream)
        for packet in source.demux(stream):
            if packet.dts is None:
                continue
            if count >= len(times):
                sys.exit("More frames saved than the original has")
            packet.time_base = unit
            packet.pts = packet.dts = times[count]
            if count + 1 < len(times):
                packet.duration = times[count + 1] - times[count]
            elif count:
                packet.duration = times[count] - times[count - 1]
            packet.stream = copy
            target.mux(packet)
            count += 1
    if count != len(times):
        sys.exit(f"Saved {count} frames but the original has {len(times)}")


if __name__ == "__main__":
    main()
