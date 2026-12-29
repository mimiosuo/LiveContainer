//
//  SideStore.swift
//  SideStoreSupport
//
//  Created by s s on 2025/7/20.
//

import Foundation
import AppIntents
import UserNotifications

@available(iOS 17.0, *)
func performIntentRefresh(identifier: String, mangledTypeName: String, intentProgress: Progress) async throws {
    intentProgress.totalUnitCount = 100
    if UserDefaults.isSideStore() {
        try await SideStoreIntentCaller.shared.callRefreshIntent(mangledTypeName: mangledTypeName)
    } else {
        try await RefreshHandler.shared.startRefresh(identifier: identifier, mangledName: mangledTypeName,
                                                     intentProgress: intentProgress)
    }
}

@available(iOS 17.0, *)
public struct RefreshAllAppsWidgetIntent: AppIntent, ProgressReportingIntent
{
    public static var title: LocalizedStringResource { "Refresh Apps via Widget" }
    public static var isDiscoverable: Bool { false } // Don't show in Shortcuts or Spotlight.
    
    public init() {}
    
    public func perform() async throws -> some IntentResult
    {
        try await performIntentRefresh(identifier: "RefreshAllAppsWidgetIntent", mangledTypeName: "9SideStore26RefreshAllAppsWidgetIntentV", intentProgress: progress)
        return .result()
    }
}

@available(iOS 17.0, *)
public struct RefreshAllAppsIntent: AppIntent, CustomIntentMigratedAppIntent, PredictableIntent, ProgressReportingIntent, ForegroundContinuableIntent
{
    public static let intentClassName = "RefreshAllIntent"
    
    public static var title: LocalizedStringResource = "Refresh All Apps"
    public static var description = IntentDescription("Refreshes your sideloaded apps to prevent them from expiring.")
    
    public init() {}
    
    public static var parameterSummary: some ParameterSummary {
        Summary("Refresh All Apps")
    }
    
    public static var predictionConfiguration: some IntentPredictionConfiguration {
        IntentPrediction {
            DisplayRepresentation(
                title: "Refresh All Apps",
                subtitle: ""
            )
        }
    }
    
    public func perform() async throws -> some IntentResult & ProvidesDialog
    {
        try await performIntentRefresh(identifier: "RefreshAllIntent", mangledTypeName: "9SideStore20RefreshAllAppsIntentV", intentProgress: progress)
        return .result(dialog: "All apps have been refreshed.")
    }
    
}


class RefreshHandler: NSObject, RefreshServer {
    static let shared = RefreshHandler()

    // XPC and extension callbacks arrive on different queues. Keep state on
    // the main queue and clear each continuation before delivering its result.
    private var completion: CheckedContinuation<Void, Error>?
    private var launchContinuation: CheckedContinuation<Void, Error>?
    private var progress: Progress?
    private var listener: NSXPCListener?
    private var sideStorePid: Int32 = 0
    private var client: RefreshClient?
    private var ext: NSExtension?
    private var didLaunch = false

    private func failure(_ message: String) -> NSError {
        NSError(domain: "SideStore", code: 1, userInfo: [NSLocalizedDescriptionKey: message])
    }

    @MainActor
    private func interrupt(_ message: String) {
        let launch = launchContinuation
        let refresh = completion
        launchContinuation = nil
        completion = nil
        client = nil
        sideStorePid = 0
        didLaunch = false
        ext = nil
        launch?.resume(throwing: failure(message))
        refresh?.resume(throwing: failure(message))
    }

