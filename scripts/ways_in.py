#!/usr/bin/env python3
"""Candidate ways into an unreached walking area, from shortest-path-tooling's cache snapshot.

For each target x,y,z: flood its walking area (as entrances.py does), then list
  - world map links with an end in or beside the area, and where the other end is;
  - connectors (ladders, stairs, cave entrances, ...) that no transport row covers, on or beside the area.
The snapshot is `routing/src/main/resources/candidates/connectors.json` in the tooling checkout.

  python3 -I scripts/ways_in.py --checkout <shortest-path> --tooling <shortest-path-tooling> "x y z" ...
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import entrances  # noqa: E402

NEAR = 3  # how far outside the area's tiles a connector or link end may sit


def load_snapshot(tooling):
    data = json.loads((Path(tooling) / "routing/src/main/resources/candidates/connectors.json").read_text())
    return data.get("cache", "?"), data.get("connectors", []), data.get("mapLinks", data.get("links", []))


def near(tiles, x, y, size_x=1, size_y=1):
    for tx in range(x - NEAR, x + size_x + NEAR):
        for ty in range(y - NEAR, y + size_y + NEAR):
            if (tx, ty) in tiles:
                return True
    return False


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("targets", nargs="+", help='"x y z"')
    parser.add_argument("--checkout", required=True)
    parser.add_argument("--tooling", required=True)
    args = parser.parse_args()
    collision_zip = entrances.load_collision(args.tooling)
    cmap = collision_zip.CollisionMap(Path(args.checkout) / "src" / "main" / "resources" / "collision-map.zip")
    cache, connectors, links = load_snapshot(args.tooling)
    if not links:
        # Older snapshots keep the links as top-level {from, to} objects inside another list.
        raw = json.loads((Path(args.tooling) / "routing/src/main/resources/candidates/connectors.json").read_text())
        links = [v for vals in raw.values() if isinstance(vals, list) for v in vals
                 if isinstance(v, dict) and "from" in v and "to" in v]
    print(f"snapshot: {cache}")
    for target in args.targets:
        x, y, z = (int(v) for v in target.split())
        tiles = entrances.area(cmap, x, y, z)
        print(f"=== {x} {y} {z}: walking area of {len(tiles)} tiles")
        for link in links:
            for a, b in ((link["from"], link["to"]), (link["to"], link["from"])):
                if a["plane"] == z and near(tiles, a["x"], a["y"]):
                    print(f"  map link   {a['x']} {a['y']} {a['plane']}  <->  {b['x']} {b['y']} {b['plane']}")
        for c in connectors:
            if c["plane"] == z and near(tiles, c["x"], c["y"], c.get("sizeX", 1), c.get("sizeY", 1)):
                print(f"  connector  {c['x']} {c['y']} {c['plane']}  {c['name']} {c['objectId']} "
                      f"{'/'.join(c.get('options', []))}  size {c.get('sizeX', 1)}x{c.get('sizeY', 1)}")


if __name__ == "__main__":
    main()
