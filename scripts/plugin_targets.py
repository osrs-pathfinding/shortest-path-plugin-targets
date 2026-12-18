#!/usr/bin/env python3
"""Find Plugin Hub plugins that send locations to shortest-path, pull out those locations,
and compare the checker's results with the known-failures list.

Subcommands, in the order a full run uses them:

  discover   list Hub plugins that talk to shortest-path        -> plugins.tsv
  fetch      shallow-fetch each listed plugin at its Hub commit  -> work/repos/<plugin>/
  extract    pull locations out of each fetched plugin          -> targets/<plugin>.tsv
  points     merge every targets file into one unique list      -> build/points.tsv
  route      run the Java checker on those points (heavy: cedric) -> build/results.tsv
  report     join results to plugins and compare with known.tsv -> results.tsv, exit 1 on new failures
  check      extract + points + route + report in one go

Fetched plugin code is only ever read as text here; it is never built or run.
"""

import argparse
import concurrent.futures
import csv
import dataclasses
import fnmatch
import json as jsonlib
import os
import re
import subprocess
import sys
import tomllib
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / "work"
HUB = WORK / "plugin-hub"
REPOS = WORK / "repos"
SCAN = WORK / "scan"
SCAN_TSV = ROOT / "scan.tsv"
TARGETS = ROOT / "targets"
CONFIG = ROOT / "config"
PLUGINS_TSV = ROOT / "plugins.tsv"
KNOWN_TSV = ROOT / "known.tsv"
RESULTS_TSV = ROOT / "results.tsv"
BUILD = ROOT / "build"

sys.path.insert(0, str(Path(__file__).resolve().parent))
import extractors  # noqa: E402

# A plugin integrates with shortest-path when it names the plugin's message namespace. Any case, so a
# plugin that misspells it ("shortestPath", which shortest-path ignores) is found too.
INTEGRATION = re.compile(r'"shortestpath"', re.IGNORECASE)
SOURCE_SUFFIXES = (".java", ".kt")

# GitHub code search finds candidates quickly but misses some; `discover --full` scans every Hub plugin.
SEARCH_QUERIES = [
    'new PluginMessage("shortestpath"',
    '"shortestpath" PluginMessage',
    '"shortestpath", "path"',
    'PluginMessage shortestpath target',
]

OK_STATUSES = {"REACHED", "SNAPPED"}
FAIL_STATUSES = ["BLOCKED_TILE", "UNREACHABLE", "NO_MAP_DATA", "INVALID_COORDINATE"]
TARGET_FIELDS = ["x", "y", "z", "file", "line", "context", "group", "extractor", "count"]


def valid_coordinate(x, y, z):
    """Whether the point can exist in the game at all; the checker can't even represent the rest."""
    return 0 <= x < 32768 and 0 <= y < 32768 and 0 <= z <= 3


# ---------------------------------------------------------------- helpers

