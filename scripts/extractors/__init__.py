"""Location extractors. Each takes (repo_dir, plugin_config) and yields Target rows.

The default, `worldpoint`, finds WorldPoint literals in source. A plugin that keeps its locations
in data files or builds them at runtime gets its own extractor, named in config/<plugin>.toml:

    extractors = ["worldpoint", "my_plugin"]

and written as extractors/my_plugin.py with an `extract(repo, config)` function.
"""

import importlib
from dataclasses import dataclass


@dataclass(frozen=True)
class Target:
    x: int
    y: int
    z: int
    file: str  # path relative to the plugin repository
    line: int
    context: str = ""  # the call the point is passed to, e.g. NpcStep, when the extractor knows it


def get(name):
    return importlib.import_module(f"extractors.{name}").extract
