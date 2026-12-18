"""The shortest-path target of each `new SlayerTask(...)` in a slayer plugin's task registry.

Several slayer plugins share one SlayerTask model (turael-skipping, configurable-slayer-task-overlay):
the constructor takes a name, optionally a list of NPC ids, a list of world map locations, NPC
locations, and optionally information text and an explicit shortest-path point. The point sent is
the explicit one when given, else the last world map location. Configured per plugin:

    [slayer_task]
    files = ["src/main/java/**/SlayerTaskRegistry.java"]

Locations may be WorldPoint literals or variables assigned one (`WorldPoint x = new WorldPoint(…)`,
or a `getOrDefault(…, new WorldPoint(…))` whose default is used).
"""

import re
from pathlib import Path

from extractors import Target

LITERAL = re.compile(r"^new\s+WorldPoint\s*\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)$")
# `x = new WorldPoint(…)`, or `x = saved.getOrDefault("key", new WorldPoint(…))`: a player's saved
# location with the plugin's default, which is what we check.
VARIABLE = re.compile(r"\b(\w+)\s*=\s*(?:[\w.]+\.getOrDefault\s*\([^,()]+,\s*)?"
                      r"new\s+WorldPoint\s*\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)")
LIST_CALL = re.compile(r"^(?:List\.of|Arrays\.asList|Collections\.singletonList|ImmutableList\.of)\s*\((.*)\)$", re.S)
STRING = re.compile(r'^"((?:[^"\\]|\\.)*)"$')


def extract(repo, config):
    repo = Path(repo)
    spec = config.get("slayer_task")
    if not spec:
        raise ValueError("slayer_task extractor needs a [slayer_task] table with files")
    files = sorted({p for glob in spec["files"] for p in repo.glob(glob) if p.is_file()})
    if not files:
        raise ValueError(f"slayer_task files match nothing: {spec['files']}")
    for path in files:
        text = path.read_text(encoding="utf-8", errors="replace")
        rel = path.relative_to(repo).as_posix()
        variables = {m.group(1): tuple(int(m.group(i)) for i in (2, 3, 4)) for m in VARIABLE.finditer(text)}
        for m in re.finditer(r"\bnew\s+SlayerTask\s*\(", text):
            args = split_args(text, m.end() - 1)
            if not args:
                continue
            point = target(args, variables)
            if point is None:
                continue
            name = STRING.match(args[0].strip())
            line = text.count("\n", 0, m.start()) + 1
            yield Target(*point, rel, line, name.group(1) if name else "")


def target(args, variables):
    """The point a task sends: an explicit last argument, else the last entry of the first location list."""
    def point(expr):
        expr = " ".join(expr.split())
        lit = LITERAL.match(expr)
        if lit:
            return tuple(int(g) for g in lit.groups())
        return variables.get(expr)

    if len(args) >= 4 and point(args[-1]) is not None:
        return point(args[-1])
    for arg in args[1:]:
        call = LIST_CALL.match(" ".join(arg.split()))
        if not call:
            continue
        items = [point(item) for item in split_top_level(call.group(1))]
        located = [p for p in items if p is not None]
        if located:
            return located[-1]
    return None


def split_args(text, open_paren):
    """The top-level arguments of the call whose '(' is at open_paren."""
    depth = 0
    i = open_paren
    in_string = False
    while i < len(text):
        c = text[i]
        if in_string:
            if c == "\\":
                i += 1
            elif c == '"':
                in_string = False
        elif c == '"':
            in_string = True
        elif c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
            if depth == 0:
                return split_top_level(text[open_paren + 1:i])
        i += 1
    return None


def split_top_level(body):
    parts, depth, start, in_string, i = [], 0, 0, False, 0
    while i < len(body):
        c = body[i]
        if in_string:
            if c == "\\":
                i += 1
            elif c == '"':
                in_string = False
        elif c == '"':
            in_string = True
        elif c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
        elif c == "," and depth == 0:
            parts.append(body[start:i])
            start = i + 1
        i += 1
    if body[start:].strip():
        parts.append(body[start:])
    return [p.strip() for p in parts]
