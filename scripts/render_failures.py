#!/usr/bin/env python3
"""Draw each failing target on the real OSRS map, to triage whether the plugin or shortest-path is wrong.

  boxes   write build/boxes.tsv: a locator box and a close-up box around every failing target
  (./gradlew reachMask)                   -> build/masks.txt: walkable / reached tiles per box
  render  draw build/target-maps/<plugin>/<n>-<x>_<y>_<z>.png from results.tsv and masks.txt

Each image has a locator panel and a close-up. Tiles a player can reach from Lumbridge (walking and
every transport, requirements ignored, no sailing) are green, walkable tiles nothing reaches are
blue, and blocked tiles are untinted. T is the target, N the nearest reached tile on its plane, and
orange dots are transport ends. The basemap is CollisionLab's cache render (style and version in
the footer). Needs Pillow:
  nix shell --impure --expr 'with import <nixpkgs> {}; python3.withPackages (p: [p.pillow])' \\
      --command python3 -I scripts/render_failures.py render
"""

import argparse
import csv
import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
TILE_CACHE = ROOT / "work" / "tiles"
TILE_BASE = "https://tiles.collisionlab.world"
# The immutable tile version pinned by osrs-coord-preview/tiles.json; there is no "latest".
TILE_VERSION = "2746-07d92fc06f50"
TILE_STYLE = "standard"
OK_STATUSES = {"REACHED", "SNAPPED"}

LOCATOR = 80   # tiles across the locator panel
CLOSE = 28     # tiles across the close-up panel
LOCATOR_SCALE = 8
CLOSE_SCALE = 22


