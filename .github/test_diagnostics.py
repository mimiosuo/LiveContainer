#!/usr/bin/env python3
"""Exercise the actual diagnostics decisions, without a UI or a sign-in."""
from pathlib import Path
import subprocess
import tempfile


def fixture():
    folder = Path("Dependencies/PatchedSideStore/SideStore/Views/Settings/TechyThings/HealthCheck")
    model = (folder / "HealthCheckViewModel.swift").read_text()
    view = (folder / "HealthCheckView.swift").read_text()
    report = model[model.index("struct RefreshDiagnostics:"):model.index("@MainActor")]
    assert "ShareLink(item: viewModel.diagnosticReport)" in view
    assert "All requirements met" not in view
    for private in ["Keychain", "http", "email", "UDID", "UserDefaults", "remoteServerIp", "localizedDescription"]:
        assert private not in report
    snapshot = model[model.index("private func localSnapshot"):model.index("@Published var isWifiSatisfied")]
    for op in ["loadActiveCertificate(", "signIn(", "fetchAnisetteData(", "resolveDeviceIdentifier(", "debugLog(", "reset("]:
        assert op not in snapshot
    return "import Foundation\n" + report + r"""
@main struct Regression {
    static func main() {
        typealias Check = RefreshDiagnostics.Check
        let now = Date(timeIntervalSince1970: 10000)
        precondition(Check(expiry: now, hasKey: true, now: now) == .attention)
        precondition(Check(expiry: nil, hasKey: true, now: now) == .unknown)
        precondition(Check(expiry: .distantPast, hasKey: true, now: now) == .unknown)
        precondition(Check(expiry: now.addingTimeInterval(1), hasKey: true, now: now) == .ready)
        precondition(Check(expiry: .distantFuture, hasKey: false, now: now) == .attention)
        precondition(RefreshDiagnostics.reflector(local: true, configured: true, reached: false) == .unused)
        precondition(RefreshDiagnostics.reflector(local: false, configured: false, reached: true) == .attention)
        precondition(RefreshDiagnostics.reflector(local: false, configured: true, reached: nil) == .unknown)
        precondition(RefreshDiagnostics.reflector(local: false, configured: true, reached: true) == .ready)
        var sample = RefreshDiagnostics()
        sample.account = .ready
        sample.certificate = .attention
        let down = RefreshDiagnostics.reflector(local: false, configured: true, reached: false)
        let report = sample.report(pairing: nil, reflector: down, device: false)
        precondition(report.contains("Saved account = ready"))
        precondition(report.contains("Pairing = unknown"))
        precondition(report.contains("Remote path = attention"))
        precondition(report.contains("Signing certificate = attention"))
        precondition(report.split(separator: "\n").count == 8)
        print("PASS: certificate boundaries, remote path, unknown pairing and status-only sharing")
    }
}
"""


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "Diagnostics.swift"
        source.write_text(fixture())
        exe = Path(tmp) / "check"
        subprocess.run(["swiftc", "-swift-version", "6", "-parse-as-library", str(source), "-o", str(exe)], check=True)
        subprocess.run([exe], check=True, timeout=15)
