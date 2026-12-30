# Patched SideStore integration

LiveContainer upstream baseline: 5c4900e1f20d802c043646f55c93c66dcd131db0.
Marketing version 3.8.15, custom build 3.8.16. Existing bundle identity,
entitlements, application data layout and upstream packaging conventions are
retained.

The SideStore gitlink pins the exact reviewed fork commit
a15a269f7198186868bd04ef6e17f548493f6783 (0.7.0 build 0701), including its
minimuxer pin 6daf35f9f9052937c84cce4fef98402e9a3a59fc. The build workflow
checks these pins, executes the production Swift regression harness, builds
both applications and replaces the moving nightly download with that locally
built SideStore IPA. The upstream packaging helper is checksum-pinned. No new
signing or entitlement changes are made. The fork workflow is manual-dispatch
only, for KS5 broker admission rather than untracked push builds or public
nightly publishing. The integration does not add the upstream integration
branch's separate bundle-ID verification relaxation.

Local verification: shell syntax, Python parse, YAML parse, metadata checks,
two valid and four invalid synthetic package cases. The archive checks
validate identity, versions and required resources, not code execution or
device acceptance. Actual macOS compilation and physical-device tests remain
required. Do not treat delivery as installation. Preserve existing signing
identity, backup data and confirm the on-device installation result before
repeating a timed-out operation.

## Build 3.8.17

Pins SideStore 31db1ae741a787a0415c3dfef9340062c9a0e88a (0.7.0 / 0702) with the combined pairing-file import correction. Existing endpoint recovery and minimuxer pin retained. The combined build runs both regression harnesses and verifies both package identities and build numbers. No changes to app identity or signing requirements. Device acceptance remains pending.

## Build 3.8.18

Pins SideStore e7645462d6b25b87b7e2016dd561a1d032038c70 (0.7.0 / 0703), minimuxer 6013d69bedeca50b28193f0dafb477874081abe0, and native idevice 9f275a79cc3a6dcc2a14440d8c58fd1778e76d2c. Adds the native build and regression step used by the standalone SideStore workflow, before compiling the embedded app. Includes the native transport backpressure and jktcp 0.1.8 fixes. Existing bundle identity, marketing version, signing and packaging are unchanged. Combined macOS compilation and device acceptance remain unverified; automatic installed-version reconciliation is outstanding.

## Build 3.8.19

