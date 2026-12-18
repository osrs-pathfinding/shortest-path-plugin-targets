#!/usr/bin/env python3
"""The ways into a target's walking area, from a shortest-path checkout's own data.

For each target x,y,z: flood-fill the walkable tiles connected to it (cardinal moves, collision map
from the checkout), then list every transport TSV row whose destination lands in that area (ways in),
and, with --exits, whose origin is in it (ways out). A blocked target starts from its walkable
neighbours. Requirements are printed as the row has them, so a gate the maxed account fails shows.

  python3 -I scripts/entrances.py --checkout ../worktrees/plugin-targets-tooling/shortest-path \\
      --tooling ../worktrees/plugin-targets-tooling "1349 9574 0" "2150 5096 0"
"""

import argparse
import csv
import sys
from pathlib import Path

MAX_TILES = 400_000


def load_collision(tooling):
    sys.path.insert(0, str(Path(tooling) / "scripts"))
    import collision_zip  # noqa: E402  (shortest-path-tooling's reader for collision-map.zip)
    return collision_zip


def area(cmap, x, y, z):
    starts = [(x, y)] if not cmap.is_blocked(x, y, z) else [
        (x + dx, y + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1) if not cmap.is_blocked(x + dx, y + dy, z)]
    seen = set(starts)
    stack = list(starts)
    while stack and len(seen) < MAX_TILES:
        cx, cy = stack.pop()
        for ok, nx, ny in ((cmap.n(cx, cy, z), cx, cy + 1), (cmap.s(cx, cy, z), cx, cy - 1),
                           (cmap.e(cx, cy, z), cx + 1, cy), (cmap.w(cx, cy, z), cx - 1, cy)):
            if ok and (nx, ny) not in seen:
                seen.add((nx, ny))
                stack.append((nx, ny))
    return seen


def transports(checkout):
    root = Path(checkout) / "src" / "main" / "resources" / "transports"
    for path in sorted(root.rglob("*.tsv")):
        lines = path.read_text(encoding="utf-8").splitlines()
        header = None
        for number, line in enumerate(lines, 1):
            if line.startswith("# Origin") or line.startswith("# Destination") or (header is None and line.startswith("#")):
                if "Origin" in line or "Destination" in line:
                    header = line.lstrip("# ").split("\t")
                continue
            if not line.strip() or line.startswith("#") or header is None:
                continue
            row = dict(zip(header, line.split("\t")))
            yield path.relative_to(root).as_posix(), number, row


def point(cell):
    parts = (cell or "").split()
    return tuple(int(p) for p in parts) if len(parts) == 3 and all(p.lstrip("-").isdigit() for p in parts) else None


def describe(row):
    keep = ["menuOption", "menuTarget", "objectID", "Skills", "Items", "Quests", "Varbits", "VarPlayers", "Duration",
            "Display info", "Wilderness level"]
    return "  ".join(f"{k}={row[k]}" for k in keep if row.get(k, "").strip())


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("targets", nargs="+", help='"x y z"')
    parser.add_argument("--checkout", required=True, help="shortest-path checkout whose data to read")
    parser.add_argument("--tooling", required=True, help="shortest-path-tooling checkout (for collision_zip.py)")
    parser.add_argument("--exits", action="store_true", help="also list transports leaving the area")
    args = parser.parse_args()

    collision_zip = load_collision(args.tooling)
    cmap = collision_zip.CollisionMap(Path(args.checkout) / "src" / "main" / "resources" / "collision-map.zip")
    rows = list(transports(args.checkout))
    for target in args.targets:
        x, y, z = (int(v) for v in target.split())
        tiles = area(cmap, x, y, z)
        print(f"=== {x} {y} {z}: walking area of {len(tiles)} tiles"
              + (" (capped)" if len(tiles) >= MAX_TILES else ""))
        found = 0
        for file, number, row in rows:
            dest, origin = point(row.get("Destination")), point(row.get("Origin"))
            if dest and dest[2] == z and (dest[0], dest[1]) in tiles:
                print(f"  in   {file}:{number}  {row.get('Origin', '') or '(teleport)'} -> {row['Destination']}  {describe(row)}")
                found += 1
            elif args.exits and origin and origin[2] == z and (origin[0], origin[1]) in tiles:
                print(f"  out  {file}:{number}  {row['Origin']} -> {row.get('Destination', '')}  {describe(row)}")
        if not found:
            print("  no transport lands in this area")


if __name__ == "__main__":
    main()
