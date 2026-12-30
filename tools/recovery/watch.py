#!/usr/bin/env python3
"""Independent, read-only Tailscale checks and public upstream changes on KS5."""
import argparse
import concurrent.futures
import datetime
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import unicodedata
import urllib.request

STATE = Path("/var/lib/sidestore-watch")
UPSTREAM = Path("/var/lib/sidestore-upstream") / "upstream.json"
REPOS = ("SideStore/SideStore", "SideStore/SideSign", "LiveContainer/LiveContainer", "nab138/iloader")
FEEDS = {"issues": "issues?state=all&sort=updated&direction=desc&per_page=50",
         "commits": "commits?per_page=30", "releases": "releases?per_page=3"}
TOPICS = {
    "sign-in": r"auth|sign[ -]?in|login|log in|apple ?id|apple account|2fa|verification|session|20970|29004|\b503\b",
    "anisette": r"anisette|adi\.pb|provisioning data|grandslam|serial number",
    "signing": r"certific|p12|pfx|provision|keychain|signing|codesign|sidesign|private key",
    "connection": r"pairing|pair file|remote endpoint|reflector|tailscale|vpn|minimux|idevice|tunnel|reachab|lockdown",
    "refresh": r"refresh|re-sign|resign|install|expir|shortcut|sidestore|livecontainer|iloader|app id",
    "stability": r"crash|timeout|freez|regression|hang|corrupt|data loss|security",
}


def load(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def write(path, value):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", delete=False) as out:
        json.dump(value, out, sort_keys=True, ensure_ascii=True)
        out.write("\n")
    os.replace(out.name, path)


def peers(snapshot, host, relay, ping):
    if snapshot.get("BackendState") != "Running" or not snapshot.get("Self", {}).get("Online"):
        return "observer unavailable"
    online = {ip: p.get("Online") for p in (snapshot.get("Peer") or {}).values()
              for ip in p.get("TailscaleIPs", [])}
    if host not in online or relay not in online:
        return "peer missing"
    if not online[host] and not online[relay]:
        return "host and reflector offline"
    if not online[relay]:
        return "reflector offline"
    if not ping(relay):
        return "reflector peer probe failed"
    if not online[host]:
        return "host peer offline, reflector reachable"
    return "peers reachable" if ping(host) else "host probe failed, reflector reachable"


def transition(old, result, now):
    failures = 0 if result == "peers reachable" else old.get("failures", 0) + 1
    state = "healthy" if not failures else ("alert" if failures >= 2 else "checking")
    previous = old.get("state")
    history = old.get("history", [])
    if previous != state or old.get("detail") != result:
        history = (history + [{"time": now, "state": state, "detail": result}])[-40:]
    return {"checked": now, "state": state, "detail": result, "failures": failures,
            "last_ok": now if not failures else old.get("last_ok"), "history": history}


def services(config, alias):
    # Use a provisioned, pinned SSH route. This never requests escalation
    # or changes any unit. Keep transport failure separate from inactive units.
    if not config or not alias:
        return "peers reachable"
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.-]*", alias):
        raise ValueError("Invalid host alias")
    units = ["private-sidestore-reflector.service", "private-sidestore-firewall.service",
             "private-sidestore-monitor.timer", "private-sidestore-continuous.service"]
    command = ["ssh", "-T", "-F", config, "-oBatchMode=yes", "-oStrictHostKeyChecking=yes",
               "-oUpdateHostKeys=no", "-oConnectTimeout=6", "-oConnectionAttempts=1",
               "-oForwardAgent=no", "-oClearAllForwardings=yes", "-oControlPath=none",
               alias, "systemctl", "is-active", *units]
    try:
        probe = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return "remote service check unavailable"
    states = probe.stdout.splitlines()
    if probe.returncode == 255 or len(states) != len(units):
        return "remote service check unavailable"
    for unit, state in zip(units, states):
        if state != b"active":
            return unit + " inactive"
    return "peers reachable"


