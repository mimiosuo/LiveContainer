#!/usr/bin/env python3
"""Exercise the production renewal, commit and archive checks using synthetic data."""
from pathlib import Path
import subprocess
import tempfile


def part(text, begin, end):
    start = text.index(begin)
    return text[start:text.index(end, start + len(begin))] + "\n"


def fixture():
    store = Path("Dependencies/PatchedSideStore")
    core = store / "SideStore/Core"
    source = (core / "Anisette/AnisetteProvider.swift").read_text()
    renewal = source[source.index("struct AnisetteRenewal {"):]
    manager = (store / "Dependencies/SideSign/Sources/Anisette/AnisetteDataManager.swift").read_text()
    chain = (store / "AltStore/Core/Components/Keychain.swift").read_text()
    login = (store / "AltStore/Authentication/AuthenticationViewController.swift").read_text()
    handler = (store / "SideStore/Handlers/SignInFlowHandler.swift").read_text()
    operation = (core / "Operations/StandaloneOperations/SignInOperation.swift").read_text()
    config = (core / "Anisette/AnisetteConfigManager.swift").read_text()
    oda = (core / "Anisette/OnDeviceAnisetteManager.swift").read_text()
    assert "authVC.offersAnisetteRenewal = true" in handler
    assert "presentedAuthVC?.takeAnisetteRenewal()" in handler
    assert operation.count("await handler.takeAnisetteRenewal()") == 1
    assert operation.count("try await AuthManager.shared.signIn(") == 1
    assert operation.index("AnisetteRenewal.prepare()") < operation.index("try await AuthManager.shared.signIn(")
    assert operation.index("checkSignInActive(finishing: true)") < operation.index("renewal.commit()") < operation.index("AuthManager.shared.adsid = session.dsid")
    assert "makeRequestHeaders(forSavedBlob: existingBlob)" in source
    assert "makeRequestHeaders(forSavedBlob: existingAdiPbData)" in oda
    assert config.index("if let routing = config.customRoutingInfo") < config.index("AnisetteRenewal.savedRoute(")
    assert "fetchAnisetteDataWithFailover" not in renewal and "resolveDeviceIdentifier" not in renewal
    assert renewal.count("isolated.fetchAnisetteData(") == 1 and "debugLog(" not in renewal
    assert manager.index("try validatePackage(zipData") < manager.index("try fm.unzipArchive(at: tempZipURL")
    storage = Path(".github/test_archive_guards.py").read_text()
    return r"""
import Foundation
import CryptoKit

struct Button { var title = "Renewal On" }
final class Nav { var rightBarButtonItem: Button? = Button() }
final class Prompt {
    let navigationItem = Nav()
    var renewNextSignIn = false
""" + part(login, "func takeAnisetteRenewal()", "private func allowAnotherSubmission()") + r"""
}
""" + part(storage, "enum StoreError: Error", "final class TestKeychain") + r"""
final class Keychain {
    static let shared = Keychain()
    let keychain = Storage()
    private let setupLock = NSLock()
    var storedIdentifier: String? { try? keychain.getString("identifier") }
    var storedProvision: String? { try? keychain.getString("adiPb") }
""" + part(chain, "func replaceProvision(", '@KeychainItem(key: "deviceUDID")') + part(
        chain, "enum CertificateStorageError:", "func readSigningArchive(") + r"""
}
enum AnisetteError: Error { case downloadFailed(String) }
struct Integrity {
""" + part(manager, "private func validatePackage(", "\n}") + r"""
    func run() throws {
        let data = Data("offline".utf8)
        let digest = computeSHA256(data: data)
        for expected in [nil, digest, digest.uppercased(), " " + digest + "\n"] as [String?] {
            try validatePackage(data, expected: expected)
        }
        for bad in ["", "  ", String(repeating: "1", count: 64), "private-marker", digest + "a"] {
            do { try validatePackage(data, expected: bad); fatalError() }
            catch AnisetteError.downloadFailed(let message) { precondition(!message.contains("private-marker")) }
        }
        print("PASS for 9 on-device package integrity checks")
    }
}

struct AnisetteRequestHeaders: Equatable {
    var serial = "test"
    var routingInfo: String?
}
struct ALTAnisetteData: Equatable {
    let routingInfo: String
    var deviceID = "device", localUserID = "user", serialNumber = "serial"
    var clientInfo = "client", userAgent = "agent", generation = 0
}
final class AnisetteConfigManager {
    static let shared = AnisetteConfigManager()
    var anisetteIdentifier: String? { Keychain.shared.storedIdentifier }
    var anisetteAdiBlob: String? { Keychain.shared.storedProvision }
    var headers = AnisetteRequestHeaders()
    func makeRequestHeaders() async -> AnisetteRequestHeaders { headers }
}
let endpoint = "https://example.invalid"
final class AnisetteServersManager {
    static let shared = AnisetteServersManager()
    var active = [endpoint]
    func getActiveServerURLs() async -> [String] { active }
}
final class OnDeviceAnisetteManager {
    static let shared = OnDeviceAnisetteManager()
    var librariesDirectory: URL? = URL(fileURLWithPath: "/unused")
}
extension UserDefaults {
    var menuAnisetteURL: String { endpoint }
    var useOnDeviceAnisette: Bool { SideSign.local }
}
enum SideSign {
    enum Constants { enum Anisette { static let remoteCacheDuration: TimeInterval = 30 } }
    static var local = false
    enum AnisetteMode: Equatable { case remote(server: URL), localODA(libsDir: URL) }
    final class AnisetteDataManager {
        static let shared = AnisetteDataManager(baseDirectory: nil)
        static var calls = 0
        static var refreshes = 0
        static var changedDevice = false
        static var invalid = false
        static var changed = false
        static var lastDirectory: URL?
        var clears = 0
        let dir: URL?
        init(baseDirectory: URL?) { dir = baseDirectory }
        static func validateLibrariesExist(at: URL) -> Bool { true }
        func clearCache() { clears += 1 }
        func fetchAnisetteData(mode: AnisetteMode, identifier: UUID, existingAdiBlob: Data?,
                               headers: AnisetteRequestHeaders) async throws -> (data: ALTAnisetteData, newAdiBlob: Data?) {
            Self.calls += 1
            precondition(dir != nil && FileManager.default.fileExists(atPath: dir!.path))
            Self.lastDirectory = dir
            precondition(identifier == savedID && headers.serial == "test")
            switch mode {
            case .localODA: precondition(SideSign.local)
            case .remote(let url): precondition(!SideSign.local && url.absoluteString == endpoint)
            }
            if let existingAdiBlob {
                precondition(existingAdiBlob == Data([4,5,6]) && headers.routingInfo == "123")
                Self.refreshes += 1
                var refreshed = ALTAnisetteData(routingInfo: "123", generation: 1)
                if Self.changedDevice { refreshed.deviceID = "unrelated" }
                return (refreshed, nil)
            }
            if Self.changed { AnisetteConfigManager.shared.headers.serial = "changed" }
            return (ALTAnisetteData(routingInfo: "123"), Self.invalid ? nil : Data([4,5,6]))
        }
    }
}
let savedID = UUID()
""" + renewal + r"""
@main struct Regression {
    static func main() async throws {
        try Integrity().run()
        let prompt = Prompt()
        precondition(!prompt.takeAnisetteRenewal())
        prompt.renewNextSignIn = true
        precondition(prompt.takeAnisetteRenewal() && !prompt.takeAnisetteRenewal())
        precondition(prompt.navigationItem.rightBarButtonItem?.title == "Renew Anisette")
        typealias Trial = AnisetteRenewal
        typealias Fake = SideSign.AnisetteDataManager
        var bytes = savedID.uuid
        let raw = withUnsafeBytes(of: &bytes) { Data($0) }
        precondition(Trial.Snapshot.deviceID(raw.base64EncodedString()) == savedID)
        precondition(Trial.Snapshot.deviceID(savedID.uuidString) == savedID)
        precondition(Trial.Snapshot.deviceID("broken") == nil)
        let vault = Keychain.shared.keychain
        let old = Data([1,2,3])
        let new = Data([4,5,6])
        do { _ = try await Trial.prepare(); fatalError() } catch Trial.Failure.missing {}
        let original = ["identifier": Data(savedID.uuidString.utf8), "adiPb": Data(old.base64EncodedString().utf8),
                        "adiRouteV1": Data("previous".utf8), "signingCertificate": Data([8])]
        vault.values = original
        AnisetteServersManager.shared.active = []
        do { _ = try await Trial.prepare(); fatalError() } catch Trial.Failure.provider {}
        AnisetteServersManager.shared.active = [endpoint]
        precondition(Fake.calls == 0)
        Fake.invalid = true
        do { _ = try await Trial.prepare(); fatalError() } catch Trial.Failure.preparation {}
        Fake.invalid = false
        Fake.changed = true
        do { _ = try await Trial.prepare(); fatalError() } catch Trial.Failure.changed {}
        Fake.changed = false
        AnisetteConfigManager.shared.headers.serial = "test"
        let staged = try await Trial.prepare()
        precondition(!FileManager.default.fileExists(atPath: Fake.lastDirectory!.path))
        precondition(Fake.calls == 3 && vault.writes == 0 && vault.values == original)
        // Dropping a failed sign-in has no storage side effects. Cancellation before commit is safe.
        let cancelled = Task {
            withUnsafeCurrentTask { $0?.cancel() }
            try await staged.commit()
        }
        do { try await cancelled.value; fatalError() } catch is CancellationError {}
        SideSign.local = true
        do { try await staged.commit(); fatalError() } catch Trial.Failure.changed {}
        let local = try await Trial.prepare()
        precondition(Fake.calls == 4 && vault.writes == 0)
        let current = try await local.resumeAfterCode(local.data)
        precondition(current == local.data && Fake.refreshes == 0)
        let later = ProcessInfo.processInfo.systemUptime + 60
        let fresh = try await local.resumeAfterCode(current, now: later)
        precondition(fresh.generation == 1 && Fake.refreshes == 1 && vault.writes == 0)
        Fake.changedDevice = true
        do { _ = try await local.resumeAfterCode(current, now: later); fatalError() }
        catch Trial.Failure.changed {}
        Fake.changedDevice = false
        precondition(vault.values == original)
        print("PASS for post-code freshness, pending setup reuse and profile changes")
        vault.values["adiPb"] = Data(Data([9]).base64EncodedString().utf8)
        do { try await local.commit(); fatalError() } catch Trial.Failure.changed {}
        vault.values = original
        for key in ["adiRouteV1", "adiPb"] {
            vault.ignoreWrite = key
            do { try await local.commit(); fatalError() } catch Trial.Failure.storage {}
            precondition(vault.values == original)
            vault.ignoreWrite = nil
            vault.failWrite = key
            do { try await local.commit(); fatalError() } catch Trial.Failure.storage {}
            precondition(vault.values == original)
            vault.failWrite = nil
        }
        try await local.commit()
        precondition(Keychain.shared.storedProvision == new.base64EncodedString())
        precondition(vault.values["identifier"] == original["identifier"])
        precondition(vault.values["signingCertificate"] == original["signingCertificate"])
        precondition(Fake.shared.clears == 1)
        let record = try vault.getString("adiRouteV1")!
        precondition(Trial.savedRoute(record, for: new) == "123" && Trial.savedRoute(record, for: old) == nil)
        for value in ["", "1:2", "0\r\n", "a", String(repeating: "7", count: 21)] {
            precondition(Trial.routeRecord(value, for: new) == nil)
        }
        do { try await local.commit(); fatalError() } catch Trial.Failure.changed {}
        print("PASS for one-use renewal, same device and provider, cancellation, stale settings, rollback and route binding")
    }
}
"""


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "RenewalRegression.swift"
        source.write_text(fixture())
        binary = Path(tmp) / "check"
        subprocess.run(["swiftc", "-swift-version", "5", "-O", "-parse-as-library", str(source),
                        "-o", str(binary)], check=True)
        subprocess.run([str(binary)], check=True, timeout=15)
