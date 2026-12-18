#!/usr/bin/env python3
"""Every uncovered connector and world map link in a box, from shortest-path-tooling's cache snapshot.

  python3 -I scripts/connectors_box.py --tooling <shortest-path-tooling> x0 x1 y0 y1
"""

import argparse
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tooling", required=True)
    parser.add_argument("box", nargs=4, type=int, metavar=("X0", "X1", "Y0", "Y1"))
    args = parser.parse_args()
    x0, x1, y0, y1 = args.box
    data = json.loads((Path(args.tooling) / "routing/src/main/resources/candidates/connectors.json").read_text())
    inside = lambda p: x0 <= p["x"] <= x1 and y0 <= p["y"] <= y1  # noqa: E731
    print(f"snapshot: {data.get('cache')}")
    for c in sorted(data.get("connectors", []), key=lambda c: (c["plane"], c["x"], c["y"])):
        if inside(c):
            print(f"  {c['x']} {c['y']} {c['plane']}  {c['name']} {c['objectId']}  {'/'.join(c.get('options', []))}"
                  f"  size {c.get('sizeX', 1)}x{c.get('sizeY', 1)}  ids {c.get('ids')}")
    for values in data.values():
        if not isinstance(values, list):
            continue
        for o in values:
            if isinstance(o, dict) and "from" in o and "to" in o and (inside(o["from"]) or inside(o["to"])):
                a, b = o["from"], o["to"]
                print(f"  LINK {a['x']} {a['y']} {a['plane']} <-> {b['x']} {b['y']} {b['plane']}")


if __name__ == "__main__":
    main()
