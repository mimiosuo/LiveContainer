# Adding a SideStore fix to LiveContainer

Start with the failure stage and the app build number. For a device registration
timeout, check the configured VPN, host and reflector first. A working sign-in
followed by an unreachable device can be a network outage. Avoid signing out or
resetting a working pairing just to reproduce one.

The last reported successful refresh used build 3.8.29 at
`ec3ad0e1daa70586f4a8f9995a21ffa17689821d`. Keep that revision and its verified
IPA available for comparison. An older IPA can require fresh signing.

## Check the patch sequence

Use Python 3.9 or later and Git in a fresh recursive checkout of this fork.
Run these commands from the LiveContainer root. The optional first-run flag
fetches only the CodeSignKit revision locked by SideStore if it is missing.

```sh
python3 .github/sidepatch.py check --fetch-kit
```

After setup, `check` works offline. It reads the pinned SideStore and SideSign
commits and the CodeSignKit lockfile. It applies the ordered list in
`.github/sidestore.series` to temporary indexes, leaving checked-out files and
staged changes alone. The result tells you whether the patches still apply.
The Swift tests and a device refresh check behavior separately.

## Save a new fix

1. Run `python3 .github/sidepatch.py prepare` once in a clean checkout. This
   checks the sequence first, then stages the existing patches inside each
   dependency. You can also use `prepare --fetch-kit` on first use.
2. Edit the affected source in `Dependencies/PatchedSideStore` or its nested
   dependencies. Leave your new edits unstaged. Extend the relevant regression
   test in the outer `.github` directory using synthetic inputs.
3. Use a short name starting with `sidestore-`, `sidesign-` or `codesignkit-`.
   Give paths relative to that dependency. For example, after editing the
   refresh operation, run

   ```sh
   python3 .github/sidepatch.py save sidestore-refresh-guard \
     SideStore/Core/Operations/PipelineOperations/RefreshAppOperation.swift
   python3 .github/sidepatch.py check
   ```

4. Review the new patch file and series entry. The patch is untracked until
   added. Check for private identifiers, keys, credentials and pairing data.
   Explicitly stage only the intended outer files. Avoid staging changed
   submodule pointers. Commit the fix and its test together on a repair branch.

`save` exports the difference from the prepared index for the named tracked
source files only. It leaves the dependency index unchanged. To make another
fix in the same dependency, prepare a fresh checkout with the first fix included.
For a new source file, deletion or project configuration edit, prepare the
patch manually, append its filename to the series and run `check`.

## Verify and release

Keep the existing test commands in the build workflow. On macOS, run the
relevant test after preparation, for example `python3 .github/test_refresh.py`.
When cutting a build, update the build number in `LiveContainer/Info.plist`
and `.github/verify_patched_ipa.py` together. Review the changes, merge, then
use the existing broker workflow for that exact revision. Retain the previous
IPA until the new build preserves the containers and passes a device refresh.

If a change breaks the build, revert its outer commit and recheck the full
sequence. If later changes depend on it, update those patches as well. Keep
native fixes in the minimuxer and idevice forks and review their pins separately.
