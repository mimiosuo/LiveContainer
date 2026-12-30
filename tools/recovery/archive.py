#!/usr/bin/env python3
"""Private IPA history. Confirmation always needs an independent broker receipt."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import stat
import tempfile
import zipfile

ROOT = Path.home() / ".local/share/sidestore-rollback"
BASE = ("3.8.29", "ec3ad0e1daa70586f4a8f9995a21ffa17689821d",
        "6261984de4334c7716dc25098abd582f1ac0fcc1629ce0acbd43fff45ce83f33")
LIMIT = 128 * 1024 * 1024
APP = "Payload/LiveContainer.app/"
EMBED = APP + "Frameworks/SideStoreApp.framework/"


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def regular(path):
    return not path.is_symlink() and path.is_file()


def digest(path):
    require(regular(path) and 0 < path.stat().st_size <= LIMIT, "Expected a regular IPA up to 128 MiB")
    with path.open("rb") as f:
        h = hashlib.sha256()
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def inspect(path):
    sha = digest(path)
    with zipfile.ZipFile(path) as archive:
        members = archive.infolist()
        require(len(members) <= 5000 and sum(m.file_size for m in members) <= 512 * 1024 * 1024,
                "Unexpected archive size")
        names = archive.namelist()
        require(len(names) == len(set(names)) and all(
            not n.startswith("/") and ".." not in n.split("/") and "\\" not in n for n in names
        ), "Unsafe or duplicate archive paths")
        require([n for n in names if re.fullmatch(r"Payload/[^/]+\.app/Info\.plist", n)] ==
                [APP + "Info.plist"], "Unexpected app layout")
        for root, bundle, binary in [(EMBED, "com.SideStore.SideStore", "SideStore"),
                                     (APP, "com.kdt.livecontainer", "LiveContainer")]:
            meta = root + "Info.plist"
            require(archive.getinfo(meta).file_size <= 1024 * 1024, "Oversized metadata")
            info = plistlib.loads(archive.read(meta))
            require(isinstance(info, dict) and info.get("CFBundleIdentifier") == bundle and
                    info.get("CFBundleExecutable") == binary and archive.getinfo(root+binary).file_size,
                    "Unexpected bundle or executable")
        version = str(info.get("CFBundleVersion", ""))
        source = str(info.get("LCSourceCommit", ""))
        if sha == BASE[2] and version == BASE[0]:
            source = BASE[1]
        require(re.fullmatch(r"\d{1,5}\.\d{1,5}\.\d{1,5}", version) and
                re.fullmatch("[0-9a-f]{40}", source), "No trusted baseline or embedded revision")
        require(archive.testzip() is None, "Damaged IPA")
    return {"build": version, "commit": source, "sha256": sha}


def entry(root, sha):
    require(re.fullmatch("[0-9a-f]{64}", sha), "Use a full SHA-256 from the broker")
    directory = root / sha
    require(directory.is_dir() and not directory.is_symlink(), "Unknown archive entry")
    return directory


def verify(root, sha):
    directory = entry(root, sha)
    record = inspect(directory / "app.ipa")
    metadata = directory / "record.json"
    require(regular(metadata) and record["sha256"] == sha and
            json.loads(metadata.read_text()) == record, "Archive identity mismatch")
    return record


def keep(root, path):
    sha = digest(path)
    if (root / sha).exists():
        return verify(root, sha)
    info = inspect(path)
    require(info["sha256"] == sha, "File changed during inspection")
    require(shutil.disk_usage(root).free > LIMIT + 1024**3, "Less than 1 GiB reserve")
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        folder = Path(tmp) / "entry"
        folder.mkdir(mode=0o700)
        shutil.copyfile(path, folder / "app.ipa")
        require(digest(folder / "app.ipa") == sha, "File changed during copy")
        (folder / "record.json").write_text(json.dumps(info, sort_keys=True) + "\n")
        folder.rename(root / sha)
    return info


def confirm(root, sha, commit):
    record = verify(root, sha)
    require(record["commit"] == commit, "Broker commit differs from IPA revision")
    marker = entry(root, sha) / "device-tested"
    if not marker.exists():
        with marker.open("x") as f:
            f.write(sha + " " + commit + "\n")
    require(confirmed(marker.parent, record), "Invalid confirmation")
    return record


def confirmed(folder, record):
    marker = folder / "device-tested"
    return regular(marker) and marker.read_text() == record["sha256"] + " " + record["commit"] + "\n"


def restore(root, sha, output):
    record = verify(root, sha)
    folder = entry(root, sha)
    require(confirmed(folder, record), "Device refresh has not been confirmed")
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        staged = Path(tmp) / "verified.ipa"
        shutil.copyfile(folder / "app.ipa", staged)
        require(digest(staged) == sha, "Restored file failed verification")
        os.link(staged, output)  # Atomic, never replace an existing file.
    return record


def scan(root, inbox):
    for path in sorted(inbox.glob("LiveContainer-ios-gh*.ipa")):
        if not regular(path) or not re.fullmatch(r"LiveContainer-ios-gh[0-9]+\.ipa", path.name):
            continue
        try:
            sha = digest(path)
            if (root / sha).is_dir():
                continue
            print("Archived", json.dumps(keep(root, path)))
        except ValueError as exc:
            if str(exc) != "No trusted baseline or embedded revision":
                print("Skipped", path.name, "during validation")
        except (OSError, KeyError, zipfile.BadZipFile, plistlib.InvalidFileException, RuntimeError):
            print("Skipped", path.name, "during validation")


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("list")
    commands.add_parser("scan").add_argument("inbox", type=Path)
    commands.add_parser("keep").add_argument("ipa", type=Path)
    for name in ("confirm", "verify", "restore"):
        cmd = commands.add_parser(name)
        cmd.add_argument("sha")
        if name == "confirm":
            cmd.add_argument("commit")
            cmd.add_argument("--refresh-succeeded", required=True, action="store_true")
        if name == "restore":
            cmd.add_argument("output", type=Path)
    args = parser.parse_args()
    root = args.root
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    require(not root.is_symlink() and root.stat().st_uid == os.getuid() and
            stat.S_IMODE(root.stat().st_mode) & 0o077 == 0, "Use a private archive directory")
    if args.action == "list":
        for directory in sorted(root.iterdir()):
            if re.fullmatch("[0-9a-f]{64}", directory.name):
                info = verify(root, directory.name)
                print("Device tested" if confirmed(directory, info) else "Candidate", json.dumps(info))
    elif args.action == "scan":
        scan(root, args.inbox)
    elif args.action == "keep":
        print(json.dumps(keep(root, args.ipa)))
    elif args.action == "verify":
        print(json.dumps(verify(root, args.sha)))
    elif args.action == "confirm":
        print("Device tested", json.dumps(confirm(root, args.sha, args.commit)))
    else:
        print("Restored", json.dumps(restore(root, args.sha, args.output)))


if __name__ == "__main__":
    try:
        main()
    except (OSError, KeyError, ValueError, zipfile.BadZipFile, plistlib.InvalidFileException) as exc:
        raise SystemExit(f"Archive check failed: {exc}")
