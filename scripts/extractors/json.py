"""Points in JSON data files, configured per plugin:

    [[json]]
    files = ["src/main/resources/**/*.json"]   # globs relative to the repo (".downloads/…" for fetched data)
    within = ["destination", "target"]         # optional: only points under one of these keys
    skip_if = ["ambiguous"]                    # optional: skip an object (and what it holds) when a key is true
    skip_if_has = ["route"]                    # optional: skip an object (and what it holds) that has a key at all
    point_lists = ["points"]                   # optional: keys holding lists of [x, y, plane]
    max_points = 1                             # optional: ignore point lists longer than this
    packed = false                             # optional: ints are packed points (x | y << 15 | plane << 30)
    default_plane = 0                          # plane when an object has none (nor its parent)
    labels = ["name", "id"]                    # keys used to describe a point in the report
    grouped = false                            # points with the same label are sent together

Without `packed`, a point is any object with integer `x` and `y`; its plane is the object's
`plane`, `z` or `level`, else its parent's, else `default_plane`. With `packed`, every integer in
any list is a point (the shortest-path packing, which some plugins share).
"""

import json as jsonlib  # the stdlib module: this file is extractors.json, not a top-level json
import re
from pathlib import Path

from extractors import Target

PLANE_KEYS = ("plane", "z", "level")


def extract(repo, config):
    repo = Path(repo)
    for spec in config.get("json", []):
        for path in sorted(_files(repo, spec["files"])):
            text = path.read_text(encoding="utf-8", errors="replace")
            try:
                data = jsonlib.loads(text)
            except ValueError as error:
                raise ValueError(f"{path}: not JSON: {error}")
            rel = path.relative_to(repo).as_posix()
            finder = _LineFinder(text)
            grouped = spec.get("grouped", False)
            for x, y, z, label in _points(data, spec):
                yield Target(x, y, z, rel, finder.line(x, y), label, label if grouped else "")


def _files(repo, globs):
    seen = set()
    for pattern in globs:
        for path in repo.glob(pattern):
            if path.is_file() and path not in seen:
                seen.add(path)
                yield path


def _points(data, spec):
    within = set(spec.get("within", []))
    skip_if = spec.get("skip_if", [])
    skip_if_has = spec.get("skip_if_has", [])
    point_lists = set(spec.get("point_lists", []))
    packed = spec.get("packed", False)
    max_points = spec.get("max_points")
    default_plane = spec.get("default_plane", 0)
    labels = spec.get("labels", ["name", "id"])

    def is_int(v):
        return isinstance(v, int) and not isinstance(v, bool)

    def label_of(obj, inherited):
        for key in labels:
            if isinstance(obj, dict) and isinstance(obj.get(key), (str, int)):
                return str(obj[key])
        return inherited

    def walk(node, keys, parent, label):
        inside = not within or any(k in within for k in keys)
        if isinstance(node, dict):
            if any(node.get(k) is True for k in skip_if) or any(k in node for k in skip_if_has):
                return
            label = label_of(node, label)
            if not packed and is_int(node.get("x")) and is_int(node.get("y")) and inside:
                plane = next((node[k] for k in PLANE_KEYS if is_int(node.get(k))), None)
                if plane is None and isinstance(parent, dict):
                    plane = next((parent[k] for k in PLANE_KEYS if is_int(parent.get(k))), None)
                yield node["x"], node["y"], default_plane if plane is None else plane, label
            for key, value in node.items():
                if key in point_lists and isinstance(value, list):
                    if inside and (max_points is None or len(value) <= max_points):
                        for item in value:
                            if isinstance(item, list) and len(item) in (2, 3) and all(is_int(v) for v in item):
                                yield item[0], item[1], item[2] if len(item) == 3 else default_plane, label
                    continue
                # A map keyed by name (e.g. mob -> points) labels its values by the key.
                yield from walk(value, keys + [key], node, label or key)
        elif isinstance(node, list):
            for item in node:
                if packed and is_int(item) and inside:
                    yield item & 0x7FFF, (item >> 15) & 0x7FFF, (item >> 30) & 0x3, label
                else:
                    yield from walk(item, keys, parent, label)

    yield from walk(data, [], None, "")


class _LineFinder:
    """Best-effort line of a point in the file: the first x followed closely by y."""

    def __init__(self, text):
        self.text = text

    def line(self, x, y):
        m = re.search(rf"(?<!\d){x}(?!\d)[^\d]{{1,40}}(?<!\d){y}(?!\d)", self.text)
        return self.text.count("\n", 0, m.start()) + 1 if m else 0
