# Recovering a combined SideStore installation

## First five minutes

1. Preserve the working installation and its pairing file. Record the build,
   the action that failed and any error code. Avoid sending raw logs.
2. In SideStore Settings open Health Check and select **Check Again**.
   **Share status only** reports fixed states and omits the detailed network
   section and Apple response text. Share the build and step separately.
3. On the monitoring machine run `sudo sidestore-status`. A stale check or
   an unavailable observer means the server state is unknown. A healthy
   server with a failed device check points to the phone path or pairing.
4. Use the matching topic below to inspect recent upstream issues, pull
   requests, releases and commits. Inspect code and reproduce with a test
   before incorporating a change. The watcher never applies upstream code.

| Symptom | First check | Topic |
| --- | --- | --- |
| Sign-in fails or returns 503 | Note which request failed. Honor any wait hint and avoid repeated code submissions. | `sign-in` |
| Provider or setup error | Check the selected provider and saved setup. Preserve the current provision. | `anisette` |
| Certificate import, renewal or crash | Check the active signing key and expiry. Avoid revoking a working certificate. | `signing` or `stability` |
| Device registration times out | Check both peers, then the active phone VPN and pairing. Retry registration after connectivity returns. | `connection` |
| Refresh stalls | Check the installed version before another attempt. | `refresh` |

For example, run `sudo sidestore-status --topic connection`. Live sign-in
acceptance, certificate revocation and an actual refresh still require the
relevant service. A missing local setup may also reflect unavailable Keychain
access. A remote path failure alone does not identify a failed server.

## Fix and test

Start with the [patch workflow](sidepatch.md). Check a fresh recursive
checkout with Python 3.9+ and Git. On a working branch, save the change and
a focused regression together. The quick checks run before the expensive
build. The diagnostic policy test requires Swift 6.

```sh
python3 -B tools/recovery/test_recovery.py
python3 -B .github/sidepatch.py prepare --fetch-kit
python3 -B .github/check_regressions.py
python3 .github/test_diagnostics.py
```

Preparation runs once per clean checkout. Use `check` for repeated checks.
The same-repository PR check has read-only permissions and produces no IPA.
The manual broker workflow executes all Swift harnesses, builds the native
dependency and verifies both IPAs. Update the version and release notes for
the next broker request. Keep changes to signing and data handling separate.

## ROG rollback

The archive timer checks the user's Downloads directory every 15 minutes.
It accepts combined LiveContainer-ios-gh builds carrying a full revision and
the single recorded 3.8.29 baseline verified by its exact digest. Files stay
in `~/.local/share/sidestore-rollback`, keyed by SHA-256. A new download is
a candidate. Its embedded revision identifies the claimed source, not its
authenticity. A digest and full commit from the independent broker receipt
are required for promotion. Verify both before confirming a successful device
refresh. Never confirm using values obtained only from the incoming IPA.

```sh
sidestore-archive list
sidestore-archive verify "$BROKER_SHA256"
sidestore-archive confirm "$BROKER_SHA256" "$BROKER_COMMIT" --refresh-succeeded
sidestore-archive restore "$KNOWN_GOOD_SHA256" "$HOME/Downloads/SideStore-rollback.ipa"
```

The restore command checks the contents again, requires prior confirmation
and refuses to overwrite an existing destination. It leaves the phone alone.
Use the normal iloader IPA path with the same account and bundle identity
if a rollback becomes necessary. Back up the containers first. A signature
may expire and an older build may be incompatible with newer stored data.

For a new ROG installation put archive.py under
`~/.local/share/sidestore-recovery/`, link it as `~/.local/bin/sidestore-archive`
and install the two sidestore-archive user units in `~/.config/systemd/user/`.
Enable the timer with `systemctl --user enable --now sidestore-archive.timer`.
Run `sidestore-archive keep PATH` for an IPA outside the monitored folder.
There is no automatic deletion. Check free space and the timer journal.

## KS5 monitoring

Use the units in `tools/recovery`. Install watch.py under
`/opt/sidestore-watch/` as a root-owned executable, link it to
`/usr/local/bin/sidestore-status` and install the watch and upstream units in
`/etc/systemd/system/`. Supply the two Tailscale IPv4 values as HOST_IP and
REFLECTOR_IP in a root-only `/etc/sidestore-watch.conf`. To inspect the four
existing reflector units set OVH_SSH_CONFIG and OVH_SSH_ALIAS to an existing
pinned SSH configuration and alias. No password, host key enrollment, remote
restart or port changes are required.

The one-minute timer checks peer presence and reachability. When configured,
a read-only SSH command checks the reflector, firewall, monitor timer and
continuous observer on the host. A second consecutive failure sets the
service to failed. A successful sample clears the alert. Inspect transitions
with `journalctl -u sidestore-watch.service`. A missing sample for three
minutes makes the status stale. This does not test the phone-only data path.

The separate unprivileged upstream timer queries the four public projects
every six hours. It inspects the latest 50 updated issues and PRs, 30 commits
and three releases per project. Titles are filtered by topic and each source
retains up to 60 entries. A busy feed or vague title can hide a relevant fix.
A failed fetch preserves previous results and marks them stale. The report
runs locally with no exposed listener, public issue creation or outbound
messages. Disable the timers with `systemctl disable --now sidestore-watch.timer
sidestore-upstream.timer` if needed. This leaves the reflector running.
