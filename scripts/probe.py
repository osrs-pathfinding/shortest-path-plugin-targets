#!/usr/bin/env python3
"""Interactive cache objects in one or more boxes, via shortest-path-tooling's TileObjectProbeTest.

Run on cedric, in the tooling checkout's parent: needs the tooling's cache/ and keys.json
(`maintenance.py cache`). Prints only objects with menu options, one per line.

  python3 -I scripts/probe.py --tooling <shortest-path-tooling> "x0 x1 y0 y1 plane" ...
"""

import argparse
import re
import subprocess
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tooling", required=True)
    parser.add_argument("--all", action="store_true", help="also print objects without menu options")
    parser.add_argument("boxes", nargs="+", help='"x0 x1 y0 y1 plane"')
    args = parser.parse_args()
    tooling = Path(args.tooling).resolve()
    result = tooling / "build/test-results/test/TEST-shortestpath.dump.TileObjectProbeTest.xml"
    for box in args.boxes:
        x0, x1, y0, y1, plane = box.split()
        result.unlink(missing_ok=True)
        subprocess.run(["nix", "shell", "nixpkgs#jdk11", "--command", "./gradlew", ":test", "-q",
                        "--tests", "shortestpath.dump.TileObjectProbeTest", "-Dtile.probe=true",
                        f"-Dtile.probe.boxes={x0} {x1} {y0} {y1}", f"-Dtile.probe.plane={plane}"],
                       cwd=tooling, capture_output=True, text=True)
        if not result.exists():
            raise SystemExit(f"probe produced no result for {box}")
        print(f"=== box {box}")
        for line in result.read_text(errors="replace").splitlines():
            m = re.match(r"^(\d+ \d+ \d+)\tid=(\d+)\t.*name=([^\t]*)\t.*size=(\S+)\s+ops=(.*)$", line)
            if not m:
                continue
            ops = m.group(5).strip()
            if ops or args.all:
                print(f"  {m.group(1)}  {m.group(3)} {m.group(2)}  size {m.group(4)}  ops {ops}")


if __name__ == "__main__":
    main()