def read_tsv(path):
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def write_tsv(path, fields, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fields, delimiter="\t", lineterminator="\n", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def git(*args, cwd=None, check=True):
    # Hooks off: fetched repositories are untrusted.
    # No prompts: a deleted or private repository must fail, not wait for a password.
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    return subprocess.run(["git", "-c", "core.hooksPath=/dev/null", *args], cwd=cwd, check=check,
                          capture_output=True, text=True, env=env)


def repo_slug(url):
    m = re.match(r"https://github\.com/([^/]+/[^/]+?)(?:\.git)?/?$", url.strip())
    return m.group(1).lower() if m else None


def plugin_config(plugin):
    path = CONFIG / f"{plugin}.toml"
    if not path.exists():
        return {}
    with path.open("rb") as f:
        return tomllib.load(f)


# ---------------------------------------------------------------- discover

def update_hub():
    if (HUB / ".git").exists():
        git("fetch", "-q", "--depth", "1", "origin", "master", cwd=HUB)
        git("reset", "-q", "--hard", "FETCH_HEAD", cwd=HUB)
    else:
        HUB.parent.mkdir(parents=True, exist_ok=True)
        git("clone", "-q", "--depth", "1", "https://github.com/runelite/plugin-hub", str(HUB))


def hub_plugins():
    """Every Hub plugin as {plugin, repository, commit}."""
    plugins = []
    for path in sorted((HUB / "plugins").iterdir()):
        fields = {}
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                fields[key.strip()] = value.strip()
        if "repository" in fields and "commit" in fields:
            plugins.append({"plugin": path.name, "repository": fields["repository"], "commit": fields["commit"]})
    return plugins


def search_slugs():
    slugs = set()
    for query in SEARCH_QUERIES:
        out = subprocess.run(["gh", "search", "code", query, "--language", "java", "--limit", "1000",
                              "--json", "repository", "-q", ".[].repository.nameWithOwner"],
                             capture_output=True, text=True)
        if out.returncode != 0:
            sys.exit(f"gh search failed for {query!r}: {out.stderr.strip()}")
        slugs.update(line.strip().lower() for line in out.stdout.splitlines() if line.strip())
    return slugs


def install_counts():
    """Active installs per Hub plugin, as the RuneLite client shows them: {plugin: count}."""
    def get(url):
        request = urllib.request.Request(url, headers={"User-Agent": "plugin-targets"})
        with urllib.request.urlopen(request, timeout=60) as response:
            return jsonlib.load(response)
    version = get("https://static.runelite.net/bootstrap.json")["version"]
    return get(f"https://api.runelite.net/runelite-{version}/pluginhub")


def cmd_discover(args):
    update_hub()
    plugins = hub_plugins()
    installs = install_counts()
    previous = {row["plugin"]: row for row in read_tsv(PLUGINS_TSV)}
    if args.full:
        scanned = scan_all(plugins, args.jobs)
        found = {name for name, row in scanned.items() if row["status"] == "match"}
        errors = [row for row in scanned.values() if row["status"] == "error"]
        write_tsv(SCAN_TSV, ["plugin", "installs", "status", "files"],
                  sorted(({"plugin": p["plugin"], "installs": installs.get(p["plugin"], 0), **scanned[p["plugin"]]}
                          for p in plugins), key=lambda r: (-int(r["installs"]), r["plugin"])))
        print(f"scanned {len(scanned)} Hub plugins: {len(found)} match, {len(errors)} could not be fetched "
              f"(see {SCAN_TSV.name})")
        how = "scan"
    else:
        slugs = search_slugs()
        found = {p["plugin"] for p in plugins if repo_slug(p["repository"]) in slugs}
        how = "search"
    rows = []
    for p in plugins:
        if p["plugin"] in found:
            rows.append({**p, "found_by": how})
        elif p["plugin"] in previous:
            # Keep plugins found earlier (or added by hand); a search can miss them next time.
            rows.append({**p, "found_by": previous[p["plugin"]].get("found_by", "manual")})
    for name in args.add or []:
        match = [p for p in plugins if p["plugin"] == name]
        if not match:
            sys.exit(f"no Hub plugin named {name}")
        if name not in {r["plugin"] for r in rows}:
            rows.append({**match[0], "found_by": "manual"})
    for row in rows:
        row["installs"] = installs.get(row["plugin"], 0)
    rows.sort(key=lambda r: (-r["installs"], r["plugin"]))
    write_tsv(PLUGINS_TSV, ["plugin", "installs", "repository", "commit", "found_by"], rows)
    print(f"{len(rows)} plugins in {PLUGINS_TSV.name} ({len(found)} found by {how})")


def scan_one(p):
    """Fetch just the .java/.kt files of plugin p at its Hub commit and look for shortest-path messages.
    Cached per commit in work/scan/<plugin>, so an interrupted scan resumes."""
    path = SCAN / p["plugin"]
    marker = path / ".scanned"
    if marker.exists():
        commit, _, files = marker.read_text().partition("\n")
        if commit == p["commit"]:
            return {"status": "match" if files.strip() else "none", "files": files.strip()}
    try:
        if not (path / ".git").exists():
            path.mkdir(parents=True, exist_ok=True)
            git("init", "-q", cwd=path)
            git("remote", "add", "origin", p["repository"], cwd=path)
            git("sparse-checkout", "set", "--no-cone", "*.java", "*.kt", cwd=path)
        else:
            git("remote", "set-url", "origin", p["repository"], cwd=path)
        # Blobs come lazily, so only the sparse source files are downloaded.
        git("fetch", "-q", "--depth", "1", "--filter=blob:none", "origin", p["commit"], cwd=path)
        git("checkout", "-q", "--force", "FETCH_HEAD", cwd=path)
    except subprocess.CalledProcessError as e:
        return {"status": "error", "files": e.stderr.strip().splitlines()[-1][:200] if e.stderr.strip() else "?"}
    files = " ".join(sorted(f.relative_to(path).as_posix() for f in integration_files(path)))
    marker.write_text(f"{p['commit']}\n{files}")
    return {"status": "match" if files else "none", "files": files}


def scan_all(plugins, jobs):
    """Scan every Hub plugin. Slow (thousands of fetches): run it on cedric."""
    done = 0
    results = {}

    def one(p):
        return p["plugin"], scan_one(p)
    with concurrent.futures.ThreadPoolExecutor(jobs) as pool:
        for name, row in pool.map(one, plugins):
            results[name] = row
            done += 1
            if done % 100 == 0:
                print(f"[{done}/{len(plugins)}]", file=sys.stderr, flush=True)
    return results


# ---------------------------------------------------------------- fetch

def fetch(p):
    """Shallow-fetch plugin p at its Hub commit into work/repos/<plugin>; reuse it if already there."""
    path = REPOS / p["plugin"]
    if (path / ".git").exists():
        head = git("rev-parse", "HEAD", cwd=path, check=False).stdout.strip()
        if head == p["commit"]:
            return path
    else:
        path.mkdir(parents=True, exist_ok=True)
        git("init", "-q", cwd=path)
    # `sparse = [globs]` in a plugin's config checks out only those files, for big repositories
    # (RuneLite itself). Lazily fetched blobs need a named remote.
    sparse = plugin_config(p["plugin"]).get("sparse")
    if sparse:
        if git("remote", "get-url", "origin", cwd=path, check=False).returncode != 0:
            git("remote", "add", "origin", p["repository"], cwd=path)
        git("sparse-checkout", "set", "--no-cone", *sparse, cwd=path)
        git("fetch", "-q", "--depth", "1", "--filter=blob:none", "origin", p["commit"], cwd=path)
    else:
        git("fetch", "-q", "--depth", "1", p["repository"], p["commit"], cwd=path)
    git("checkout", "-q", "--force", "FETCH_HEAD", cwd=path)
    return path


def version_key(tag):
    return [int(n) if n.isdigit() else n for n in re.split(r"(\d+)", tag)]


def extra_repos(p):
    """Fetch other repositories a plugin takes its locations from, e.g. RuneLite's own clue data:

        [repos.runelite]
        url = "https://github.com/runelite/runelite"
        ref = "latest:runelite-parent-*"    # a tag, branch or commit; latest:<glob> = newest matching tag
        paths = ["runelite-client/src/main/java/net/runelite/client/plugins/cluescrolls/*"]

    saved as <repo>/.repos/<name>, with only `paths` checked out."""
    repos = plugin_config(p["plugin"]).get("repos", {})
    for name, spec in repos.items():
        ref = spec["ref"]
        if ref.startswith("latest:"):
            out = git("ls-remote", "--tags", "--refs", spec["url"], f"refs/tags/{ref[len('latest:'):]}").stdout
            tags = [line.split("refs/tags/", 1)[1] for line in out.splitlines() if "refs/tags/" in line]
            if not tags:
                raise OSError(f"no tag matches {ref} in {spec['url']}")
            ref = max(tags, key=version_key)
        path = REPOS / p["plugin"] / ".repos" / name
        if not (path / ".git").exists():
            path.mkdir(parents=True, exist_ok=True)
            git("init", "-q", cwd=path)
            git("remote", "add", "origin", spec["url"], cwd=path)
        git("sparse-checkout", "set", "--no-cone", *spec.get("paths", ["*"]), cwd=path)
        git("fetch", "-q", "--depth", "1", "--filter=blob:none", "origin", ref, cwd=path)
        git("checkout", "-q", "--force", "FETCH_HEAD", cwd=path)
        (path.parent / f"{name}.ref").write_text(ref + "\n")
    return len(repos)


def download(p):
    """Fetch the data a plugin downloads at runtime: `downloads = {"<name>" = "<url>"}` in its config,
    saved as <repo>/.downloads/<name> so extractors find it like any other file. Refreshed every run,
    since runtime data isn't pinned to the Hub commit."""
    downloads = plugin_config(p["plugin"]).get("downloads", {})
    for name, url in downloads.items():
        target = REPOS / p["plugin"] / ".downloads" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        request = urllib.request.Request(url, headers={"User-Agent": "plugin-targets"})
        with urllib.request.urlopen(request, timeout=60) as response:
            target.write_bytes(response.read())
    return len(downloads)


def cmd_fetch(args):
    plugins = selected(args)
    failed = []

    def one(p):
        try:
            fetch(p)
            download(p)
            extra_repos(p)
        except subprocess.CalledProcessError as e:
            failed.append((p["plugin"], e.stderr.strip()))
        except OSError as e:
            failed.append((p["plugin"], f"download: {e}"))
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        list(pool.map(one, plugins))
    for name, error in failed:
        print(f"fetch failed: {name}: {error}", file=sys.stderr)
    print(f"fetched {len(plugins) - len(failed)}/{len(plugins)}")
    return 1 if failed else 0


def selected(args):
    plugins = read_tsv(PLUGINS_TSV)
    if args.plugin:
        plugins = [p for p in plugins if p["plugin"] in args.plugin]
        missing = set(args.plugin) - {p["plugin"] for p in plugins}
        if missing:
            sys.exit(f"not in plugins.tsv: {', '.join(sorted(missing))}")
    return plugins


# ---------------------------------------------------------------- extract

def source_files(repo):
    for dirpath, dirnames, filenames in os.walk(repo):
        dirnames[:] = [d for d in dirnames if d not in (".git", "build", ".gradle", "test")]
        for name in filenames:
            yield Path(dirpath) / name


def integration_files(repo):
    hits = []
    for path in source_files(repo):
        if path.suffix in SOURCE_SUFFIXES:
            try:
                if INTEGRATION.search(path.read_text(encoding="utf-8", errors="replace")):
                    hits.append(path)
            except OSError:
                pass
    return hits


def remap_table(repo, config):
    """Points a plugin swaps for others before sending, read from its own source:

        [[remap]]
        files = ["src/main/java/com/example/Destinations.java"]
        regex = 'WorldPoint\\((?P<x>\\d+), (?P<y>\\d+), (?P<z>\\d+)\\), new WorldPoint\\((?P<x2>\\d+), (?P<y2>\\d+), (?P<z2>\\d+)\\)'

    One match per line; groups x y z name the point in the data, x2 y2 z2 what is sent instead."""
    table = {}
    for spec in config.get("remap", []):
        regex = re.compile(spec["regex"])
        paths = [p for glob in spec["files"] for p in repo.glob(glob) if p.is_file()]
        if not paths:
            raise SystemExit(f"remap files match nothing: {spec['files']}")
        for path in paths:
            for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
                m = regex.search(line)
                if m:
                    g = {k: int(v) for k, v in m.groupdict().items()}
                    table[(g["x"], g["y"], g["z"])] = (g["x2"], g["y2"], g["z2"])
        if not table:
            raise SystemExit(f"remap regex matched nothing in {spec['files']}")
    return table


def cmd_extract(args):
    unfetched = []
    for p in selected(args):
        repo = REPOS / p["plugin"]
        if not (repo / ".git").exists():
            unfetched.append(p["plugin"])
            continue
        config = plugin_config(p["plugin"])
        if config.get("skip"):
            (TARGETS / f"{p['plugin']}.tsv").unlink(missing_ok=True)
            print(f"{p['plugin']}: skipped ({config['skip']})")
            continue
        include = config.get("include", [])
        exclude = config.get("exclude", [])
        names = config.get("extractors", ["worldpoint"])
        remaps = remap_table(repo, config)
        rows = {}
        for name in names:
            for t in extractors.get(name)(repo, config):
                if (t.x, t.y, t.z) in remaps:
                    # The plugin sends the remapped point, not the one its data names.
                    x, y, z = remaps[(t.x, t.y, t.z)]
                    t = dataclasses.replace(t, x=x, y=y, z=z,
                                            context=f"{t.context} (remapped from {t.x} {t.y} {t.z})".strip())
                rel = t.file
                if include and not any(fnmatch.fnmatch(rel, pattern) for pattern in include):
                    continue
                if any(fnmatch.fnmatch(rel, pattern) for pattern in exclude):
                    continue
                key = (t.x, t.y, t.z, t.group)
                if key in rows:
                    rows[key]["count"] += 1
                else:
                    rows[key] = {"x": t.x, "y": t.y, "z": t.z, "file": rel, "line": t.line,
                                 "context": t.context, "group": t.group, "extractor": name, "count": 1}
        ordered = sorted(rows.values(), key=lambda r: (r["file"], int(r["line"]), r["x"], r["y"], r["z"], r["group"]))
        write_tsv(TARGETS / f"{p['plugin']}.tsv", TARGET_FIELDS, ordered)
        print(f"{p['plugin']}: {len(ordered)} points")
    if unfetched:
        print(f"{len(unfetched)} plugins not fetched yet, so not extracted (run fetch): {', '.join(unfetched)}",
              file=sys.stderr)


# ---------------------------------------------------------------- points

def all_targets():
    for path in sorted(TARGETS.glob("*.tsv")):
        for row in read_tsv(path):
            yield path.stem, row


def cmd_points(args):
    unique = sorted({(int(r["x"]), int(r["y"]), int(r["z"])) for _, r in all_targets()
                     if valid_coordinate(int(r["x"]), int(r["y"]), int(r["z"]))})
    out = Path(args.out)
    write_tsv(out, ["x", "y", "z"], [{"x": x, "y": y, "z": z} for x, y, z in unique])
    print(f"{len(unique)} unique points -> {out}")


# ---------------------------------------------------------------- route

def cmd_route(args):
    """Route to every point with the Java checker, through shortest-path-tooling's routing library."""
    results = Path(args.results)
    results.unlink(missing_ok=True)
    command = ["nix", "shell", "nixpkgs#jdk11", "--command", "./gradlew", "-q", f"-PtoolingDir={args.tooling_dir}",
               "checkTargets", f"-Pin={args.points}", f"-Pout={results}", f"-Pthreads={args.threads}"]
    run = subprocess.run(command, cwd=ROOT, stderr=subprocess.PIPE, text=True)
    # Progress lines are noise; anything else on stderr is worth seeing.
    for line in run.stderr.splitlines():
        if not re.fullmatch(r"\[\d+/\d+\]", line.strip()):
            print(line, file=sys.stderr)
    if run.returncode != 0 or not results.exists():
        sys.exit(f"checker failed (exit {run.returncode})")
    print(f"routed -> {results}")


def cmd_check(args):
    cmd_extract(args)
    cmd_points(args)
    cmd_route(args)
    return cmd_report(args)


# ---------------------------------------------------------------- report

def cmd_report(args):
    results = {(r["x"], r["y"], r["z"]): r for r in read_tsv(Path(args.results))}
    if not results:
        sys.exit(f"no results in {args.results}; run the checker first")
    commits = {p["plugin"]: p["commit"] for p in read_tsv(PLUGINS_TSV)}
    known = {(k["plugin"], k["x"], k["y"], k["z"]): k for k in read_tsv(KNOWN_TSV)}
    rows, missing = [], 0
    for plugin, t in all_targets():
        key = (t["x"], t["y"], t["z"])
        r = results.get(key)
        if r is None and not valid_coordinate(int(t["x"]), int(t["y"]), int(t["z"])):
            r = {"status": "INVALID_COORDINATE", "closest": "", "distance": ""}
        if r is None:
            missing += 1
            continue
        rows.append({"plugin": plugin, "commit": commits.get(plugin, "")[:10], **t, "status": r["status"],
                     "closest": r["closest"], "distance": r["distance"]})

    # A failing point in a group is fine when another point of the group routes.
    groups_ok = {(r["plugin"], r["group"]) for r in rows if r.get("group") and r["status"] in OK_STATUSES}
    for r in rows:
        r["failing"] = r["status"] not in OK_STATUSES and (r["plugin"], r.get("group", "")) not in groups_ok
        r["covered"] = "yes" if r["status"] not in OK_STATUSES and not r["failing"] else ""

    rows.sort(key=lambda r: (r["plugin"], r["file"], int(r["line"] or 0)))
    write_tsv(RESULTS_TSV, ["plugin", "commit", "x", "y", "z", "status", "covered", "closest", "distance", "file",
                            "line", "context", "group", "extractor"], rows)

    new = [r for r in rows if r["failing"] and (r["plugin"], r["x"], r["y"], r["z"]) not in known]
    fixed_keys = {(r["plugin"], r["x"], r["y"], r["z"]) for r in rows if not r["failing"]} & set(known)

    # One line per plugin: points that route, points failing, and how many of those are new.
    per = {}
    for r in rows:
        c = per.setdefault(r["plugin"], {"points": 0, "ok": 0, "covered": 0, "new": 0, **{s: 0 for s in FAIL_STATUSES}})
        c["points"] += 1
        if r["status"] in OK_STATUSES:
            c["ok"] += 1
        elif r["covered"]:
            c["covered"] += 1
        else:
            c[r["status"]] += 1
    for r in new:
        per[r["plugin"]]["new"] += 1
    headers = ["points", "ok", "covered", "BLOCKED_TILE", "UNREACHABLE", "NO_MAP_DATA", "INVALID_COORDINATE", "new"]
    short = ["points", "ok", "covered", "blocked", "unreach", "no-map", "invalid", "new"]
    width = max(len(p) for p in per) + 2
    print(f"{'plugin':{width}}" + "".join(f"{h:>9}" for h in short))
    for plugin in sorted(per):
        print(f"{plugin:{width}}" + "".join(f"{per[plugin][h]:>9}" for h in headers))
    print("\nok: reached or snapped beside; covered: fails, but another point sent with it routes")
    if missing:
        print(f"warning: {missing} points have no result; rerun points + route", file=sys.stderr)
    if fixed_keys:
        print(f"\n{len(fixed_keys)} known failures now route (remove them from known.tsv):")
        for k in sorted(fixed_keys):
            print("  " + "\t".join(k))
    if new:
        print(f"\n{len(new)} new failures; full list in {RESULTS_TSV.name}" + ("" if args.list else " (--list prints them)"))
        if args.list:
            for r in new:
                where = f"{r['file']}:{r['line']}" if r["line"] not in ("", "0") else r["file"]
                print(f"  {r['plugin']}\t{r['x']} {r['y']} {r['z']}\t{r['status']}\t{r['context']}\t{where}")
    if args.accept:
        accepted = [k for key, k in known.items() if key not in fixed_keys] + [
            {"plugin": r["plugin"], "x": r["x"], "y": r["y"], "z": r["z"], "status": r["status"], "blame": "",
             "note": ""} for r in new]
        accepted.sort(key=lambda k: (k["plugin"], int(k["x"]), int(k["y"]), int(k["z"])))
        write_tsv(KNOWN_TSV, ["plugin", "x", "y", "z", "status", "blame", "note"], accepted)
        print(f"\nknown.tsv updated: {len(accepted)} rows")
        return 0
    return 1 if new else 0


# ---------------------------------------------------------------- main

def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    d = sub.add_parser("discover", help="list Hub plugins that integrate with shortest-path")
    d.add_argument("--full", action="store_true", help="fetch and scan every Hub plugin instead of code search")
    d.add_argument("--add", nargs="+", metavar="PLUGIN", help="add Hub plugins by name")
    d.add_argument("--jobs", type=int, default=16)
    d.set_defaults(func=cmd_discover)

    for name, func, text in (("fetch", cmd_fetch, "fetch plugins at their Hub commits"),
                             ("extract", cmd_extract, "pull locations out of fetched plugins")):
        s = sub.add_parser(name, help=text)
        s.add_argument("plugin", nargs="*", help="only these plugins (default: all in plugins.tsv)")
        s.add_argument("--jobs", type=int, default=8)
        s.set_defaults(func=func)

    def points_args(s):
        s.add_argument("--points", dest="out", default=str(BUILD / "points.tsv"), help="unique points file")

    def route_args(s):
        s.add_argument("--tooling-dir", default=os.environ.get("TOOLING_DIR", "../shortest-path-tooling"),
                       help="shortest-path-tooling checkout (default $TOOLING_DIR or ../shortest-path-tooling)")
        s.add_argument("--threads", type=int, default=12)

    def report_args(s):
        s.add_argument("--results", default=str(BUILD / "results.tsv"))
        s.add_argument("--accept", action="store_true", help="add every new failure to known.tsv")
        s.add_argument("--list", action="store_true", help="print every new failure")

    pts = sub.add_parser("points", help="write the unique points for the checker")
    points_args(pts)
    pts.set_defaults(func=cmd_points)

    rt = sub.add_parser("route", help="route to every point with the Java checker (run on cedric)")
    points_args(rt)
    route_args(rt)
    rt.add_argument("--results", default=str(BUILD / "results.tsv"))
    rt.set_defaults(func=lambda a: cmd_route(argparse.Namespace(**vars(a), points=a.out)))

    r = sub.add_parser("report", help="join checker results and compare with known.tsv")
    report_args(r)
    r.set_defaults(func=cmd_report)

    c = sub.add_parser("check", help="extract, route and report in one go (run on cedric)")
    c.add_argument("plugin", nargs="*", help="only extract these plugins (default: all)")
    points_args(c)
    route_args(c)
    report_args(c)
    c.set_defaults(func=lambda a: cmd_check(argparse.Namespace(**vars(a), points=a.out)))

    args = parser.parse_args()
    sys.exit(args.func(args) or 0)


if __name__ == "__main__":
    main()
