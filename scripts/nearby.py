#!/usr/bin/env python3
"""For targets with no walkable tile on or beside them: is the same x,y walkable on another plane,
and how far is the nearest walkable tile on their own plane? A plugin using the wrong plane, or
pointing into a wall, shows up here.

  python3 -I scripts/nearby.py --checkout <shortest-path> --tooling <shortest-path-tooling> "x y z" ...
"""

import argparse
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("targets", nargs="+", help='"x y z"')
    parser.add_argument("--checkout", required=True)
    parser.add_argument("--tooling", required=True)
    parser.add_argument("--radius", type=int, default=8)
    args = parser.parse_args()
    sys.path.insert(0, str(Path(args.tooling) / "scripts"))
    import collision_zip  # noqa: E402
    cm = collision_zip.CollisionMap(Path(args.checkout) / "src" / "main" / "resources" / "collision-map.zip")
    for target in args.targets:
        x, y, z = (int(v) for v in target.split())
        planes = [p for p in range(4) if p != z and not cm.is_blocked(x, y, p)]
        near = None
        for r in range(1, args.radius + 1):
            ring = [(x + dx, y + dy) for dx in range(-r, r + 1) for dy in range(-r, r + 1)
                    if max(abs(dx), abs(dy)) == r and not cm.is_blocked(x + dx, y + dy, z)]
            if ring:
                near = f"{r} tiles, e.g. {ring[0][0]} {ring[0][1]} {z}"
                break
        print(f"{x} {y} {z}\twalkable on planes: {planes or '-'}\tnearest walkable on plane {z}: "
              f"{near or f'none within {args.radius}'}")


if __name__ == "__main__":
    main()