def failures(results, plugins):
    rows = []
    with open(results, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            if plugins and r["plugin"] not in plugins:
                continue
            if r["status"] in OK_STATUSES or r.get("covered"):
                continue
            rows.append(r)
    return rows


def box_id(r, kind):
    return f"{r['plugin']}|{r['x']}_{r['y']}_{r['z']}|{kind}"


def boxes_for(r):
    x, y, z = int(r["x"]), int(r["y"]), int(r["z"])
    out = []
    for kind, size in (("loc", LOCATOR), ("close", CLOSE)):
        x0, y0 = x - size // 2, y - size // 2
        out.append((box_id(r, kind), x0, y0, x0 + size, y0 + size, z))
    return out


def cmd_boxes(args):
    rows = failures(args.results, args.plugin)
    BUILD.mkdir(exist_ok=True)
    with open(BUILD / "boxes.tsv", "w", encoding="utf-8") as f:
        f.write("name\tx0\ty0\tx1\ty1\tz\n")
        seen = set()
        for r in rows:
            for b in boxes_for(r):
                if b[0] not in seen:
                    seen.add(b[0])
                    f.write("\t".join(map(str, b)) + "\n")
    print(f"{len(rows)} failures -> {BUILD / 'boxes.tsv'}")


def read_masks(path):
    """{box name: {"rows": [...north first], "transports": [((x,y,z)|None, (x,y,z)|None, type)]}}"""
    masks, current = {}, None
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.startswith("box\t"):
            name = line.split("\t")[1]
            current = masks[name] = {"rows": [], "transports": []}
        elif line.startswith("transport\t"):
            _, origin, dest, kind = line.split("\t")
            parse = (lambda s: None if s == "-" else tuple(int(v) for v in s.split()))
            current["transports"].append((parse(origin), parse(dest), kind))
        elif current is not None:
            current["rows"].append(line)
    return masks


class Tiles:
    """CollisionLab tiles: 256px per 64x64 map square at zoom 8, TMS rows from the south."""

    def __init__(self):
        from PIL import Image
        self.Image = Image
        self.dir = TILE_CACHE / TILE_STYLE / TILE_VERSION
        self.dir.mkdir(parents=True, exist_ok=True)
        manifest = self._get("manifest.json")
        self.manifest = json.loads(manifest)
        if self.manifest["layout"] != "explv-tms-v1" or self.manifest["nativeZoom"] != 8:
            raise SystemExit(f"unexpected tile layout: {self.manifest['layout']}")
        self.origin = self.manifest["origin"]
        self.index = json.loads(self._get("index.json"))
        self.missing = set()

    def _get(self, rel):
        path = self.dir / rel
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            url = f"{TILE_BASE}/{TILE_STYLE}/{TILE_VERSION}/{rel}"
            # curl, as the service has refused Python's client before.
            run = subprocess.run(["curl", "-sf", "-o", str(path), url])
            if run.returncode != 0:
                path.unlink(missing_ok=True)
                raise SystemExit(f"tile fetch failed ({run.returncode}): {url}")
        return path.read_bytes()

    def square(self, sx, sy, plane):
        rel = f"{'p%d/' % plane if plane else ''}8/{sx - self.origin[0]}/{sy - self.origin[1]}.png"
        expected = self.index.get(rel)
        if expected is None:
            self.missing.add((sx, sy, plane))
            return None  # not in the index: genuinely no map here, drawn black
        data = self._get(rel)
        if hashlib.sha256(data).hexdigest() != expected:
            (self.dir / rel).unlink()
            raise SystemExit(f"tile hash mismatch: {rel}")
        from io import BytesIO
        return self.Image.open(BytesIO(data)).convert("RGB")

    def area(self, x0, y0, x1, y1, plane):
        """The half-open world box at 4px per tile, north up."""
        img = self.Image.new("RGB", ((x1 - x0) * 4, (y1 - y0) * 4), (0, 0, 0))
        for sx in range(x0 // 64, (x1 - 1) // 64 + 1):
            for sy in range(y0 // 64, (y1 - 1) // 64 + 1):
                tile = self.square(sx, sy, plane)
                if tile is not None:
                    img.paste(tile, ((sx * 64 - x0) * 4, (y1 - (sy + 1) * 64) * 4))
        return img


def font(size):
    from PIL import ImageFont
    found = subprocess.run(["fc-match", "-f", "%{file}", "DejaVuSans"], capture_output=True, text=True).stdout
    try:
        return ImageFont.truetype(found or "DejaVuSans.ttf", size)
    except OSError:
        return ImageFont.load_default()


def nearest_reached(mask, box, target):
    x0, y0, x1, y1 = box
    best = None
    for row_i, row in enumerate(mask["rows"]):
        y = y1 - 1 - row_i
        for col, c in enumerate(row):
            if c == "R":
                d = max(abs(x0 + col - target[0]), abs(y - target[1]))
                if best is None or d < best[0]:
                    best = (d, (x0 + col, y))
    return best


def panel(tiles, mask, box, z, scale, target, near, grid, title):
    from PIL import ImageDraw
    x0, y0, x1, y1 = box
    base = tiles.area(x0, y0, x1, y1, z).resize(((x1 - x0) * scale, (y1 - y0) * scale), tiles.Image.Resampling.NEAREST)
    overlay = tiles.Image.new("RGBA", base.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)

    def rect(x, y):
        left, upper = (x - x0) * scale, (y1 - y - 1) * scale
        return [left, upper, left + scale - 1, upper + scale - 1]

    for row_i, row in enumerate(mask["rows"]):
        y = y1 - 1 - row_i
        for col, c in enumerate(row):
            if c == "R":
                d.rectangle(rect(x0 + col, y), fill=(40, 200, 60, 70))
            elif c == ".":
                d.rectangle(rect(x0 + col, y), fill=(40, 110, 255, 95))
    if grid:
        for i in range(x1 - x0 + 1):
            d.line([(i * scale, 0), (i * scale, base.size[1])], fill=(0, 0, 0, 40))
        for i in range(y1 - y0 + 1):
            d.line([(0, i * scale), (base.size[0], i * scale)], fill=(0, 0, 0, 40))
    dot = max(2, scale // 4)
    for origin, dest, _ in mask["transports"]:
        for end in (origin, dest):
            if end and end[2] == z and x0 <= end[0] < x1 and y0 <= end[1] < y1:
                cx, cy = (end[0] - x0) * scale + scale / 2, (y1 - end[1] - 1) * scale + scale / 2
                d.ellipse([cx - dot, cy - dot, cx + dot, cy + dot], fill=(255, 150, 0, 230), outline=(0, 0, 0, 255))
    img = tiles.Image.alpha_composite(base.convert("RGBA"), overlay)
    d = ImageDraw.Draw(img)
    f = font(max(12, scale - 4) if scale > 10 else 14)
    if near and near[0] > 0:
        r = rect(*near[1])
        d.rectangle(r, outline=(0, 120, 0), width=3)
        d.text((r[2] + 3, r[1] - 2), "N", fill=(0, 90, 0), font=f, stroke_width=2, stroke_fill="white")
    r = rect(target[0], target[1])
    if scale >= 10:
        d.rectangle(r, outline=(230, 0, 0), width=3)
        d.text((r[2] + 3, r[1] - 2), "T", fill=(200, 0, 0), font=f, stroke_width=2, stroke_fill="white")
    else:
        cx, cy = (r[0] + r[2]) / 2, (r[1] + r[3]) / 2
        d.ellipse([cx - 14, cy - 14, cx + 14, cy + 14], outline=(230, 0, 0), width=3)
        # The close-up's extent on the locator.
        half = CLOSE // 2
        cl = rect(target[0] - half, target[1] + CLOSE - half - 1)
        d.rectangle([cl[0], cl[1], cl[0] + CLOSE * scale, cl[1] + CLOSE * scale], outline=(255, 255, 255), width=2)
    d.text((6, 4), title, fill="white", font=font(15), stroke_width=2, stroke_fill="black")
    return img


GATE_TEXT = {
    "NO_WALKABLE_TILE": "no walkable tile on or beside T",
    "NO_TRANSPORT_IN": "no transport in the plugin's data reaches T's area, even ignoring requirements",
    "REACHED_BY_FLOOD": "the account's own transports reach T's area; the router still fails",
    "GATED_UNKNOWN": "reachable ignoring requirements, but no single gate found",
}


def read_gates(path):
    """{(x, y, z): one line describing why}, from Gates' output (build/gates.tsv), if present."""
    out = {}
    if not path.exists():
        return out
    with open(path, newline="", encoding="utf-8") as f:
        for g in csv.DictReader(f, delimiter="\t"):
            key = (g["x"], g["y"], g["z"])
            if g["verdict"] == "GATED":
                text = f"gate the account fails: {g['info'] or g['type']} ({g['origin']} -> {g['destination']})"
                if key in out and text in out[key] or key in out and out[key].count("gate") >= 2:
                    continue
                out[key] = f"{out[key]}; {text}" if key in out else text
            else:
                out[key] = GATE_TEXT.get(g["verdict"], g["verdict"])
    return out


def cmd_render(args):
    from PIL import ImageDraw
    rows = failures(args.results, args.plugin)
    masks = read_masks(args.masks)
    gates = read_gates(Path(args.gates))
    tiles = Tiles()
    out_dir = BUILD / "target-maps"
    index = []
    for n, r in enumerate(rows, 1):
        x, y, z = int(r["x"]), int(r["y"]), int(r["z"])
        loc_box, close_box = boxes_for(r)
        if loc_box[0] not in masks:
            print(f"no mask for {loc_box[0]}; rerun boxes + reachMask", file=sys.stderr)
            continue
        close_mask = masks[close_box[0]]
        near = nearest_reached(masks[loc_box[0]], loc_box[1:5], (x, y))
        near_close = near if near and close_box[1] <= near[1][0] < close_box[3] and close_box[2] <= near[1][1] < close_box[4] else None
        left = panel(tiles, masks[loc_box[0]], loc_box[1:5], z, LOCATOR_SCALE, (x, y), None, False,
                     f"Locator, plane {z} ({LOCATOR}x{LOCATOR} tiles)")
        right = panel(tiles, close_mask, close_box[1:5], z, CLOSE_SCALE, (x, y), near_close, True,
                      f"Close-up, plane {z} ({CLOSE}x{CLOSE} tiles)")
        verdict = gates.get((r["x"], r["y"], r["z"]), "")
        header, footer = 100 if verdict else 74, 64
        sheet = tiles.Image.new("RGB", (left.width + right.width + 12, max(left.height, right.height) + header + footer),
                                (24, 24, 28))
        sheet.paste(left, (0, header))
        sheet.paste(right, (left.width + 12, header))
        d = ImageDraw.Draw(sheet)
        where = f"{r['file']}:{r['line']}" if r["line"] not in ("", "0") else r["file"]
        near_text = (f"nearest reached tile N: {near[1][0]} {near[1][1]} {z}, {near[0]} tiles away" if near
                     else f"no reached tile within {LOCATOR // 2} tiles on plane {z}")
        d.text((10, 8), f"{r['plugin']}  ·  {r['context'] or '(no label)'}  ·  T = {x} {y} {z}  ·  {r['status']}",
               fill="white", font=font(20))
        d.text((10, 40), f"{where}  ·  {near_text}", fill=(200, 200, 200), font=font(15))
        if verdict:
            d.text((10, 66), verdict, fill=(255, 210, 120), font=font(15))
        legend = ("green: reachable from Lumbridge (walking + transports, requirements ignored, no sailing)   "
                  "blue: walkable, never reached   untinted: blocked   orange: transport end")
        d.text((10, sheet.height - footer + 10), legend, fill=(220, 220, 220), font=font(14))
        d.text((10, sheet.height - footer + 34),
               f"basemap: CollisionLab {TILE_STYLE} {TILE_VERSION}; black = no map imagery", fill=(160, 160, 160),
               font=font(13))
        path = out_dir / r["plugin"] / f"{n:02d}-{x}_{y}_{z}.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        sheet.save(path)
        index.append({**r, "image": str(path), "near": "" if not near else f"{near[1][0]} {near[1][1]} {z}",
                      "near_distance": "" if not near else near[0]})
    with open(out_dir / "index.tsv", "w", newline="", encoding="utf-8") as f:
        fields = ["plugin", "x", "y", "z", "status", "context", "file", "line", "near", "near_distance", "image"]
        w = csv.DictWriter(f, fields, delimiter="\t", lineterminator="\n", extrasaction="ignore")
        w.writeheader()
        w.writerows(index)
    print(f"{len(index)} images in {out_dir}")
    if tiles.missing:
        print(f"{len(tiles.missing)} map squares have no imagery (drawn black)")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    for name, func in (("boxes", cmd_boxes), ("render", cmd_render)):
        s = sub.add_parser(name)
        s.add_argument("plugin", nargs="*", help="only these plugins (default: all failing)")
        s.add_argument("--results", default=str(ROOT / "results.tsv"))
        if name == "render":
            s.add_argument("--masks", default=str(BUILD / "masks.txt"))
            s.add_argument("--gates", default=str(BUILD / "gates.tsv"))
        s.set_defaults(func=func)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