The combined build applies `.github/sidesign-client-identity.patch` to SideSign
`752d1ef602aa792a432ffa1e71646dc1ecf7363c` before compiling SideStore 0703.
The GrandSlam sign-in request now identifies the embedded client as SideStore
(`com.SideStore.SideStore`) to address [error -20970](https://github.com/SideStore/SideStore/issues/1861).
The two fields follow the [SideSign proposal](https://github.com/SideStore/SideSign/pull/15).
Remove this patch when updating to a dependency that supplies those fields.

The workflow tests the Swift request builder with synthetic inputs and checks
both IPA executables for the header names. The outer application keeps
`com.kdt.livecontainer`, version 3.8.15 and its existing entitlements.
There are no new sign-in attempts, server changes or resets of local state.

For device testing, back up important data and use the same signing account
and bundle ID to install the combined IPA over the existing app. Verify that
the previous containers are visible. Try one sign-in with normal two-factor
authentication, then a refresh. Stop on failure and record only the error code
and step. Keep passwords, codes, pairing files and tokens private.

## Build 3.8.20

The pinned dependencies, signing settings and application identity remain unchanged.
The workflow applies two more local patches after the 3.8.19 request fields.

- Both refresh modes use the target bundle ID for the main profile. Cellular
  batches save dates per completed app, map extension IDs and publish widgets
  once. A failed install or save still requests the data restoration shortcut.
  This addresses [SideStore issue 1850](https://github.com/SideStore/SideStore/issues/1850).
- Certificate selection checks the requested serial, and import can complete a
  public certificate with a signing key. Key sorting performs one lookup per
  item. See SideStore commits [a6cb0e7](https://github.com/SideStore/SideStore/commit/a6cb0e7b5cbe8ab5feef2a357dc9a6bdd6ad5aa0)
  and [3078460](https://github.com/SideStore/SideStore/commit/3078460a031bef3e5824c55e72ad83b0e7497bd8).
- SideSign distinguishes rate limits and service failures and keeps malformed
  sign-in responses out of diagnostics. A provisioned v3 request stays on v3.
  Cancellation stops server failover. No automatic Apple sign-in retries or
  server list changes were added.
- The Shortcuts bridge waits for a single launch and registers the reply before
  requesting refresh. An interruption releases the waiting caller. The combined
  app includes selected fixes from LiveContainer commits
  [89cc569](https://github.com/LiveContainer/LiveContainer/commit/89cc5693a8160371a35b0f2f996709027199f42c),
  [8db9124](https://github.com/LiveContainer/LiveContainer/commit/8db91242de6e8aba139bbb97dcd897dc7ea6294b)
  and [213be7e](https://github.com/LiveContainer/LiveContainer/commit/213be7e8796fc9e8fc89e0f79ecf14dd0ac71206)
  for opening SideStore, hidden app taps and JIT-less diagnostics.

The workflow runs the Swift methods against in-memory fixtures, checks both
archives for the update and requires the LiveProcess extension in the combined
IPA. Test Shortcuts, app and extension dates, cellular restoration and container
retention on an actual device. Back up first and preserve the existing signing
identity and extensions. Stay signed in if an account is working. Check the
[ongoing login issue](https://github.com/SideStore/SideStore/issues/1882) before
attempting a new login. No account recovery or service availability is guaranteed.

## Build 3.8.21

The combined app applies an additional local patch after the 3.8.20 changes.
Dependency pins, login requests, background keepalive preferences, signing and
bundle identifiers are unchanged.

- The four profile and certificate checks use the same inclusive expiration
  boundary without the weak-linked date operator reported in
  [SideStore PR 1880](https://github.com/SideStore/SideStore/pull/1880).
- Legacy XML and binary pairing files are split with the pinned parser. Each
  destination is created without replacing existing files. A conflict or failed
  write retains the legacy source. Successful migration preserves a working
  active protocol. This cannot repair pairing that the device has revoked.
- Health Check distinguishes missing, unloaded and rejected pairings. It
  reuses readiness probes, checks optional JIT support separately and offers
  **Check Again** after a connection change. See
  [SideStore issue 1872](https://github.com/SideStore/SideStore/issues/1872).
- Background refresh sets callbacks before work starts, breaks reference cycles,
  forwards initialization and late errors, and preserves completed outcomes after
  partial failure. LiveProcess cancellation unblocks the waiting Shortcut.
- Window mounting and teardown guards draw on LiveContainer proposals
  [1787](https://github.com/LiveContainer/LiveContainer/pull/1787) and
  [1788](https://github.com/LiveContainer/LiveContainer/pull/1788).
  Dock layout and gestures tolerate a disappearing window.

Offline checks exercise date boundaries, pairing migration, Health Check and
refresh callbacks. Both archives must contain the updated SideStore code.
On device, back up first and update in place. Check existing containers, Health
Check with the VPN connected, a manual refresh and a Shortcut. Test virtual
windows and lock-screen automation separately. Keep working sessions signed in.

## Build 3.8.22

This build keeps 3.8.21 and changes only the embedded Anisette server catalog.

- Accept a nonempty array or an object containing a nonempty servers array.
  Reject unreadable or incomplete lists before writing. Retain the saved list
  after a timeout, gateway error or unusable response. A readable mirror can
  supply a damaged primary file without overwriting the damaged file on read.
- Merge by address in linear time, keep ordering and hidden preferences and
  avoid writing identical refresh results. Reopening the list uses a recent
  result for five minutes. Manual refresh can still request an immediate update.
- A failed automatic fetch waits 15 minutes before a boot retry. A successful
  daily fetch lasts 24 hours. Error reporting no longer sends an extra probe.
- Offline imports stay local. Stale responses cannot overwrite a new import.
  No server is added to the defaults and Apple login behavior stays unchanged.

The workflow tests the catalog actor in isolation using a temporary directory,
an isolated defaults suite and fake responses, including an import during a
pending download. Confirm server selection, offline mode, hidden entries and
refresh on device. These changes protect the list during outages. They do
not repair remote servers or renew a rejected pairing.

## Build 3.8.23

The [December 29 investigation](sign-in-investigation-2026-12-29.md) explains the
evidence and remaining risks. The verification and sign-in patches apply after
the previous five. They distinguish service failures from a rejected code,
limit overlapping sign-in work, remove sensitive authentication diagnostics,
preserve existing certificates on cancellation and check portal inventories
before issuance. The offline tests compare the old and new verification parsers.
The build keeps the same dependency pins, app identity, signing settings and
network configuration. Physical-device validation is still required.

## Build 3.8.24

The [crash investigation](certificate-crash-3824.md) maps the published
build 569 offset to CodeSignKit's range check. Both the project and SideSign
compile the patched CodeSignKit revision from the lockfile. The combined build
also protects stored certificate archives, aligns the default sign-in client
settings and invalidates stale Anisette responses. Saved app identity, signing
settings, server choices and user configuration are retained. The workflow
exercises the changed Swift paths offline and checks both archives. Apple login
and device installation require separate confirmation.

## Build 3.8.25

This includes the [3.8.24 fixes](certificate-crash-3824.md) and corrects a
certificate lookup during an iloader update. A format mismatch can prevent
reuse of the running certificate and lead to a replacement prompt. It does
not explain an Apple sign-in rejection or prove which input caused issue 1843.

- [iloader 2.4.8](https://github.com/nab138/iloader/blob/78dc66b5fdc5dcc18b67712b0802e718c61c610f/src-tauri/Cargo.lock#L2620-L2622)
  uses isideload 1.0.2. The [combined app installer](https://github.com/nab138/isideload/blob/53968d3052fca3ea4696ac99227e2c88daccea6f/isideload/src/sideload/application.rs#L301-L334)
  writes ALTCertificateID into the embedded SideStore bundle. Its
  [serial formatter](https://github.com/nab138/isideload/blob/53968d3052fca3ea4696ac99227e2c88daccea6f/isideload/src/sideload/cert_identity.rs#L102-L110)
  removes leading zero digits. [CodeSignKit](https://github.com/mahee96/CodeSignKit/blob/d0c67710fda9a2646b9e829cb2cf443892728371/Sources/ASN1Helper.swift#L263-L268)
  removes whole leading zero bytes and prints two digits per remaining byte.
  The same serial can therefore appear as `ABC` and `0ABC`.
- SideStore pads an odd-length hexadecimal bundle value for the comparison.
  It passes the exact certificate serial from the portal into the existing
  lookup. Keychain names, archive contents, private key requirements and
  post-import serial checks stay unchanged. Local keys still take priority.
  The certificate list skips reading an embedded archive declared for another
  serial. Bundles without a certificate ID retain the earlier lookup behavior.
- The offline tests exercise all 255 possible nonzero first bytes, a long
  serial, malformed identifiers, unrelated certificates, missing metadata and
  the provisioning selection with a simulated portal. The two formats differ
  for first bytes 01 through 0F. The prevalence on devices is unknown.

After an in-place update, check the existing containers and Certificate
Management before trying one refresh. Stop if offered unexpected revocation.
Use a trusted backup for a missing key. This update cannot recover a lost
key or fix a failure in the desktop installer's provisioning service.

## Build 3.8.26

See the [current issues and recovery tests](provisioning-and-certificates-3826.md).
The two recovery patches follow the 3.8.25 patches. They separate Apple
provisioning failures from provider outages, close interrupted connections,
check sessions after a wait, verify certificate storage, and limit a failed
activation retry to the selected certificate. An automatic inventory refresh
can only cache public data. Key removal still needs explicit confirmation.

## Build 3.8.27

The previous build included the Anisette serial in the client profile
inside each GrandSlam request body. It omitted the corresponding HTTP
header on those requests. [isideload's change for -29004](https://github.com/nab138/isideload/commit/629759e29850991b7af3874f7d3ea26a006b0b4f)
adds that header and also changes provisioning state. Reports in
[SideStore #1862](https://github.com/SideStore/SideStore/issues/1862) and
[#1857](https://github.com/SideStore/SideStore/issues/1857) show mixed outcomes.

The combined app now sends an existing nonempty ASCII alphanumeric serial
as the matching header for init, complete and apptokens. The default 0
stays out of the header. The app preserves the configured value, saved
provisioning data, certificates and account. A -29004 message names the
operation and reports header presence on the local request. It cannot
confirm which fields reached Apple or why Apple rejected the request.
The sign-in operation discards the temporary Anisette response and waits for
a new user submission. There is no automatic login retry for this error.

The Mac workflow checks 96 offline request variants, 16 diagnostic cases
and header redaction, then checks the new message in both archives.
A successful build cannot confirm service acceptance. Keep the existing
settings during the first device test. If the error repeats, report just
the stage, header presence and error number. Avoid repeated submissions.

## Build 3.8.28

Build 3.8.27 reached the first GrandSlam request with the serial header
present and still received -29004. This happens before the password proof
or certificate provisioning. A settings change can leave the existing
Anisette setup in use. Whether this caused the rejection is unknown.

The [iloader dependency change](https://github.com/nab138/isideload/commit/629759e29850991b7af3874f7d3ea26a006b0b4f)
uses a new storage key. The [LiveContainer SideStore change](https://github.com/LiveContainer/SideStore/commit/41ced8cb3cad5d4499017b536a99a86bd9a80a9b)
keeps new setup data after successful sign-in. This fork gives the choice
to the person signing in.

1. On the iOS sign-in screen tap **Renew Anisette** and **Renew Once**.
   The button changes to **Renewal On**. Tap it again to cancel.
2. Submit the form once. Opening the prompt sends no credentials. Renewal
   requires saved setup data and uses the existing identifier, client
   settings and active HTTPS provider or installed on-device libraries.
3. If Apple rejects the request, pause attempts. Record the stage and
   code only. The temporary setup is discarded. A successful account
   response and a final settings check are required before saving.

Each submission consumes the choice. This path makes one provisioning
request sequence with no automatic provider changes, generated device
identifiers or retries on rejection. Closing the form discards the choice.
Separate scratch storage keeps temporary provisioning files isolated.
The renewed routing value is bound to the corresponding saved setup.
An explicit routing override still takes priority. Checked Keychain writes
use best-effort rollback. Keychain does not provide a multi-item transaction.
Remote service state is outside the app's control. Ordinary sign-in retains
the existing behavior.

On-device package downloads now stop before extraction if a supplied
SHA-256 value is empty, malformed or mismatched. Sources with no checksum
retain existing behavior. Cached libraries are outside this download check.

The offline Swift harness covers the one-use choice, unchanged identifier,
remote and local providers, cancellation, stale settings, failed writes,
routing and package checks. It uses synthetic data. Device UI and Apple
acceptance require separate verification.

## Build 3.8.29

The preceding build got past the environment rejection with an explicit
renewal. Entering the device code then led to HTTP 503. That particular
message came from the sign-in exchange after the app treated verification
as successful. It did not identify which subsequent request failed.

[SideStore #1866](https://github.com/SideStore/SideStore/issues/1866)
reports HTML 503 responses. An [iloader report](https://github.com/nab138/iloader/issues/971)
describes 503 during the app-token request after verification. These reports
cannot establish the failing stage for this device.

- The error now names the operation and distinguishes sign-in after the
  second factor from the initial exchange. The app displays a wait time
  for a numeric or standard HTTP-date Retry-After value.
- On the renewal path the app checks the same saved setup and settings
  after code entry. When the 30-second cache window has elapsed, it obtains
  fresh headers using the staged setup. A changed identity or provider
  stops the operation. No second provisioning is performed.
- Only a post-verification app-session response with HTTP 502, 503 or 504
  from the expected endpoint and no Retry-After can offer **Retry App
  Session**. The prompt expires in 30 seconds. A tap repeats only that
  request once in the current session. A rate limit, connection error or
  rejection stops the operation. Password and code submissions remain
  outside the retry path.
- Session lifetime logging no longer converts arbitrary server numbers to
  integers. Invalid numeric lifetimes return an error.

A failed renewal still leaves the previously saved setup in place. If an
error persists, pause sign-in and record the stage and status only. The
offline harness covers synthetic HTTP responses, cancellation, delays,
stale headers, failed storage and retry limits. Apple service availability
and the on-device result remain external to the tests.

## Build 3.8.30

[Recovery guide](recovery.md) · [Patch workflow](sidepatch.md)

Health Check now separates the saved Apple sign-in, device registration,
Anisette setup, active signing certificate, pairing and end-to-end remote
path. An optional share sheet emits only fixed labels and states. It excludes
addresses, raw errors, credentials, team and device identifiers. A successful
device check alone cannot determine Apple service availability.

The build applies the complete ordered series, runs the offline tests and
embeds the exact Git revision as LCSourceCommit before archiving. The IPA
verifier checks that revision against the build job. The app identifier,
entitlements, deployment pins and manual broker release process stay the same.
