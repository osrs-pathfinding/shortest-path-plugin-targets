#!/usr/bin/env python3
"""Find Plugin Hub plugins that send locations to shortest-path, pull out those locations,
and compare the checker's results with the known-failures list.

Subcommands, in the order a full run uses them:

  discover   list Hub plugins that talk to shortest-path        -> plugins.tsv
  fetch      shallow-fetch each listed plugin at its Hub commit  -> work/repos/<plugin>/
  extract    pull locations out of each fetched plugin          -> targets/<plugin>.tsv
  points     merge every targets file into one unique list      -> build/points.tsv
  (run the Java checker: ./gradlew checkTargets)                 -> build/results.tsv
  report     join results to plugins and compare with known.tsv -> results.tsv, exit 1 on new failures

Fetched plugin code is only ever read as text here; it is never built or run.
"""

import argparse
import concurrent.futures
import csv
import fnmatch
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / "work"
HUB = WORK / "plugin-hub"
REPOS = WORK / "repos"
TARGETS = ROOT / "targets"
CONFIG = ROOT / "config"
PLUGINS_TSV = ROOT / "plugins.tsv"
KNOWN_TSV = ROOT / "known.tsv"
RESULTS_TSV = ROOT / "results.tsv"
BUILD = ROOT / "build"

sys.path.insert(0, str(Path(__file__).resolve().parent))
import extractors  # noqa: E402

# A plugin integrates with shortest-path when it names the plugin's message namespace.
INTEGRATION = re.compile(r'"shortestpath"')
SOURCE_SUFFIXES = (".java", ".kt")

# GitHub code search finds candidates quickly but misses some; `discover --full` scans every Hub plugin.
SEARCH_QUERIES = [
    'new PluginMessage("shortestpath"',
    '"shortestpath" PluginMessage',
    '"shortestpath", "path"',
    'PluginMessage shortestpath target',
]

OK_STATUSES = {"REACHED", "SNAPPED"}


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
    return subprocess.run(["git", "-c", "core.hooksPath=/dev/null", *args], cwd=cwd, check=check,
                          capture_output=True, text=True)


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


def cmd_discover(args):
    update_hub()
    plugins = hub_plugins()
    previous = {row["plugin"]: row for row in read_tsv(PLUGINS_TSV)}
    if args.full:
        found = {p["plugin"] for p in scan_all(plugins, args.jobs)}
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
    rows.sort(key=lambda r: r["plugin"])
    write_tsv(PLUGINS_TSV, ["plugin", "repository", "commit", "found_by"], rows)
    print(f"{len(rows)} plugins in {PLUGINS_TSV.name} ({len(found)} found by {how})")


def scan_all(plugins, jobs):
    """Fetch every Hub plugin and keep those that integrate. Slow: run it on cedric."""
    def one(p):
        try:
            path = fetch(p)
        except subprocess.CalledProcessError:
            return None
        return p if integration_files(path) else None
    with concurrent.futures.ThreadPoolExecutor(jobs) as pool:
        return [p for p in pool.map(one, plugins) if p]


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
    git("fetch", "-q", "--depth", "1", p["repository"], p["commit"], cwd=path)
    git("checkout", "-q", "--force", "FETCH_HEAD", cwd=path)
    return path


def cmd_fetch(args):
    plugins = selected(args)
    failed = []

    def one(p):
        try:
            fetch(p)
        except subprocess.CalledProcessError as e:
            failed.append((p["plugin"], e.stderr.strip()))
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


