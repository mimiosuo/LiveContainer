#!/usr/bin/env python3
"""Exercise the patched Swift paths offline, using in-memory dependencies."""
from pathlib import Path
import subprocess
import tempfile


def excerpt(path, first, after):
    source = path.read_text(encoding="utf-8")
    start = source.index(first)
    return source[start:source.index(after, start)]


def fixture():
    store = Path("Dependencies/PatchedSideStore")
    ops = store / "SideStore/Core/Operations"
    sign = store / "Dependencies/SideSign/Sources"
    batch = excerpt(ops / "OperationContexts.swift",
                    "struct PendingProfileBatch {", "final class SharedPipelineContext")
    inject = excerpt(ops / "StandaloneOperations/InjectBatchProfilesOperation.swift",
                     "let dbContext = self.context.dbBackgroundContext", 'debugLog("[InjectBatchProfilesOperation] Batch')
    duplicate = excerpt(store / "SideStore/Views/Settings/Advanced/Certificates/CertificatesViewModel.swift",
                        "private func isDuplicate(cert: ALTCertificate,", "private func isDuplicate(cert: ALTX509Certificate,")
    decoder = excerpt(sign / "Anisette/RemoteAnisetteDataProvider.swift",
                      "private static func decodeHeaders(", "public func startProvision(")
    status = excerpt(sign / "DeveloperPortal/Authentication.swift",
                     "public enum InteractiveSession {", "public extension DeveloperPortal {")
    return r"""
import Foundation

typealias CertificateStatus = Int
typealias NSManagedObjectID = Int
enum OperationError: Error { case invalidParameters(String), installFailed, saveFailed }
struct ALTProvisioningProfile {
    let data: Data
    init(_ n: UInt8) { data = Data([n]) }
}
class Entry {
    var bundleIdentifier = "original.widget"
    var resignedBundleIdentifier = "signed.widget"
    var installed: Data?
    func update(provisioningProfile: ALTProvisioningProfile) { installed = provisioningProfile.data }
}
final class InstalledApp: Entry {
    let objectID: Int
    var isDeleted = false
    var certificateStatus: Int?
    var appExtensions = [Entry()]
    init(_ id: Int) { objectID = id; super.init(); bundleIdentifier = "original" }
}
struct InstallAppOperationContext {
    let bundleIdentifier: String
    let installedApp: InstalledApp?
    let targetAppBundle: InstalledApp?
    var provisioningProfiles: [String: ALTProvisioningProfile]?
    let targetBundleIdentifier = "custom"
    let targetCertStatus: Int? = 42
    var useMainProfile = false
}
final class NSManagedObjectContext {
    var apps = [Int: InstalledApp]()
    var saves = 0
    var failSave = false
    let hasChanges = true
    func existingObject(with id: Int) throws -> Any {
        guard let app = apps[id] else { throw OperationError.invalidParameters("unknown object") }
        return app
    }
    func perform<T>(_ f: () throws -> T) async rethrows -> T { try f() }
    func save() throws { if failSave { throw OperationError.saveFailed }; saves += 1 }
    func refresh(_ item: Entry, mergeChanges: Bool) { item.installed = nil }
}
""" + batch + r"""
enum StoreApp { static let altstoreAppID = "store" }
final class CellularRefreshManager {
    static let shared = CellularRefreshManager()
    var enabled = true
    func turnOffDataIfNeeded() async { precondition(enabled); enabled = false }
    func turnOnDataIfNeeded() async { precondition(!enabled); enabled = true }
}
enum WidgetDataManager {
    static var publishes = 0
    static func publishCurrentInstalledApps(in db: NSManagedObjectContext) async {
        precondition(CellularRefreshManager.shared.enabled); publishes += 1
    }
}
final class AppManager {
    static let shared = AppManager()
    var warnings = 0
    func scheduleExpirationWarning(for app: InstalledApp, in db: NSManagedObjectContext) async { warnings += 1 }
}
final class Injector {
    struct Context { let dbBackgroundContext = NSManagedObjectContext() }
    let context = Context()
    var batches = [PendingProfileBatch]()
    var onAppCompleted: ((String, InstalledApp) -> Void)?
    func installProvisioningProfiles(_ data: Data) async throws {
        if data == Data([99]) { throw OperationError.installFailed }
    }
    func run() async throws {
""" + inject + r"""
    }
}
struct ALTCertificate { let serialNumber: String }
struct CertificateList {
    let certificates = [ALTCertificate(serialNumber: "existing")]
    let key: Bool
    func hasPrivateKey(for cert: ALTCertificate) -> Bool { key }
""" + duplicate + r"""
    func test() {
        let cert = certificates[0]
        precondition(isDuplicate(cert: cert, importedSerials: [:]) == key)
        precondition(isDuplicate(cert: cert, importedSerials: ["existing": (false, "public")]) == key)
        precondition(isDuplicate(cert: cert, importedSerials: ["existing": (true, "full")]))
    }
}
enum AnisetteError: Error {
    case badServerResponse(statusCode: Int, payload: String)
    case invalidAnisetteData
}
struct AnisetteDataResponse { let from: [String: String] }
enum ServerError: Error { case underlyingError(code: Int, message: String) }
enum Constants {
    enum URLs { static let grandSlamAuth = URL(string: "https://example.invalid/login")! }
}
public struct AnisetteData: Sendable {}
""" + status + r"""
enum Network {
""" + decoder + r"""
    static func check(_ code: Int) async throws {
        let response = HTTPURLResponse(url: Constants.URLs.grandSlamAuth, statusCode: code,
                                       httpVersion: nil, headerFields: nil)!
        _ = try await SignInTransport.perform(operation: "init", afterCode: false) {
            (Data(), response)
        }
    }
    static func test() async throws {
        for code in [429, 502, 503] {
            do { try await check(code); fatalError() }
            catch ServerError.underlyingError(let actual, _) { precondition(actual == code) }
            do { _ = try decodeHeaders(Data("secret".utf8), status: code); fatalError() }
            catch AnisetteError.badServerResponse(let actual, let body) {
                precondition(code == actual && !body.contains("secret"))
            }
        }
        try await check(200)
        do { _ = try decodeHeaders(Data("<html>".utf8), status: 200); fatalError() }
        catch AnisetteError.invalidAnisetteData {}
        let valid = try decodeHeaders(Data("{\"x\":\"ok\"}".utf8), status: 200)
        precondition(valid.from["x"] == "ok")
    }
}
@main struct Regression {
    static func main() async throws {
        try await Network.test()
        CertificateList(key: false).test()
        CertificateList(key: true).test()
        let main = ALTProvisioningProfile(7), widget = ALTProvisioningProfile(5)
        let a = InstalledApp(1), b = InstalledApp(2)
        var source = InstallAppOperationContext(bundleIdentifier: "store", installedApp: a,
            targetAppBundle: a, provisioningProfiles: ["custom.widget": widget, "custom": main])
        let first = try PendingProfileBatch(context: source)
        precondition(first.installationData == [main.data, widget.data])
        source.provisioningProfiles = ["custom.widget": widget]
        do { _ = try PendingProfileBatch(context: source); fatalError() }
        catch OperationError.invalidParameters(_) {}
        source.provisioningProfiles = ["custom": main, "custom.widget": main]
        let dedup = try PendingProfileBatch(context: source)
        precondition(dedup.installationData == [main.data])
        var second = InstallAppOperationContext(bundleIdentifier: "other", installedApp: b,
            targetAppBundle: b, provisioningProfiles: ["custom": main, "custom.widget": ALTProvisioningProfile(99)])
        let injector = Injector()
        let db = injector.context.dbBackgroundContext
        db.apps = [1: a, 2: b]
        var finished = [String]()
        injector.onAppCompleted = { id, _ in finished.append(id) }
        injector.batches = [first, try PendingProfileBatch(context: second)]
        do { try await injector.run(); fatalError() } catch OperationError.installFailed {}
        precondition(finished == ["store"] && db.saves == 1 && WidgetDataManager.publishes == 1)
        precondition(a.installed == main.data && a.appExtensions[0].installed == widget.data)
        precondition(a.certificateStatus == 42 && b.installed == nil && AppManager.shared.warnings == 1)
        precondition(CellularRefreshManager.shared.enabled)
        second.useMainProfile = true
        second.provisioningProfiles = ["custom": main]
        injector.batches = [try PendingProfileBatch(context: second)]
        db.failSave = true
        do { try await injector.run(); fatalError() } catch OperationError.saveFailed {}
        precondition(CellularRefreshManager.shared.enabled && b.installed == nil && finished == ["store"])
        db.failSave = false
        try await injector.run()
        precondition(finished == ["store", "other"] && WidgetDataManager.publishes == 2)
        precondition(b.appExtensions[0].installed == main.data && CellularRefreshManager.shared.enabled)
        a.isDeleted = true
        do { _ = try first.updateRecord(in: db); fatalError() } catch OperationError.invalidParameters(_) {}
        print("PASS for profile selection, partial refresh, restoration, certificate imports and server errors")
    }
}
"""


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "Regression.swift"
        source.write_text(fixture(), encoding="utf-8")
        binary = Path(tmp) / "regression"
        subprocess.run(["swiftc", "-swift-version", "5", "-parse-as-library", str(source),
                        "-o", str(binary)], check=True)
        subprocess.run([str(binary)], check=True, timeout=30)
