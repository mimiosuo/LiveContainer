#!/usr/bin/env python3
"""Verify package identity, versions and required integration resources."""
import os
import plistlib
import re
import sys
import zipfile


def require(condition, message):
    if not condition:
        raise ValueError(message)


def verify(path, kind):
    with zipfile.ZipFile(path) as ipa:
        require(ipa.testzip() is None, "corrupt ZIP member")
        names = ipa.namelist()
        require(len(names) == len(set(names)), "duplicate archive entries")
        require(all(not name.startswith("/") and ".." not in name.split("/") for name in names), "unsafe archive paths")
        roots = [n for n in names if re.fullmatch(r"Payload/[^/]+\.app/Info\.plist", n)]
        require(len(roots) == 1, "expected exactly one top-level application")
        root = roots[0].removesuffix("Info.plist")
        main = plistlib.loads(ipa.read(roots[0]))

        def executable(info, prefix):
            name = info["CFBundleExecutable"]
            require("/" not in name and name not in ("", ".", ".."), "invalid executable name")
            require(ipa.getinfo(prefix + name).file_size > 0, "missing executable")

        executable(main, root)
        if kind == "input":
            sidestore, ssroot = main, root
        else:
            require(main["CFBundleIdentifier"] == "com.kdt.livecontainer", "unexpected LiveContainer bundle ID")
            require(main["CFBundleShortVersionString"] == "3.8.15", "unexpected LiveContainer version")
            require(main["CFBundleVersion"] == "3.8.30", "unexpected LiveContainer build")
            revision = main.get("LCSourceCommit", "")
            require(re.fullmatch("[0-9a-f]{40}", revision) and
                    revision == os.environ.get("GITHUB_SHA", revision), "unexpected LiveContainer revision")
            ssroot = root + "Frameworks/SideStoreApp.framework/"
            sidestore = plistlib.loads(ipa.read(ssroot + "Info.plist"))
            executable(sidestore, ssroot)
            for relative in (
                "Frameworks/SideStoreApp.framework/LCAppInfo.plist",
                "Frameworks/SideStoreSupport.framework/Info.plist",
                "Intents.intentdefinition",
                "ViewApp.intentdefinition",
                "Metadata.appintents/extract.actionsdata",
                "PlugIns/LiveWidgetExtension.appex/Info.plist",
                "PlugIns/LiveProcess.appex/Info.plist",
            ):
                require(ipa.getinfo(root + relative).file_size > 0, f"missing {relative}")

        require(sidestore["CFBundleIdentifier"] == "com.SideStore.SideStore", "unexpected SideStore bundle ID")
        require(sidestore["CFBundleShortVersionString"] == "0.7.0", "unexpected SideStore version")
        require(int(sidestore["CFBundleVersion"]) == 703, "unexpected SideStore build")
        # SideSign links statically. Catch a build that packaged the old executable.
        binary = ipa.read(ssroot + sidestore["CFBundleExecutable"])
        for field in (b"X-Apple-Client-App-Name", b"X-Apple-I-Client-Bundle-Id"):
            require(field in binary, f"missing SideSign request field {field.decode()}")
        for marker in (b"Missing app or main refresh profile", b"Apple sign-in is rate limited",
                       b"Your pairing file is still saved.", b"No active pairing file",
                       b"The server list was empty or invalid.", b"The server list request timed out.",
                       b"Apple returned no verification session token.",
                       b"Apple did not return a certificate list.",
                       b"An Apple sign-in is already in progress.",
                       b"The signing archive is incomplete or unreadable.",
                       b"The active certificate needs a signing key.",
                       b"Too many Anisette provisioning steps.",
                       b"Apple reported an environment mismatch",
                       b"restarting sign-in after verification",
                       b"Could not refresh Anisette after verification.",
                       b"Anisette renewal failed before sign-in.",
                       b"On-device Anisette package integrity check failed.",
                       b"Could not verify the certificate in Keychain.",
                       b"SideStore / local checks"):
            require(marker in binary, f"missing SideStore update {marker.decode()}")
        if kind == "input":
            for relative in ("Intents.intentdefinition", "ViewApp.intentdefinition",
                             "Metadata.appintents/extract.actionsdata",
                             "PlugIns/AltWidgetExtension.appex/Info.plist"):
                require(ipa.getinfo(ssroot + relative).file_size > 0, f"missing {relative}")
        print(f"PASS: {kind} package identity, versions and required files")


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("input", "combined"):
        raise SystemExit("usage: verify_patched_ipa.py input|combined PATH")
    verify(sys.argv[2], sys.argv[1])
