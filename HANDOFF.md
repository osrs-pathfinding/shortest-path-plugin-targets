# Plugin targets review: handoff (2026-12-19)

This repo checks that the places other plugins send to shortest-path can be routed to. This handoff covers what the
review found, the two shortest-path branches it produced, and what is left. The README explains how the tool works and
how to rerun it.

## Branches to review

Neither branch is pushed. Both are cut from upstream master `3db1ae8c` (1.23.3).

### `transports/plugin-target-gaps`: missing transports (`~/shortest-path-transport-gaps`)

One commit per area, reviewed as a batch. Across all 20,731 plugin targets this routes **167 more, breaks none,
and adds no slowdown** (slow points re-timed one at a time match master).

Evidence is the game cache (openrs2 2807, probed on cedric) and raw wiki text. The cache doesn't say where an
interaction lands you, so some landing tiles are inferred: the walkable tile beside the matching object, or nearest
the world map link's end. **Those are the things to check in game:**

| Commit | Area | Check in game |
|---|---|---|
| `d992cb18` | Karuulm Slayer Dungeon: elevator, cave exit, rocks out of the chamber, steps between levels. Leaving the chamber needs boots of stone/brimstone/granite or the elite Kourend & Kebos diary (two rows per way out) | Cave exit lands at 1311 3806 (south of the elevator)? |
| `acd060d1` | Charred Dungeon: first climb down with a rope (varbit 19537 = 0, carrying rope 954) | — |
| `78d5b9d8` | Kraken Cove entrance and exit (boss crevice left out: task-only) | Leaving lands at 2278 3610 (south of the entrance)? |
| `f7d31b9c` | Ynysdail Cavern entrance and exit (aquanites) | — |
| `aae43d88` | Grimstone Dungeon ledges to the frost dragons: large ledges (none), uneven ledges (83 Agility) | — |
| `4160ff7f` | Sourhog Cave: strange hole (varbit 10582 PORCINE > 10), rope up, blockage | Hole lands at 3158 9713, rope up at 3150 3346? |
| `0808a5ee` | Digsite quest winches: 10 Agility and The Dig Site finished; the Level 2 digs winch also needs a rope | Ropes up land south of each winch (3352 3416, 3370 3427)? |
| `985d6aff` | Evil Chicken's Lair: raw chicken on the Chicken Shrine (2453 4477, a tile off the wiki pin), portal back. Needs RFD Sir Amik Varze finished | Lands at 2461 4356; portal back to 2453 4476? |
| `3b71cc45` | Fossil Island tar swamp: decaying trunk (no requirement). Doesn't help yet: the swamp is entered by cutting sulliusceps, not modelled | — |
| `c5725847` | Fishing Guild minnow platform row boat: 82 Fishing, Fishing Contest, all four angler (or spirit angler) pieces carried | Lands at 2614 3440 / back at 2600 3425? Is "shown to Kylie" a lasting unlock (then carrying the outfit is stricter than needed)? |

Sourhog Cave, the Evil Chicken's Lair and the minnow platform don't route for the tooling's `maxed` account (no
PORCINE varbit, no raw chicken, no angler outfit); each was checked to route with that one requirement removed.

### `fix/sea-snap-blocked-targets`: sailing to blocked targets offshore (`~/shortest-path-sea-snap`)

Commit `453a5301`. A blocked target that no walk can end beside (a sea-charting rock or wreck) is now sailed to, so
the boat stops alongside. 83 targets fixed, none broken, all 88 A* tests pass, new test
`aBlockedTargetInTheSeaIsSailedAlongside`.

**Known issue, not fixed:** the Crystal Dinghy (2210 3445, sea chart task 185) now takes ~24 s to report no route
(13 ms on master). Only a sloop can get alongside it, and the sea estimate (`SeaSearch.leastTicks`) says Port Sarim
and The Pandemonium can reach it when `SeaSearch.sail` can't, so the search goes exhaustive. That is an existing
estimate bug this fix exposes. A task card for it was proposed in the review session.

## Findings that are not shortest-path bugs

All verdicts are in `known.tsv` (`blame`: plugin, shortest-path, test-account, expected, runelite, shortest-clue,
unclear). Highlights:

- **The tooling's `maxed` account** misses quest variables and items a real player would have: Perilous Moons
  (Neypotzli), Rum Deal, Sins of the Father, Desert Treasure II, some Varlamore quests, A Porcine of Interest, and a
  spade, fire cape, diamond, raw chicken, angler outfit. Fixing it in the tooling would clear ~60 failures and make
  the checker more useful.
- **configurable-slayer-task-overlay** has wrong planes (God Wars Dungeon on plane 0) and coordinates in empty space.
  Its Catablepon, flesh crawlers and ankous use the wiki's Stronghold map (mapID 18) pins, which are not game
  coordinates (1970 5026 is the Pinball random event). Lesson: wiki pins on a non-zero mapID can't be trusted.
- **shortest-clue** needs a remap for the Tirannwn/Prifddinas clue (2222 3331) to the off-world area. Its existing
  `REMAPPED_DESTINATIONS` (Iban's temple, Pyramid Plunder, Mogre Camp) are applied by the extractor.
- **RuneLite core** world map icons often sit on the object they mark (dungeon entrances, boats) or on a map label,
  beyond the 2-tile snap. Expected.
- **Sea charting** blocked targets are the sea-snap branch above.

## Still to do

- **Sisterhood Sanctuary (The Nightmare):** our stair rows and Drakan's medallion put it on plane 1; RuneLite's
  icons and our League Evil Eye row say plane 0, and collision has walkable ground on both. Check the plane in game.
- **Prifddinas and the off-world elven lands** (≈10 targets): parts of the off-world copy (y 5900-6200: Trahaearn
  mine, Iorwerth camp, Arandar, Underground Pass exit, with Isafdar's dense forest, leaves, tripwires and log
  balances) are cut off. Needs a decision on how surface and off-world areas map before adding rows.
- **Quest and boss areas:** Waterbirth dungeon lower levels (1910 4367), Viyeldi caves (Legends' Quest, 2410 4714),
  Yama's Lair (1500 5596), Meiyerditch (staged Darkness of Hallowvale progress).
- **Tar swamp sulliuscep paths** (dynamic; 65 Woodcutting).
- **No connectors in the cache to work from:** Virer hunting ground (2525 7762), rooms behind doors at 2671 10396,
  a cave under a rope at 1311 9882 (RuneLite's "Chasm teleport scroll" icon; our scroll lands at 1439 10076).
- **Not yet traced:** plugins below install rank 32 (see `plugins.tsv`), not-enough-runes (H2 database), and
  advanced-map's icon tables.

## Tools added for triage

In `scripts/`: `ways_in.py` (connectors and world map links into an area, from the tooling's cache snapshot),
`connectors_box.py` (every connector in a box), `probe.py` (cache objects with menu options, via
`TileObjectProbeTest`; needs `maintenance.py cache` in the tooling checkout), `object_sides.py` (walkable tiles on
each side of an object, by area), `areas.py`, `entrances.py`, `nearby.py`, `render_failures.py`. In Java:
`./gradlew gates` (which requirement blocks a target) and `./gradlew reachMask`.

On cedric: this repo is at `~/osrs-pathfinding/plugin-targets`, the clean tooling checkout with the cache at
`~/osrs-pathfinding/worktrees/plugin-targets-tooling`, and the branches at `worktrees/transport-gaps` and
`worktrees/sea-snap`. To check a branch: `./gradlew checkTargets -PtoolingDir=../worktrees/plugin-targets-tooling
-PshortestPathDir=../transport-gaps` and compare with `build/results-master.tsv`.