def cmd_extract(args):
    for p in selected(args):
        repo = REPOS / p["plugin"]
        if not (repo / ".git").exists():
            print(f"{p['plugin']}: not fetched; run fetch first", file=sys.stderr)
            continue
        config = plugin_config(p["plugin"])
        if config.get("skip"):
            (TARGETS / f"{p['plugin']}.tsv").unlink(missing_ok=True)
            print(f"{p['plugin']}: skipped ({config['skip']})")
            continue
        exclude = config.get("exclude", [])
        names = config.get("extractors", ["worldpoint"])
        rows = {}
        for name in names:
            for t in extractors.get(name)(repo, config):
                rel = t.file
                if any(fnmatch.fnmatch(rel, pattern) for pattern in exclude):
                    continue
                key = (t.x, t.y, t.z)
                if key in rows:
                    rows[key]["count"] += 1
                else:
                    rows[key] = {"x": t.x, "y": t.y, "z": t.z, "file": rel, "line": t.line,
                                 "context": t.context, "extractor": name, "count": 1}
        ordered = sorted(rows.values(), key=lambda r: (r["file"], int(r["line"]), r["x"], r["y"], r["z"]))
        write_tsv(TARGETS / f"{p['plugin']}.tsv", ["x", "y", "z", "file", "line", "context", "extractor", "count"], ordered)
        print(f"{p['plugin']}: {len(ordered)} points")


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


# ---------------------------------------------------------------- report

def cmd_report(args):
    results = {(r["x"], r["y"], r["z"]): r for r in read_tsv(Path(args.results))}
    if not results:
        sys.exit(f"no results in {args.results}; run the checker first")
    commits = {p["plugin"]: p["commit"] for p in read_tsv(PLUGINS_TSV)}
    known = {(k["plugin"], k["x"], k["y"], k["z"]): k for k in read_tsv(KNOWN_TSV)}
    rows, new, fixed, missing = [], [], [], 0
    for plugin, t in all_targets():
        key = (t["x"], t["y"], t["z"])
        r = results.get(key)
        if r is None and not valid_coordinate(int(t["x"]), int(t["y"]), int(t["z"])):
            r = {"status": "INVALID_COORDINATE", "closest": "", "distance": ""}
        if r is None:
            missing += 1
            continue
        row = {"plugin": plugin, "commit": commits.get(plugin, "")[:10], **t, "status": r["status"],
               "closest": r["closest"], "distance": r["distance"]}
        rows.append(row)
        k = known.get((plugin, *key))
        if r["status"] not in OK_STATUSES and k is None:
            new.append(row)
        elif r["status"] in OK_STATUSES and k is not None:
            fixed.append(row)
    rows.sort(key=lambda r: (r["plugin"], r["file"], int(r["line"])))
    write_tsv(RESULTS_TSV, ["plugin", "commit", "x", "y", "z", "status", "closest", "distance", "file", "line",
                            "context", "extractor"], rows)

    by_status = {}
    for r in rows:
        by_status[r["status"]] = by_status.get(r["status"], 0) + 1
    print(f"{len(rows)} plugin points: " + ", ".join(f"{s} {n}" for s, n in sorted(by_status.items())))
    if missing:
        print(f"warning: {missing} points have no result; rerun points + checker", file=sys.stderr)
    if fixed:
        print(f"\n{len(fixed)} known failures now route (remove them from known.tsv):")
        for r in fixed:
            print(f"  {r['plugin']}\t{r['x']} {r['y']} {r['z']}\t{r['status']}")
    if new:
        print(f"\n{len(new)} new failures (fix, or add to known.tsv with a note):")
        for r in new:
            print(f"  {r['plugin']}\t{r['x']} {r['y']} {r['z']}\t{r['status']}\t{r['file']}:{r['line']}")
    if args.accept:
        accepted = list(known.values()) + [
            {"plugin": r["plugin"], "x": r["x"], "y": r["y"], "z": r["z"], "status": r["status"], "blame": "",
             "note": ""} for r in new]
        accepted = [k for k in accepted if (k["plugin"], k["x"], k["y"], k["z"]) not in
                    {(r["plugin"], r["x"], r["y"], r["z"]) for r in fixed}]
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

    pts = sub.add_parser("points", help="write the unique points for the checker")
    pts.add_argument("--out", default=str(BUILD / "points.tsv"))
    pts.set_defaults(func=cmd_points)

    r = sub.add_parser("report", help="join checker results and compare with known.tsv")
    r.add_argument("--results", default=str(BUILD / "results.tsv"))
    r.add_argument("--accept", action="store_true", help="add every new failure to known.tsv")
    r.set_defaults(func=cmd_report)

    args = parser.parse_args()
    sys.exit(args.func(args) or 0)


if __name__ == "__main__":
    main()
