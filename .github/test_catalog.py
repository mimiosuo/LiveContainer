#!/usr/bin/env python3
"""Exercise the actual catalog actor with temporary files and a local transport double."""
from pathlib import Path
import subprocess
import tempfile


def fixture():
    root = Path("Dependencies/PatchedSideStore")
    code = (root / "SideStore/Core/Anisette/AnisetteServersManager.swift").read_text(encoding="utf-8")
    view = (root / "AltStore/Settings/AnisetteServerList.swift").read_text(encoding="utf-8")
    server = view[view.index("struct Server: Codable"):view.index("\n}", view.index("struct Server: Codable")) + 2]
    code = code.replace("URLSession.shared.data(for: request)", "network.respond(to: request)")
    code = code.replace("UserDefaults.standard", "testDefaults")
    code = code.replace("FileManager.default.documentsDirectory", "directory")
    code = code.replace("FileManager.default.applicationSupportDirectory", "directory")
    if "URLSession" in code or "UserDefaults.standard" in code or code.count("network.respond") != 2:
        raise ValueError("review catalog isolation before testing")
    if ".isPublicInternetAvailable()" in view:
        raise ValueError("do not send a second probe after a catalog failure")
    return r"""
import Foundation

let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
let suite = "catalog-test-" + UUID().uuidString
let testDefaults = UserDefaults(suiteName: suite)!
extension UserDefaults {
    var menuAnisetteList: String {
        get { string(forKey: "list") ?? "" }
        set { set(newValue, forKey: "list") }
    }
    var menuAnisetteURL: String {
        get { string(forKey: "chosen") ?? "" }
        set { set(newValue, forKey: "chosen") }
    }
}
enum AppConstants {
    enum Anisette {
        enum Servers {
            static let defaultSource = "https://catalog.invalid/list"
            static let connectivityCheckURL = URL(string: defaultSource)!
        }
    }
}
func debugLog(_ message: String) {}
struct AnisetteServerData: Codable { let servers: [Server] }
actor Network {
    private var bytes = Data()
    private var status = 200
    private var paused = false
    private var waiter: CheckedContinuation<Void, Never>?
    private(set) var calls = 0
    var waiting: Bool { waiter != nil }
    func prepare(_ data: Data, status: Int = 200, paused: Bool = false) {
        bytes = data
        self.status = status
        self.paused = paused
    }
    func resume() {
        let w = waiter
        waiter = nil
        w?.resume()
    }
    func respond(to request: URLRequest) async throws -> (Data, URLResponse) {
        calls += 1
        if paused { await withCheckedContinuation { waiter = $0 } }
        return (bytes, HTTPURLResponse(url: request.url!, statusCode: status,
                                      httpVersion: nil, headerFields: nil)!)
    }
}
let network = Network()
""" + server + "\n" + code + r"""
@main struct Regression {
    static func main() async throws {
        let fm = FileManager.default
        try fm.createDirectory(at: directory, withIntermediateDirectories: false)
        defer {
            try? fm.removeItem(at: directory)
            testDefaults.removePersistentDomain(forName: suite)
        }
        let primary = directory.appendingPathComponent("anisette-servers.json")
        let support = directory.appendingPathComponent("SideStore")
        try fm.createDirectory(at: support, withIntermediateDirectories: false)
        let mirror = support.appendingPathComponent("anisette-servers-backup.json")
        let a = "https://a.invalid"
        let b = "https://b.invalid"
        let c = "https://c.invalid"
        let local = [AnisetteServerItem(name: "B", address: b, isHidden: true),
                     AnisetteServerItem(name: "A", address: a)]
        try Data("damaged".utf8).write(to: primary)
        try JSONEncoder().encode(local).write(to: mirror)
        let manager = AnisetteServersManager.shared
        let restored = await manager.loadLocalServers()
        precondition(restored == local)
        let original = try Data(contentsOf: primary)
        precondition(original == Data("damaged".utf8))
        let remote = [Server(name: "First", address: a), Server(name: "Second", address: b),
                      Server(name: "Duplicate", address: b), Server(name: "Third", address: c)]
        let valid = try JSONEncoder().encode(AnisetteServerData(servers: remote))
        await network.prepare(valid)
        let result = try await manager.syncWithRemote()
        precondition(result.map(\.address) == [b, a, c] && result[0].isHidden && result[0].name == "Second")
        let active = await manager.getActiveServerURLs()
        precondition(active == [a, c])
        _ = try await manager.syncWithRemote()
        let count = await network.calls
        precondition(count == 1)
        let saved = try Data(contentsOf: primary)
        for text in ["{}", "[]", "{\"error\":\"gateway\"}", "{\"servers\":[]}", "<html>",
                     "[{\"name\":\"bad\",\"address\":\"file:///tmp\"}]"] {
            await network.prepare(Data(text.utf8))
            do { _ = try await manager.syncWithRemote(forceRemote: true); fatalError() } catch {}
            let current = await manager.loadLocalServers()
            let persisted = try Data(contentsOf: primary)
            precondition(current == result && persisted == saved)
        }
        await network.prepare(valid, status: 503)
        do { _ = try await manager.syncWithRemote(forceRemote: true); fatalError() }
        catch { precondition((error as NSError).code == 503) }
        await network.prepare(valid, paused: true)
        let pending = Task { try await manager.syncWithRemote(forceRemote: true) }
        while !(await network.waiting) { await Task.yield() }
        let offline = try JSONEncoder().encode([Server(name: "Local", address: c)])
        let imported = try await manager.importFromData(data: offline, filename: "local.json")
        await network.resume()
        do { _ = try await pending.value; fatalError() } catch is CancellationError {}
        let calls = await network.calls
        let after = try await manager.syncWithRemote(forceRemote: true)
        let endCalls = await network.calls
        precondition(after == imported && calls == endCalls)
        do { _ = try await manager.importFromData(data: Data("{}".utf8), filename: "bad.json"); fatalError() }
        catch {}
        let reset = try await manager.resetToOriginalState()
        precondition(reset == imported)
        precondition(!ServerCatalogPolicy.due(now: 999, last: 100, success: false))
        precondition(ServerCatalogPolicy.due(now: 1000, last: 100, success: false))
        precondition(!ServerCatalogPolicy.due(now: 1000, last: 100, success: true))
        precondition(ServerCatalogPolicy.due(now: 86500, last: 100, success: true))
        precondition(ServerCatalogPolicy.due(now: 10, last: 100, success: true))
        print("PASS for cache recovery, hidden servers, failures, duplicate fetches, offline races and backoff")
    }
}
"""


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "Catalog.swift"
        source.write_text(fixture(), encoding="utf-8")
        binary = Path(tmp) / "checks"
        subprocess.run(["swiftc", "-swift-version", "5", "-parse-as-library", str(source),
                        "-o", str(binary)], check=True)
        subprocess.run([str(binary)], check=True, timeout=25)
