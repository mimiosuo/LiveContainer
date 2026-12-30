#!/usr/bin/env python3
"""Replay the combined app's dependency patches or save a focused new fix."""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SERIES = HERE / "sidestore.series"
STORE = ROOT / "Dependencies/PatchedSideStore"
SIGN = STORE / "Dependencies/SideSign"
KIT = STORE / "Dependencies/CodeSignKit"
TARGETS = {"sidestore": STORE, "sidesign": SIGN, "codesignkit": KIT}
LOCK = "AltStore.xcodeproj/project.xcworkspace/xcshareddata/swiftpm/Package.resolved"
KIT_URL = "https://github.com/mahee96/CodeSignKit.git"
NAME = re.compile(r"(sidestore|sidesign|codesignkit)-[a-z0-9]+(?:-[a-z0-9]+)*\.patch")


def git(repo, *args, index=None, data=None):
    env = os.environ.copy()
    if index is not None:
        env["GIT_INDEX_FILE"] = str(index)
    return subprocess.run(
        ["git", "--literal-pathspecs", "-C", str(repo), *args],
        env=env, input=data, stdout=subprocess.PIPE, check=True,
    ).stdout


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def pinned(repo, expected):
    require((repo / ".git").exists() and repo.resolve() == repo,
            f"Missing or redirected checkout: {repo}. See docs/sidepatch.md.")
    require(git(repo, "rev-parse", "HEAD").decode().strip() == expected,
            f"{repo.name} must be checked out at {expected}")


def sources(fetch_kit):
    pinned(STORE, git(ROOT, "rev-parse", "HEAD:Dependencies/PatchedSideStore").decode().strip())
    pinned(SIGN, git(STORE, "rev-parse", "HEAD:Dependencies/SideSign").decode().strip())
    pins = json.loads(git(STORE, "show", "HEAD:" + LOCK))["pins"]
    revisions = [p["state"]["revision"] for p in pins if p["identity"] == "codesignkit"]
    require(len(revisions) == 1 and re.fullmatch("[0-9a-f]{40}", revisions[0]),
            "Expected one locked CodeSignKit revision")
    if fetch_kit and not KIT.exists():
        with tempfile.TemporaryDirectory(dir=KIT.parent) as tmp:
            dest = Path(tmp) / "CodeSignKit"
            git(KIT.parent, "init", "-q", str(dest))
            git(dest, "fetch", "--depth=1", "--no-tags", KIT_URL, revisions[0])
            git(dest, "checkout", "-q", "--detach", revisions[0])
            pinned(dest, revisions[0])
            dest.rename(KIT)
    pinned(KIT, revisions[0])


def target(name):
    match = NAME.fullmatch(name)
    require(match, f"Bad patch name: {name!r}")
    return TARGETS[match.group(1)]


def series():
    names = SERIES.read_text(encoding="utf-8").splitlines()
    require(names and len(set(names)) == len(names), "Empty or duplicate patch list")
    require(set(names) == {p.name for p in HERE.glob("*.patch")},
            "Patch files and sidestore.series disagree. Check for missing or unlisted files.")
    patches = []
    for name in names:
        repo = target(name)
        path = HERE / name
        require(path.is_file() and not path.is_symlink(), f"Invalid patch file: {name}")
        patches.append((repo, name, path.read_bytes()))
    return patches


def replay(patches, indexes=None):
    for repo, name, data in patches:
        try:
            git(repo, "apply", "--cached" if indexes else "--index", "--whitespace=error",
                index=indexes[repo] if indexes else None, data=data)
        except subprocess.CalledProcessError:
            raise SystemExit(f"Cannot apply {name} to {repo.name}. See the Git error above.")


def preflight(patches):
    # Each dependency gets a disposable index so overlapping patches see prior edits.
    with tempfile.TemporaryDirectory() as tmp:
        indexes = {repo: Path(tmp) / key for key, repo in TARGETS.items()}
        for repo, index in indexes.items():
            git(repo, "read-tree", "HEAD", index=index)
        replay(patches, indexes)
        return {repo: git(repo, "write-tree", index=index) for repo, index in indexes.items()}


def prepare(patches, trees):
    for repo in trees:
        for flags in ([], ["--cached"]):
            dirty = git(repo, "diff", *flags, "--name-only", "--ignore-submodules=dirty")
            require(not dirty, f"{repo.name} has tracked edits. Use a fresh checkout.")
        added = git(repo, "diff", "--diff-filter=A", "--name-only", "-z",
                    "HEAD", trees[repo].decode().strip())
        for name in added.split(b"\0"):
            if name:
                path = repo / os.fsdecode(name)
                require(not os.path.lexists(path), f"File already exists: {path}")
    replay(patches)
    for repo, tree in trees.items():
        require(git(repo, "write-tree") == tree, f"Unexpected staged result in {repo.name}")
    print(f"Prepared {len(patches)} patches. Edit the dependency files without staging them.")


def save(args, patches, trees):
    name = args.name + ".patch"
    repo = target(name)
    require(git(repo, "write-tree") == trees[repo],
            "Expected the prepared index. Run prepare in a fresh checkout before editing.")
    for filename in args.files:
        path = repo / filename
        require(path.is_file() and path.resolve().is_relative_to(repo) and
                path.suffix in {".swift", ".m", ".mm", ".h", ".c", ".cpp", ".rs"} and
                path.resolve() == path and
                git(repo, "ls-files", "-z", "--", filename) == os.fsencode(filename) + b"\0",
                f"Expected a tracked source file relative to {repo.name}: {filename}")
    change = git(repo, "diff", "--no-ext-diff", "--no-textconv", "--no-color",
                 "--src-prefix=a/", "--dst-prefix=b/", "--", *args.files)
    require(change and b"\nBinary files " not in change, "Expected text changes in the named files")
    preflight(patches + [(repo, name, change)])
    require(not SERIES.is_symlink() and SERIES.read_bytes().endswith(b"\n"),
            "Expected a plain series file with a final newline")
    output = HERE / name
    with output.open("xb") as file:
        file.write(change)
    try:
        with SERIES.open("a", encoding="utf-8") as file:
            file.write(name + "\n")
    except OSError:
        output.unlink()
        raise
    print(f"Saved .github/{name} and updated .github/sidestore.series. Review both before staging.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for command, help_text in (("check", "Replay against the pins in temporary Git indexes"),
                               ("prepare", "Check, then apply to clean dependency checkouts")):
        cmd = commands.add_parser(command, help=help_text)
        cmd.add_argument("--fetch-kit", action="store_true",
                         help="Fetch the locked CodeSignKit revision if missing")
    cmd = commands.add_parser("save", help="Export one fix from explicitly named tracked files")
    cmd.add_argument("name", help="Example: sidestore-refresh-guard")
    cmd.add_argument("files", nargs="+", help="Paths relative to the selected dependency")
    args = parser.parse_args()
    patches = series()
    sources(getattr(args, "fetch_kit", False))
    trees = preflight(patches)
    if args.action == "check":
        print(f"OK: {len(patches)} patches apply to the pinned sources.")
    elif args.action == "prepare":
        prepare(patches, trees)
    else:
        save(args, patches, trees)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"sidepatch: {error}")