    @MainActor
    func startRefresh(identifier: String, mangledName: String, intentProgress: Progress) async throws {
        if progress != nil {
            if completion != nil && (sideStorePid <= 0 || getpgid(sideStorePid) <= 0) {
                interrupt("Built-in SideStore quit unexpectedly")
            }
            throw failure("Another refresh task is in progress.")
        }
        progress = intentProgress
        defer { progress = nil }
        try Task.checkCancellation()

        if listener == nil { listener = startAnonymousListener(self) }
        guard let listener else { throw failure("Unable to start the SideStore refresh listener.") }

        if sideStorePid <= 0 || getpgid(sideStorePid) <= 0 {
            guard let home = getenv("LC_HOME_PATH") else { throw failure("LiveContainer home is unavailable.") }
            let sideStoreHomeURL = URL(fileURLWithPath: String(cString: home)).appendingPathComponent("Documents/SideStore")
            guard let bookmarkData = bookmarkForURL(sideStoreHomeURL) else {
                throw failure("Unable to access the built-in SideStore folder.")
            }

            // start LiveProcess
            let extensionItem = NSExtensionItem()
            extensionItem.userInfo = [
                "selected": "builtinSideStore",
                "bookmarks": [bookmarkData],
                "endpoint": listener.endpoint
            ]

            guard let liveProcessURL = UserDefaults.lcMainBundle().builtInPlugInsURL?.appendingPathComponent("LiveProcess.appex"),
                  let liveProcessBundle = Bundle(url: liveProcessURL)
            else {
                NSLog("Unable to locate LiveProcess bundle")
                throw NSError(domain: "SideStore", code: 1, userInfo: [NSLocalizedDescriptionKey: "Unable to locate LiveProcess bundle. To use the Refresh All Apps shortcut, reinstall LiveContainer+SideStore with LiveProcess installed. If you use SideStore, choose \"Keep App Extensions (Use Main Profile)\". If you use PlumeImpactor, choose \"Only Register Main Bundle\". For other sideloaders, select keep all extensions, i.e. DO NOT Remove any extension."])
            }
            
            var ext : NSExtension?
            do {
                ext = try NSExtension(identifier: liveProcessBundle.bundleIdentifier)
            } catch {
                NSLog("Failed to start extension \(error)")
                throw NSError(domain: "SideStore", code: 1, userInfo: [NSLocalizedDescriptionKey: "Failed to start extension \(error). To use the Refresh All Apps shortcut, reinstall LiveContainer+SideStore with LiveProcess installed. If you use SideStore, choose \"Keep App Extensions (Use Main Profile)\". If you use Impactor, choose \"Only Register Main Bundle\". For other sideloaders, select keep all extensions, i.e. DO NOT Remove any extension."])
            }
            guard let ext else { throw failure("Unable to start LiveProcess.") }
            self.ext = ext
            didLaunch = false
            client = nil

            ext.setRequestInterruptionBlock { [weak self, weak ext] _ in
                DispatchQueue.main.async {
                    guard let self, let ext, self.ext === ext else { return }
                    self.interrupt("Built-in SideStore quit unexpectedly")
                }
            }

            ext.setRequestCancellationBlock { [weak self, weak ext] _, _ in
                DispatchQueue.main.async {
                    guard let self, let ext, self.ext === ext else { return }
                    self.interrupt("LiveProcess cancelled the SideStore refresh.")
                }
            }

            let uuid = await ext.beginRequest(withInputItems: [extensionItem])
            guard self.ext === ext else { throw failure("Built-in SideStore quit during launch.") }
            sideStorePid = ext.pid(forRequestIdentifier: uuid)

            // finishedLaunching may have run while beginRequest was suspended.
            if !didLaunch {
                try await withCheckedThrowingContinuation { (waiter: CheckedContinuation<Void, Error>) in
                    self.launchContinuation = waiter
                    DispatchQueue.main.asyncAfter(deadline: .now() + 300) { [weak self, weak ext] in
                        guard let self, let ext, self.ext === ext, self.launchContinuation != nil else { return }
                        self.interrupt("Built-in SideStore timed out during launch.")
                        ext._kill(9)
                    }
                }
            }
        }

        try Task.checkCancellation()
        guard let client else { throw failure("Unable to connect to built-in SideStore.") }
        try await withCheckedThrowingContinuation { (waiter: CheckedContinuation<Void, Error>) in
            self.completion = waiter
            client.refreshAllApps(withIdentifier: identifier, mangledTypeName: mangledName)
        }
    }

    func updateProgress(_ value: Double) {
        guard value.isFinite else { return }
        DispatchQueue.main.async {
            self.progress?.completedUnitCount = Int64(max(0, min(1, value)) * 100)
        }
    }

    func finish(_ error: String?) {
        DispatchQueue.main.async {
            let waiter = self.completion
            self.completion = nil
            if let error {
                waiter?.resume(throwing: self.failure(error))
            } else {
                waiter?.resume()
            }
        }
    }

    func onConnection(_ connection: NSXPCConnection!) {
        connection.remoteObjectInterface = NSXPCInterface(with: RefreshClient.self)
        let proxy = connection.remoteObjectProxy as? RefreshClient
        DispatchQueue.main.async { self.client = proxy }
    }

    func finishedLaunching() {
        DispatchQueue.main.async {
            self.didLaunch = true
            let waiter = self.launchContinuation
            self.launchContinuation = nil
            waiter?.resume()
        }
    }

    func add(_ request: UNNotificationRequest) {
        UNUserNotificationCenter.current().add(request) { error in
            if let error {
                NSLog("Failed to add SideStore notification: \(error)")
            }
        }
    }

    func removePendingNotificationRequests(withIdentifiers identifiers: [String]) {
        UNUserNotificationCenter.current().removePendingNotificationRequests(withIdentifiers: identifiers)
    }
    
}
