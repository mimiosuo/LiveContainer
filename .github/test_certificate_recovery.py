#!/usr/bin/env python3
"""Exercise the provisioning retry loop and import state machine with offline doubles."""
from pathlib import Path
import tempfile
import subprocess


def part(text, begin, end):
    start = text.index(begin)
    return text[start:text.index(end, start + len(begin))] + "\n"


def fixture():
    store = Path("Dependencies/PatchedSideStore/SideStore")
    core = store / "Core"
    flow = (core / "Auth/Flows/CertificateProvisioningFlow.swift").read_text()
    view = (store / "Views/Settings/Advanced/Certificates/CertificatesViewModel.swift").read_text()
    manager = (core / "Certificates/CertificateManager.swift").read_text()
    login = (core / "Operations/StandaloneOperations/SignInOperation.swift").read_text()
    auth = (core / "Auth/AuthManager.swift").read_text()
    assert "try await ALTAppleAPI.shared.fetchTeams(for: account, session: session)" in login
    assert "DeveloperPortalProxy.shared.fetchTeams(" not in login
    listing = part(view, "func loadCertificates(", "func startBulkImport(")
    assert "saveLocalCertificate" not in listing and "getSignableCertificate(" not in listing
    assert "saveX509Certificate(remoteCert)" in listing and "self.inventoryID == requestID" in listing
    assert "getAuthenticatedSession()" not in view
    assert "guard CertificateManager.shared.saveCertificate(cert)" in view
    clear = part(manager, "func clearLocalPrivateKey(", "private func recordCertificate(")
    assert "previous.x509.data == publicData" in clear and clear.count("CertificateStorageError.active") == 2
    assert "try CertificateManager.shared.clearLocalPrivateKey(for: cert)" in view
    activate = part(manager, "public func setActiveCertificate(", "public func clearActiveCertificate(")
    assert activate.count("Self.convert(") == 1
    assert activate.index("try Keychain.shared.storeSigningArchive(") < activate.index("self.activeCertificate = active")
    return r"""
import Foundation

enum Keychain { enum CertificateStorageError: Error { case unavailable } }
enum ALTCertificateError: Error { case decryptionFailed }
enum OperationError: Error { case cancelled, notAuthenticated }
struct ALTTeam {}
struct ALTX509Certificate {
    var serialNumber: String
    init?(data: Data) {
        guard data.first == 1 else { return nil }
        serialNumber = "public"
    }
}
extension Data { var isPKCS12: Bool { first == 2 || first == 3 } }
struct ALTCertificate {
    var privateKey: Data
    var x509 = ALTX509Certificate(data: Data([1]))!
    var serialNumber: String { x509.serialNumber }
    init(p12Data: Data, password: String? = nil) throws {
        if p12Data.first == 2 && password != "fixture" { throw ALTCertificateError.decryptionFailed }
        privateKey = p12Data.first == 2 ? Data([1]) : Data()
    }
}
enum Decision { case retry, skip, cancel }
final class Handler {
    var decision = Decision.retry
    func resolveProvisioningError(_ error: Error) async -> Decision { decision }
}
final class CertificateManager {
    static let shared = CertificateManager()
    var attempts = 0
    var fail = false
    func setActiveCertificate(_ certificate: ALTCertificate) throws {
        attempts += 1
        if attempts == 1 || fail { throw Keychain.CertificateStorageError.unavailable }
    }
    func saveX509Certificate(_ cert: ALTX509Certificate) -> Bool { !fail }
}
final class Flow {
    var handler: Handler? = Handler()
    var requests = 0
    func performCertificateResolution(for team: ALTTeam) async throws -> (certificate: ALTCertificate?, activate: Bool) {
        requests += 1
        return (try ALTCertificate(p12Data: Data([2]), password: "fixture"), true)
    }
""" + part(flow, "func resolveCertificate(", "private func performCertificateResolution(") + r"""
}
struct ALTAppleAPISession {
    var dsid: String
    var authToken: String
    var anisetteData: Int
    var xcodeVersion: String
}
struct TaskChainCoalescer {
    static let shared = TaskChainCoalescer()
    func coalesce<T>(key: String, _ operation: () async throws -> T) async throws -> T { try await operation() }
}
enum AnisetteProvider {
    static var afterFetch: () -> Void = {}
    static func fetch() async throws -> Int { afterFetch(); return 1 }
}
struct AnisetteConfigManager {
    static let shared = AnisetteConfigManager()
    func resolvedXcodeVersion() async -> String { "fixture" }
}
final class Account {
    var adsid: String? = "A"
    var xcodeToken: String? = "fixture"
""" + part(auth, "public func getAuthenticatedSession(", "public func getAuthenticatedTeam(") + r"""
}
""" + part(view, "struct PendingImport", "enum PrivateKeyImportError") + r"""
@MainActor final class Imports {
    var pendingImports: [PendingImport] = []
    var currentImportIndex = 0
    var importFailedCount = 0, importSuccessCount = 0
    var lastUsedPassword = "", importPasswordInput = ""
    var promptedIndex: Int?
    var importID = UUID()
    var importNeedsCorrection = false, showPasswordPromptForImport = false, showImportSummary = false
    var importedSerialsThisBatch = [String:(hasPrivateKey: Bool, filename: String)]()
    var failedImportsList = [String]()
    var certificates = [ALTX509Certificate]()
    var refreshes = 0
    func loadCertificates(presentingViewController: Any?) { refreshes += 1 }
    func hasPrivateKey(for cert: ALTX509Certificate) -> Bool { false }
    func saveLocalCertificate(_ cert: ALTCertificate) throws {
        if CertificateManager.shared.fail { throw Keychain.CertificateStorageError.unavailable }
    }
""" + part(view, "func startBulkImport(", "func createCertificate(") + view[view.index("private func recordSuccessfulImport("):] + r"""
@main struct Regression {
    @MainActor static func main() async throws {
        let flow = Flow()
        let cert = try await flow.resolveCertificate(for: ALTTeam())
        precondition(cert != nil && flow.requests == 1 && CertificateManager.shared.attempts == 2)
        let account = Account()
        let result = try await account.getAuthenticatedSession()
        precondition(result.dsid == "A")
        for index in 0...2 {
            account.adsid = "A"
            account.xcodeToken = "fixture"
            AnisetteProvider.afterFetch = {
                if index == 0 { account.adsid = nil }
                if index == 1 { account.adsid = "B" }
                if index == 2 { account.xcodeToken = "changed" }
            }
            do { _ = try await account.getAuthenticatedSession(); fatalError() }
            catch OperationError.notAuthenticated {}
        }
        let base = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: base, withIntermediateDirectories: false)
        defer { try? FileManager.default.removeItem(at: base) }
        let raw = base.appendingPathComponent("public")
        let p12 = base.appendingPathComponent("archive")
        let noKey = base.appendingPathComponent("publicOnly")
        let missing = base.appendingPathComponent("missing")
        try Data([1]).write(to: raw)
        try Data([2]).write(to: p12)
        try Data([3]).write(to: noKey)
        let list = Imports()
        list.cancelImport()
        list.startBulkImport(urls: Array(repeating: missing, count: 1000))
        precondition(list.importFailedCount == 1000 && list.importSuccessCount == 0 && list.refreshes == 1)
        list.startBulkImport(urls: [noKey])
        precondition(list.importedSerialsThisBatch["public"]?.hasPrivateKey == false)
        list.startBulkImport(urls: [p12])
        await tick()
        precondition(list.showPasswordPromptForImport)
        list.importPasswordInput = "bad"
        list.submitImportPassword()
        await tick()
        precondition(list.importNeedsCorrection && list.importPasswordInput.isEmpty && list.currentImportIndex == 0)
        list.importPasswordInput = "fixture"
        list.submitImportPassword()
        list.cancelImport()
        precondition(list.importSuccessCount == 1 && list.importFailedCount == 0 &&
                     list.importPasswordInput.isEmpty && list.lastUsedPassword.isEmpty)
        list.startBulkImport(urls: [p12, raw])
        await tick()
        precondition(list.showPasswordPromptForImport)
        list.cancelImport()
        list.cancelImport()
        precondition(list.importFailedCount == 1 && list.importSuccessCount == 1 && list.pendingImports.isEmpty)
        CertificateManager.shared.fail = true
        list.startBulkImport(urls: [raw, noKey])
        precondition(list.importSuccessCount == 0 && list.importFailedCount == 2)
        print("PASS for issuance retry, stale session rejection, 1000-file import, cancellation and save failures")
    }
    @MainActor static func tick() async {
        await withCheckedContinuation { (done: CheckedContinuation<Void, Never>) in
            DispatchQueue.main.async { done.resume() }
        }
    }
}
"""


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "RecoveryRegression.swift"
        source.write_text(fixture())
        binary = Path(tmp) / "check"
        subprocess.run(["swiftc", "-swift-version", "5", "-O", "-parse-as-library", str(source),
                        "-o", str(binary)], check=True)
        subprocess.run([str(binary)], check=True, timeout=30)
