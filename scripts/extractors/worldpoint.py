"""WorldPoint literals in Java and Kotlin source: `new WorldPoint(3222, 3218, 0)` and `WorldPoint(…)`.

Points passed to an area call (`new Zone(a, b)`, `new WorldArea(…)`) are corners, not places a
plugin routes to, so they are skipped. The calls skipped are `skip_calls` in the plugin's config,
default DEFAULT_SKIP_CALLS. Everything else is kept, so this still over-collects: narrow a plugin
with `exclude` globs, or give it its own extractor.
"""

import os
import re
from pathlib import Path

from extractors import Target

LITERAL = re.compile(r"\bWorldPoint\s*\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)")
CALL_NAME = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)\s*(?:<[^()]*>)?\s*$")
SKIP_DIRS = {".git", "build", ".gradle", "test"}
DEFAULT_SKIP_CALLS = ["Zone", "PolyZone", "WorldArea", "Area", "fromCorners"]
# How far back to look for the enclosing call; arguments rarely span more.
LOOKBACK = 2000


def enclosing_call(text, start):
    """The name of the innermost call whose argument list contains text[start], or ""."""
    depth = 0
    i = start - 1
    stop = max(0, start - LOOKBACK)
    while i >= stop:
        c = text[i]
        if c == ")":
            depth += 1
        elif c == "(":
            if depth == 0:
                m = CALL_NAME.search(text, max(0, i - 200), i)
                return m.group(1) if m else ""
            depth -= 1
        elif c in ";{}" and depth == 0:
            return ""
        i -= 1
    return ""


def extract(repo, config):
    repo = Path(repo)
    skip = set(config.get("skip_calls", DEFAULT_SKIP_CALLS))
    for dirpath, dirnames, filenames in os.walk(repo):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in filenames:
            if not name.endswith((".java", ".kt")):
                continue
            path = Path(dirpath) / name
            text = path.read_text(encoding="utf-8", errors="replace")
            rel = path.relative_to(repo).as_posix()
            for m in LITERAL.finditer(text):
                # The literal is "WorldPoint(" possibly after "new "; look before it.
                context = enclosing_call(text, m.start())
                if context in skip:
                    continue
                line = text.count("\n", 0, m.start()) + 1
                yield Target(int(m.group(1)), int(m.group(2)), int(m.group(3)), rel, line, context)
