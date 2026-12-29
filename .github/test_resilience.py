#!/usr/bin/env python3
"""Run the production date, diagnostic and refresh paths with isolated doubles."""
from pathlib import Path
import subprocess
import tempfile


def excerpt(file, start, end):
    source = file.read_text(encoding="utf-8")
    index = source.index(start)
    return source[index:source.index(end, index)]


def fixture():
    root = Path("Dependencies/PatchedSideStore")
    dates = excerpt(root / "AltStore/Core/Extensions/Date+RelativeDate.swift",
                    "func sideStoreHasExpired", "static let shortDateFormatter")
    status = excerpt(root / "SideStore/Views/Settings/TechyThings/HealthCheck/HealthCheckViewModel.swift",
                     "typealias CoreRequirementStatuses", "    var pairingSummary:")
    refresh = excerpt(root / "SideStore/Core/Operations/StandaloneOperations/BackgroundRefreshAppsOperation.swift",
                      "private func refresh(_ apps:", "private func startListeningForRunningApps")
    intent = excerpt(root / "AltStore/Intents/App Intents/RefreshAllAppsIntent.swift",
                     "try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<Void, Error>)",
                     "\n    }\n}")
    return r"""
import Foundation

extension Date {
""" + dates + r"""
}
enum Mode { case localVPN, remoteServer }
enum MinimuxerError: Error {
    case noConnection, pairingNotLoaded, noVPN, invalidVPN, noDevice, notReachable
    case invalidPairing, muxerNotListening, notStarted
}
struct HealthCheckMetrics {
    var connectionMode = Mode.localVPN
    var wifi = true, cellularEnabled = false, utun = true, ipsec = false, isRpPairing = true
    var readyResult: Result<Bool, MinimuxerError> = .success(true)
    var ddi: Bool?
}
struct Health {
""" + status + r"""
    func test() {
        var m = HealthCheckMetrics()
        let ok = computeStatuses(m)
        precondition(ok.pairingSat == true && ok.ddiSat == nil && ok.ipsecSat == nil)
        m.readyResult = .failure(.notStarted)
        let stopped = computeStatuses(m)
        precondition(stopped.netSat == true && stopped.vpnSat == true && stopped.pairingSat == nil)
        m.readyResult = .failure(.pairingNotLoaded)
        precondition(computeStatuses(m).pairingSat == false)
        m.readyResult = .failure(.invalidVPN)
        let tunnel = computeStatuses(m)
        precondition(tunnel.vpnSat == false && tunnel.pairingSat == nil)
        m.readyResult = .failure(.invalidPairing)
        precondition(computeStatuses(m).pairingSat == false)
        m.connectionMode = .remoteServer
        m.readyResult = .failure(.notReachable)
        let remote = computeStatuses(m)
        precondition(remote.pingSat == false && remote.vpnSat == nil)
        m.wifi = false
        m.cellularEnabled = true
        m.readyResult = .success(true)
        m.ddi = false
        let mobile = computeStatuses(m)
        precondition(mobile.netSat == true && mobile.pairingSat == true && mobile.ddiSat == false)
        m.readyResult = .success(false)
        precondition(computeStatuses(m).pairingSat == nil)
    }
}
enum OperationError: Error { case noInstalledApps, startup, failed }
struct InstalledApp { let bundleIdentifier = "app" }
typealias Results = [String: Result<InstalledApp, Error>]
enum StoreApp { static let altstoreAppID = "store" }
struct DatabaseManager {
    static let shared = DatabaseManager()
    var persistentContainer: Self { self }
    func newBackgroundContext() -> Int { 1 }
}
final class RefreshGroup {
    var beginInstallationHandler: ((InstalledApp) -> Void)?
    var completionHandler: ((Results) -> Void)?
    var context: Self { self }
    var error: Error?
    var results = Results()
    init(dbContext: Int) {}
}
final class AppManager {
    static let shared = AppManager()
    var failure: OperationError?
    weak var lastGroup: RefreshGroup?
    func refresh(_ apps: [InstalledApp], presentingViewController: Int?, group: RefreshGroup) {
        precondition(group.beginInstallationHandler != nil && group.completionHandler != nil)
        lastGroup = group
        group.completionHandler?(["app": .success(InstalledApp())])
    }
    func backgroundRefresh(_ apps: [InstalledApp], presentsNotifications: Bool,
                           completionHandler: @escaping (Result<Results, Error>) -> Void) throws -> BackgroundRefreshAppsOperation {
        switch failure {
        case .startup: throw OperationError.startup
        case .failed: completionHandler(.success(["app": .failure(OperationError.failed)]))
        case .noInstalledApps: completionHandler(.failure(OperationError.noInstalledApps))
        case nil: completionHandler(.success(["app": .success(InstalledApp())]))
        }
        return BackgroundRefreshAppsOperation()
    }
}
final class BackgroundRefreshAppsOperation {
    let progress = Progress(totalUnitCount: 1)
    var ignoresServerNotFoundError = true
    func setProgress(_ value: Int) {}
    func scheduleFinishedRefreshingNotification(for result: Result<Results, Error>) {}
""" + refresh + r"""
    func test() async throws {
        let results = try await refresh([InstalledApp()])
        precondition(results.count == 1)
    }
}
actor OperationActor {
    func set(_ operation: BackgroundRefreshAppsOperation) {}
}
struct Intent {
    let operationActor = OperationActor()
    let progress = Progress(totalUnitCount: 1)
    let presentsNotifications = false
    func run() async throws {
        let installedApps = [InstalledApp()]
""" + intent + r"""
    }
}
@main struct Regression {
    static func main() async throws {
        let now = Date(timeIntervalSinceReferenceDate: 100)
        precondition(now.sideStoreHasExpired(at: now))
        precondition(now.addingTimeInterval(-0.1).sideStoreHasExpired(at: now))
        precondition(!now.addingTimeInterval(0.1).sideStoreHasExpired(at: now))
        Health().test()
        try await BackgroundRefreshAppsOperation().test()
        precondition(AppManager.shared.lastGroup == nil)
        try await Intent().run()
        AppManager.shared.failure = .startup
        do { try await Intent().run(); fatalError() } catch OperationError.startup {}
        AppManager.shared.failure = .failed
        do { try await Intent().run(); fatalError() } catch OperationError.failed {}
        AppManager.shared.failure = .noInstalledApps
        try await Intent().run()
        print("PASS for date boundaries, connectivity states, immediate callbacks and refresh failures")
    }
}
"""


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "Resilience.swift"
        source.write_text(fixture(), encoding="utf-8")
        binary = Path(tmp) / "checks"
        subprocess.run(["swiftc", "-swift-version", "5", "-parse-as-library", str(source),
                        "-o", str(binary)], check=True)
        subprocess.run([str(binary)], check=True, timeout=25)
