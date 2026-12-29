# Certificate crash and Apple sign-in follow-up

Investigated on 29 December 2026 for the combined build 3.8.24. The baseline was [3.8.23](https://github.com/mimiosuo/LiveContainer/commit/0968f3ac232f2de1104e311329775837b1115512). This follows the [earlier investigation](sign-in-investigation-2026-12-29.md).

## Where the reported crash occurs

[LiveContainer issue 1843](https://github.com/LiveContainer/LiveContainer/issues/1843) reports a trap in SideStore after sign-in, while provisioning a certificate and on opening Certificate Management. The [reporter's comment](https://github.com/LiveContainer/LiveContainer/issues/1843#issuecomment-8194015983) gives the same offset for three crashes.

The published [SideStore build 569](https://github.com/LiveContainer/SideStore/actions/runs/52472019088) has the exact version from the report, 0.7.0-20261229.569+41ced8c. I checked the IPA and debug files from the build against the release SHA-256 values. The executable and dSYM have matching arm64 UUIDs. The issue's ZIP attachment was unavailable through the GitHub connector, so I could not compare that UUID directly with the reporter's device or inspect the other frames.

| Evidence | Value |
| --- | --- |
| Executable and dSYM UUID | `C2F47F65-DA04-3CC5-8C5A-FF494D6F40A3` |
| Image base and reported offset | `0x100000000` + `0x6BC858` = `0x1006BC858` |
| Symbol | `CodeSignKit.ASN1Helper.parseTLV(from:at:)` at `0x1006BC480`, offset 984 bytes |
| Inlined Swift runtime check | `Range requires lowerBound <= upperBound` at `0x1006BC858`, four bytes, call site line 173 column 45 |
| Source | [CodeSignKit ASN1Helper.swift](https://github.com/mahee96/CodeSignKit/blob/d0c67710fda9a2646b9e829cb2cf443892728371/Sources/ASN1Helper.swift#L149-L187) |
| SideStore.ipa SHA-256 | `4eb1b59380f4dab151e76378bef5739c52e5b930b67b64f5ea0ce423d1f29eb4` |
| SideStore.dSYMs.zip SHA-256 | `a840539ba35dab9ef4769344543eab16aaa5aa2130bb60ffcbad4db1a2bd2386` |

The ordinary line table marks the instruction as compiler-generated. The DWARF inlined-subroutine record resolves it to the range check. The parser assembled a signed length before adding it to the cursor. A negative length can pass an upper-bound-only test and produce an inverted byte range. Swift traps before an ordinary thrown error can be caught. [CodeSignKit PR 1](https://github.com/mahee96/CodeSignKit/pull/1) independently describes this failure in certificate management and targets the same package revision.

The two screens both reach CertificateManager.getSignableCertificate, which can read an imported or embedded signing archive. SideSign passes it to CodeSignKit. Build 3.8.23 changed the separate SideStore certificate display reader. A successful login can therefore expose a pre-existing problem when account setup advances to certificates. The offset identifies a failure mechanism in the reported build. It does not identify which file, user setting or service response supplied the bytes.

## What changes in 3.8.24

- Xcode and SideSign use one local checkout of CodeSignKit pinned to the existing lockfile revision. The patch checks length bytes, offset and remaining space before constructing a range. It supports nonzero-based data slices and discards malformed sequences instead of returning partial records. SideSign checks the outer PFX framing before import. Existing signing, trust and key verification requirements remain.
- The certificate list now adds public data to an empty slot only. Previously a failed private archive read followed by a portal refresh could overwrite the existing archive with a public certificate. A failed keychain read now stops that cache write. Signable results require a nonempty key and matching serial when specified. This cannot recover an archive already overwritten or prove that a private key matches its certificate.
- The [combined app's upstream sign-in change](https://github.com/LiveContainer/SideSign/commit/7167e5d4521d8c15cc2161d5d9e031bfb267da04) pairs the default sign-in user agent with Anisette. Our previous version could use a different agent for the same exchange. This build pairs them, respects a non-default GrandSlam override, and normalizes the OS label only when the client descriptor exactly matches the stock default. Saved settings are unchanged. The existing [SideStore app fields](https://github.com/SideStore/SideSign/pull/15) remain.
- A 30-second remote response used to match only the server and device identifier. The cache now checks the full request settings and a digest of the provisioning data. It rejects expired, future-dated and stale in-flight entries. A cache hit never returns a blob for the caller to save again. A -20970 rejection clears the transient remote response before another manual submission. No new password retries, server selection changes or provisioning resets were added.

## What remains uncertain

The latest [SideStore 1861](https://github.com/SideStore/SideStore/issues/1861) replies still report rejections. [SideStore 1883](https://github.com/SideStore/SideStore/issues/1883) describes different failures on separate attempts. The newer iloader reports [1694](https://github.com/nab138/iloader/issues/1694) and [1695](https://github.com/nab138/iloader/issues/1695) fail during provisioning before Apple account validation. No report proves a universal cause for -20970. A desktop provisioning outage cannot be repaired by an iOS application update.

The offline workflow exercises the actual Swift length reader, a simulated keychain, signability checks, cache boundaries and request construction. It also checks the compiled archives. Real installation, existing keychain access, an Apple login, two-factor verification and refresh require a device. A malformed archive may now be rejected safely and still need replacement from a trusted backup.

Back up app data first. Use the same signing account and app identifier, keep extensions and install in place. Keep working sessions. Check the existing containers and open Certificate Management without revoking anything. If sign-in is required, submit once. Stop on failure and note the step and code. Check one manual refresh. For a fresh crash, record the embedded SideStore version, image UUID and image-relative fault offset. Keep credentials, account identifiers, signing archives, pairing data and full logs private.
