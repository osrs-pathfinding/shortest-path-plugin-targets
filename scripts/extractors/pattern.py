"""Points matched by a regular expression, line by line, in any text file. Configured per plugin:

    [[pattern]]
    files = ["src/main/resources/com/example/places.tsv"]   # globs relative to the repo
    regex = '^(?P<label>[^#\\t]+)\\t(?P<x>\\d+)\\t(?P<y>\\d+)\\t(?P<z>\\d+)'
    default_plane = 0                                       # when the regex has no z group

Named groups: `x` and `y` (required), `z` and `label` (optional). Every match on a line is a point.
Use it for TSVs, plugin-specific text formats, or Java enums that pass bare ints.
"""

import re
from pathlib import Path

from extractors import Target


def extract(repo, config):
    repo = Path(repo)
    for spec in config.get("pattern", []):
        regex = re.compile(spec["regex"])
        if "x" not in regex.groupindex or "y" not in regex.groupindex:
            raise ValueError(f"pattern needs named groups x and y: {spec['regex']}")
        default_plane = spec.get("default_plane", 0)
        files = set()
        for glob in spec["files"]:
            files.update(p for p in repo.glob(glob) if p.is_file())
        if not files:
            raise ValueError(f"pattern files match nothing: {spec['files']}")
        for path in sorted(files):
            rel = path.relative_to(repo).as_posix()
            lines = path.read_text(encoding="utf-8", errors="replace").split("\n")
            for number, line in enumerate(lines, 1):
                for m in regex.finditer(line):
                    groups = m.groupdict()
                    z = int(groups["z"]) if groups.get("z") is not None else default_plane
                    label = (groups.get("label") or "").strip()
                    yield Target(int(groups["x"]), int(groups["y"]), z, rel, number, label)
