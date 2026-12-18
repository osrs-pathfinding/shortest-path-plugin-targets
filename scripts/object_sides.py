#!/usr/bin/env python3
"""The walkable tiles touching an object's footprint, grouped by walking area, to choose transport
origins and landings. Cardinal neighbours of the footprint only (diagonal corners can't be used to
interact). Each area is named by its south-west-most tile and size.

  python3 -I scripts/object_sides.py --checkout <shortest-path> --tooling <shortest-path-tooling> "x y z sizeX sizeY" ...
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import entrances  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("objects", nargs="+", help='"x y z sizeX sizeY"')
    parser.add_argument("--checkout", required=True)
    parser.add_argument("--tooling", required=True)
    args = parser.parse_args()
    collision_zip = entrances.load_collision(args.tooling)
    cmap = collision_zip.CollisionMap(Path(args.checkout) / "src" / "main" / "resources" / "collision-map.zip")
    known = {}
    for spec in args.objects:
        x, y, z, sx, sy = (int(v) for v in spec.split())
        footprint = {(x + i, y + j) for i in range(sx) for j in range(sy)}
        sides = []
        for fx, fy in sorted(footprint):
            for dx, dy, side in ((0, 1, "N"), (0, -1, "S"), (1, 0, "E"), (-1, 0, "W")):
                t = (fx + dx, fy + dy)
                if t not in footprint and not cmap.is_blocked(t[0], t[1], z) and (t, side) not in sides:
                    sides.append((t, side))
        print(f"=== object {x} {y} {z} size {sx}x{sy}")
        groups = {}
        for t, side in sides:
            if t not in known:
                tiles = entrances.area(cmap, t[0], t[1], z)
                name = f"area {min(tiles)[0]} {min(tiles)[1]} ({len(tiles)} tiles)" if tiles else "no area"
                for a in tiles:
                    known[a] = name
                known[t] = name
            groups.setdefault(known[t], []).append(f"{t[0]} {t[1]} {z} ({side})")
        for name, tiles in groups.items():
            print(f"  {name}: {', '.join(tiles)}")


if __name__ == "__main__":
    main()
