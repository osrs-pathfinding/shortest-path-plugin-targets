#!/usr/bin/env python3
"""Group failing points by the walking area they are in, so one missing transport shows up once.

Reads points (x y z per line, or a TSV with x y z columns) and prints one line per area: its size,
a representative tile, how many points fall in it, and the points. A blocked point joins the area of
a walkable neighbour; a point with none is listed on its own.

  python3 -I scripts/areas.py --checkout <shortest-path> --tooling <shortest-path-tooling> build/no-way-in.tsv
"""

import argparse
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import entrances  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("points", help="TSV with x, y, z and optional label columns")
    parser.add_argument("--checkout", required=True)
    parser.add_argument("--tooling", required=True)
    parser.add_argument("--out", help="also write x y z area_size area_x area_y per point to this TSV")
    args = parser.parse_args()
    collision_zip = entrances.load_collision(args.tooling)
    cmap = collision_zip.CollisionMap(Path(args.checkout) / "src" / "main" / "resources" / "collision-map.zip")

    tile_area = {}
    areas = []
    with open(args.points, newline="", encoding="utf-8") as f:
        points = list(csv.DictReader(f, delimiter="\t"))
    for p in points:
        x, y, z = int(p["x"]), int(p["y"]), int(p["z"])
        key = (x, y, z)
        if key in tile_area:
            areas[tile_area[key]]["points"].append(p)
            continue
        tiles = entrances.area(cmap, x, y, z)
        index = len(areas)
        areas.append({"size": len(tiles), "rep": min(tiles) if tiles else (x, y), "z": z, "points": [p]})
        for tx, ty in tiles:
            tile_area[(tx, ty, z)] = index
        if not tiles:
            tile_area[key] = index
    if args.out:
        with open(args.out, "w", newline="", encoding="utf-8") as f:
            f.write("x\ty\tz\tarea_size\tarea_x\tarea_y\n")
            for a in areas:
                for p in a["points"]:
                    f.write(f"{p['x']}\t{p['y']}\t{p['z']}\t{a['size']}\t{a['rep'][0]}\t{a['rep'][1]}\n")
    areas.sort(key=lambda a: -len(a["points"]))
    for a in areas:
        labels = sorted({f"{p.get('plugin', '')}:{p.get('context', '')}".strip(":") for p in a["points"]})
        print(f"{len(a['points']):3} pts  area {a['size']:>6} tiles near {a['rep'][0]} {a['rep'][1]} {a['z']}  "
              + "; ".join(labels)[:300])


if __name__ == "__main__":
    main()
