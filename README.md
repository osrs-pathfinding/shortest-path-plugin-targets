# shortest-path plugin targets

Checks that the locations other RuneLite plugins send to
[shortest-path](https://github.com/Skretzo/shortest-path) are places it can route to.
Failures point at a bug in the other plugin (a wrong coordinate) or in shortest-path
(missing transport, wrong collision). Internal testing only: we keep lists, nothing is reported upstream.

## How it works

1. **Discover.** Plugins on the RuneLite Plugin Hub that mention the `"shortestpath"` message
   namespace, pinned at the commit the Hub ships → `plugins.tsv`.
2. **Fetch.** Shallow-fetch each at that commit into `work/repos/` (gitignored). Plugin code is
   only read as text, never built or run.
3. **Extract.** Pull coordinates out of the source → `targets/<plugin>.tsv`, with file, line and
   the call each point is passed to (e.g. `NpcStep`).
4. **Check.** A headless shortest-path (via shortest-path-tooling's routing library, `maxed`
   account, from Lumbridge) routes to every unique point → `build/results.tsv`.
5. **Report.** Join the results back to plugins → `results.tsv`, compare with `known.tsv`, and
   exit 1 if there are new failures.

| Status | Meaning |
|---|---|
| `REACHED` | A route ends on the point. |
| `SNAPPED` | The tile can't be stood on; the route ends beside it, as the plugin does for objects and NPCs. OK. |
| `BLOCKED_TILE` | The tile can't be stood on and nothing reachable is close enough to snap to. |
| `UNREACHABLE` | Walkable tile, but no route gets there: usually a missing transport. |
| `NO_MAP_DATA` | Nothing in the collision map there: instance coordinates, wrong plane, or a typo. |
| `INVALID_COORDINATE` | Can't exist in the game (e.g. plane 12). Not sent to the checker. |

## Running it

Routing is heavy, so run the check on cedric. It needs a shortest-path-tooling checkout
(default `../shortest-path-tooling`, or `TOOLING_DIR`); the shortest-path version tested is
whatever that checkout's submodule has checked out.

```sh
python3 -I scripts/plugin_targets.py discover          # code search; add --full to scan every Hub plugin
python3 -I scripts/plugin_targets.py fetch
TOOLING_DIR=../worktrees/plugin-targets-tooling ./check.sh   # extract + points + check + report
```

`check.sh <plugin>…` limits extraction to those plugins. `report --accept` adds every new failure to
`known.tsv`; fill in its `blame` (`plugin`, `shortest-path`, `unclear`) and `note` columns.

Rerun after a shortest-path change to see which known failures are fixed (the report lists them),
or after `discover` picks up new Hub commits to catch new plugin mistakes.

## Adding or tuning a plugin

The default extractor, `worldpoint`, finds `WorldPoint(x, y, z)` literals and skips area corners
(`Zone`, `WorldArea`, `fromCorners`, …). Per-plugin tuning lives in `config/<plugin>.toml`:

```toml
skip = "reason"                # leave the plugin out entirely
exclude = ["src/main/java/…/*"] # files whose points are never sent
skip_calls = ["Zone", "MyArea"] # replace the list of area calls whose points are ignored
extractors = ["worldpoint", "my_plugin"]
```

A plugin that keeps locations in data files or builds them at runtime needs its own extractor:
`scripts/extractors/<name>.py` with `extract(repo, config)` yielding `Target`s. Test with
`pytest tests`.

Quest Helper is skipped: it has a specialist extractor in the tooling `quest-itinerary` branch
(see `quest-helper-audit/HANDOFF.md` on cedric).
