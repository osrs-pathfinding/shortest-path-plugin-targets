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
python3 -I scripts/plugin_targets.py discover   # code search; add --full to scan every Hub plugin
python3 -I scripts/plugin_targets.py fetch      # plugin source at its Hub commit, plus runtime downloads
python3 -I scripts/plugin_targets.py check --tooling-dir ../worktrees/plugin-targets-tooling
```

`check` runs `extract`, `points`, `route` and `report`; each also runs on its own. `check <plugin>…`
limits extraction to those plugins. The report prints one line per plugin; `--list` prints every new
failure, and `results.tsv` has them all with file and line. `report --accept` adds every new failure
to `known.tsv`; fill in its `blame` (`plugin`, `shortest-path`, `unclear`) and `note` columns.

Some plugins send several points in one message (every spawn of a mob) and shortest-path walks to
the nearest. Those points share a group: a failing point whose group has another point that routes
is counted as `covered`, not as a failure.

Rerun after a shortest-path change to see which known failures are fixed (the report lists them),
or after `discover` picks up new Hub commits to catch new plugin mistakes.

## Adding or tuning a plugin

Each plugin can have a `config/<plugin>.toml` (the existing ones are worked examples). First find
what the plugin really sends: follow its `"shortestpath"` message back to where the point comes from.

| Extractor | For | Config |
|---|---|---|
| `worldpoint` (default) | `WorldPoint(x, y, z)` literals in source; skips area corners (`Zone`, `WorldArea`, `fromCorners`, …) | `skip_calls` |
| `json` | x/y/plane objects, `[x, y, z]` lists or packed ints in JSON files | `[[json]]` tables |
| `pattern` | a regex over lines of any text file: TSVs, custom formats, enums of bare ints | `[[pattern]]` tables |

The docstrings at the top of `scripts/extractors/*.py` list every option. Other keys:

```toml
skip = "reason"                    # leave the plugin out (it only routes to runtime places)
exclude = ["src/main/java/…/*"]    # files whose points are never sent
extractors = ["json", "pattern"]   # which extractors run (default: worldpoint)

[downloads]                         # data the plugin downloads at runtime; fetch saves it to .downloads/
"tasks.json" = "https://…"
```

A plugin no general extractor fits gets its own: `scripts/extractors/<name>.py` with
`extract(repo, config)` yielding `Target`s. Test with `pytest tests`.

Skipped for now: plugins that only route to places decided at runtime (see their configs), and
`not-enough-runes`, whose shop and spawn locations are in a downloaded H2 database.

Quest Helper is skipped: it has a specialist extractor in the tooling `quest-itinerary` branch
(see `quest-helper-audit/HANDOFF.md` on cedric).

## Triaging failures

1. `./gradlew gates -Pin=<points.tsv>` (cedric) says why each point fails: no walkable tile, no
   transport into its area at all (missing data), or the transports the account can't use on the
   way in (a requirement gate, with the row's origin and destination).
2. `scripts/areas.py` groups points by the walking area they're in (one missing transport usually
   explains a whole group); `scripts/entrances.py` lists the transport rows into (and with `--exits`, out of) a point's
   walking area; `scripts/nearby.py` checks other planes and the nearest walkable tile.
3. `scripts/render_failures.py boxes`, `./gradlew reachMask` (cedric), then `render_failures.py render`
   draw every failure on CollisionLab's map: locator plus close-up, reached ground green, walkable but
   never reached blue, the gate verdict in the header. Images land in `build/target-maps/<plugin>/`.
4. Record the verdict in `known.tsv`: `blame` is `plugin`, `shortest-path`, `test-account` (the
   maxed account lacks a quest variable or item a real player would have) or `unclear`.