def monitor(path, host, relay):
    def ping(addr):
        reply = subprocess.run(["tailscale", "ping", "--c=2", "--timeout=4s", addr],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
        return reply.returncode == 0
    try:
        raw = subprocess.check_output(["tailscale", "status", "--json"], timeout=6,
                                      stderr=subprocess.DEVNULL)
        result = peers(json.loads(raw), host, relay, ping)
    except (OSError, ValueError, subprocess.SubprocessError):
        result = "observer unavailable"
    if result == "peers reachable":
        result = services(os.environ.get("OVH_SSH_CONFIG"), os.environ.get("OVH_SSH_ALIAS"))
    old = load(path)
    new = transition(old, result, int(time.time()))
    new["service_check"] = bool(os.environ.get("OVH_SSH_CONFIG") and os.environ.get("OVH_SSH_ALIAS"))
    write(path, new)
    if new["history"] != old.get("history"):
        print(new["state"], result, flush=True)
    return 1 if new["state"] == "alert" else 0


def clean(text):
    text = "".join(c for c in text[:600] if not unicodedata.category(c).startswith("C"))
    return " ".join(text.split())[:150]


def normalize(repo, feed, items):
    if not isinstance(items, list):
        raise ValueError("Unexpected feed")
    records = []
    for row in items:
        if feed == "issues":
            title, key = row["title"], str(row["number"])
            kind = "PR" if "pull_request" in row else "issue"
            slug = ("pull/" if kind == "PR" else "issues/") + str(int(key))
            status = "merged" if row.get("pull_request", {}).get("merged_at") else row["state"]
            when = row["updated_at"]
        elif feed == "commits":
            data = row["commit"]
            title, key = data["message"].splitlines()[0], row["sha"]
            if not re.fullmatch("[0-9a-f]{40}", key):
                raise ValueError("Invalid revision")
            kind, slug, status, when = "commit", "commit/" + key, "landed", data["committer"]["date"]
        else:
            title, key = row["name"] or row["tag_name"], str(row["id"])
            if row.get("draft") or not row.get("published_at"):
                continue
            kind, slug, when = "release", "releases", row["published_at"]
            status = "prerelease" if row.get("prerelease") else "released"
        title = clean(title)
        tags = [label for label, regex in TOPICS.items() if re.search(regex, title, re.I)]
        if not tags and kind != "release":
            continue
        records.append({"id": key, "kind": kind, "status": clean(status), "updated": clean(when),
                        "topics": tags, "title": title, "url": f"https://github.com/{repo}/{slug}"})
    return records


def fetch(repo, feed):
    request = urllib.request.Request(f"https://api.github.com/repos/{repo}/{FEEDS[feed]}",
        headers={"User-Agent": "SideStore-Release-Watch", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(request, timeout=15) as response:
        payload = response.read(4_000_001)
    if len(payload) > 4_000_000:
        raise ValueError("Oversized feed")
    return normalize(repo, feed, json.loads(payload))


def update(path, getter=fetch):
    previous = load(path).get("feeds", {})
    results, changes, errors = {}, [], []
    now = int(time.time())
    work = [(repo, feed) for repo in REPOS for feed in FEEDS]
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        jobs = {(repo, feed): pool.submit(getter, repo, feed) for repo, feed in work}
        for (repo, feed), job in jobs.items():
            key = repo + "/" + feed
            old = previous.get(key, {})
            try:
                fresh = job.result()
            except (OSError, ValueError, TypeError, IndexError, KeyError, AttributeError) as error:
                results[key] = dict(old, error=type(error).__name__)
                errors.append(key)
                continue
            by_id = {i["id"]: i for i in old.get("items", [])}
            for item in fresh:
                if item != by_id.get(item["id"]):
                    changes.append((repo, item))
                by_id[item["id"]] = item
            items = sorted(by_id.values(), key=lambda i: i["updated"], reverse=True)
            results[key] = {"checked": now, "items": items[:60]}
    write(path, {"checked": now, "feeds": results})
    print(f"{len(changes)} new or updated matches, {len(errors)} unavailable feeds")
    for repo, item in changes[:20]:
        print(repo, item["kind"], item["status"], item["url"])
    if errors:
        print("Retained last successful data for", ", ".join(errors), file=sys.stderr)
    return 1 if errors else 0


def stamp(seconds):
    if not seconds:
        return "never"
    return datetime.datetime.fromtimestamp(seconds, datetime.timezone.utc).isoformat(timespec="seconds")


def report(root, topic=None):
    state = load(root / "reflector.json")
    now = time.time()
    stale = not 0 <= now - state.get("checked", 0) < 180
    print("Private reflector   ", "STALE" if stale else state.get("state"), state.get("detail", "unknown"))
    print("Last successful check", stamp(state.get("last_ok")))
    if state.get("service_check"):
        print("Configured checks   Tailscale peers and four remote systemd units")
    print("Check the full device path in SideStore Health Check.")
    for event in state.get("history", [])[-4:]:
        print(" ", stamp(event["time"]), event["detail"])
    data = load(UPSTREAM if root == STATE else root / "upstream.json")
    print("\nUpstream updates   ", stamp(data.get("checked")))
    missing = 0
    for repo in REPOS:
        rows, warnings = [], []
        for feed in FEEDS:
            group = data.get("feeds", {}).get(repo + "/" + feed, {})
            if group.get("error") or not 0 <= now - group.get("checked", 0) < 8 * 3600:
                warnings.append(feed + " stale")
                missing += 1
            rows.extend(item for item in group.get("items", []) if not topic or topic in item["topics"])
        print("\n" + repo, ", ".join(warnings))
        for item in sorted(rows, key=lambda x: x["updated"], reverse=True)[:6]:
            print(" ", item["updated"][:10], item["kind"], item["status"], item["title"])
            print("   ", item["url"])
    return int(stale or state.get("state") != "healthy" or missing != 0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=STATE)
    parser.add_argument("command", choices=["monitor", "upstream", "status"], default="status", nargs="?")
    parser.add_argument("--topic", choices=list(TOPICS))
    args = parser.parse_args()
    if args.command == "monitor":
        import ipaddress
        ips = [ipaddress.ip_address(os.environ[v]) for v in ("HOST_IP", "REFLECTOR_IP")]
        if ips[0] == ips[1] or not all(i in ipaddress.ip_network("100.64.0.0/10") for i in ips):
            raise SystemExit("Expected distinct private Tailscale IPv4 endpoints")
        sys.exit(monitor(args.root / "reflector.json", *(str(i) for i in ips)))
    if args.command == "upstream":
        sys.exit(update(UPSTREAM if args.root == STATE else args.root / "upstream.json"))
    sys.exit(report(args.root, args.topic))
