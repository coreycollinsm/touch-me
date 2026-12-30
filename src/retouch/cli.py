import sys

from .video import probe


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit("Usage: retouch VIDEO")
    print(probe(sys.argv[1]))
