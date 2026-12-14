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
