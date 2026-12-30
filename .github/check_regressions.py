"""Generate each offline Swift fixture from real patched sources before compilation."""
from pathlib import Path
import plistlib
import re
import runpy
import sys


def main():
    directory = Path(".github")
    build = (directory / "workflows/build.yml").read_text()
    verifier = (directory / "verify_patched_ipa.py").read_text()
    version = plistlib.loads(Path("LiveContainer/Info.plist").read_bytes())["CFBundleVersion"]
    if f'main["CFBundleVersion"] == "{version}"' not in verifier:
        sys.exit("Mismatch between bundle version and IPA verification")
    checks = sorted(directory.glob("test_*.py"))
    if not checks or not __debug__:
        sys.exit("Expected offline tests and Python assertions")
    for test in checks:
        if not re.search(r"^\s*python3 " + re.escape(str(test)) + r"(?:\s|$)", build, re.MULTILINE):
            sys.exit(f"Missing regression command in build workflow: {test}")
        fixture = runpy.run_path(str(test))["fixture"]
        args = []
        if test.name == "test_sidesign_request.py":
            args.append(Path("Dependencies/PatchedSideStore/Dependencies/SideSign/Sources/DeveloperPortal/Authentication.swift").read_text())
        if not fixture(*args).strip():
            sys.exit(f"No regression fixture from {test}")
    print(f"PASS: {len(checks)} offline Swift fixtures and build {version}")


if __name__ == "__main__":
    main()
