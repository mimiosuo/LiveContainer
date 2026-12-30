#!/usr/bin/env python3
"""Exercise remote provisioning with synthetic Apple and provider errors. No external traffic."""
from pathlib import Path
import tempfile
import subprocess


def part(text, begin, end):
    start = text.index(begin)
    return text[start:text.index(end, start + len(begin))] + "\n"


def fixture():
    root = Path("Dependencies/PatchedSideStore/Dependencies/SideSign/Sources/Anisette")
    source = (root / "AnisetteDataManager.swift").read_text()
    remote = (root / "RemoteAnisetteDataProvider.swift").read_text()
    assert "defer { (client.provider as? RemoteAnisetteDataProvider)?.closePendingSessions() }" in source
    assert "private static let sessionManager" not in remote
    assert 'json["message"]' not in remote
    # Keep the real message loop and deadline logic. Only the transport is a test double.
    provider = remote[remote.index("public struct RemoteAnisetteDataProvider:"):]
    provider = provider.replace("URLSessionWebSocketTask", "Socket")
    provider = provider.replace("URLSession.shared", "Transport.shared")
    swift = r"""
import Foundation

func debugLog(_ value: String) {
    precondition(!value.contains("private-marker"))
}
enum Constants {
    enum URLs {
        static let v3GetHeaders = "v3/get_headers"
        static let v3ProvisioningSession = "v3/provisioning_session"
    }
    enum Anisette { static let remoteRequestTimeout: TimeInterval = 0.25 }
}
enum AnisetteKit {
    enum AnisetteError: Error {
        case httpError(statusCode: Int, message: String)
        case invalidResponse(reason: String)
        case readFailure
    }
}
enum AnisetteMode { case remote(server: URL) }
public struct AnisetteRequestHeaders: Sendable {}
public struct AnisetteData: Sendable {}
public protocol AnisetteDataProvider {}
public struct AnisetteDataResponse {
    init(from headers: [String: String]) throws {}
}
final class Socket: @unchecked Sendable {
    enum Message: Sendable { case string(String), data(Data) }
    enum CloseCode { case normalClosure, goingAway }
    private let lock = NSLock()
    private var ended = false
    var closed: Bool { lock.withLock { ended } }
    var replies: [String] = []
    func cancel(with code: CloseCode, reason: Data?) { lock.withLock { ended = true } }
    func resume() {}
    func send(_ message: Message) async throws { try Task.checkCancellation() }
    func receive() async throws -> Message {
        if replies.isEmpty { try await Task.sleep(nanoseconds: 5_000_000_000); throw URLError(.badServerResponse) }
        return .string(replies.removeFirst())
    }
}
final class Transport: @unchecked Sendable {
    static let shared = Transport()
    var next = Socket()
    var target: URL?
    func webSocketTask(with url: URL) -> Socket { target = url; return next }
    func data(for request: URLRequest) async throws -> (Data, URLResponse) {
        fatalError("unexpected HTTP call")
    }
}
""" + part(source, "public enum AnisetteError:", "public final class AnisetteDataManager") + provider + r"""
final class Attempt: @unchecked Sendable {
    var calls: [URL] = []
    let failure: Error
    init(_ first: Error) { failure = first }
    func fetchAnisetteData(mode: AnisetteMode, identifier: UUID, existingAdiBlob: Data?,
                           headers: AnisetteRequestHeaders?, onError: (@Sendable (Error) async throws -> Bool)?)
           async throws -> (data: AnisetteData, newAdiBlob: Data?) {
        if case .remote(let url) = mode { calls.append(url) }
        if calls.count == 1 { throw failure }
        return (AnisetteData(), nil)
    }
""" + part(source, "private struct ProvisioningFailure:", "public func fetchServerList(") + r"""
}

@main struct Regression {
    static func begin(_ provider: RemoteAnisetteDataProvider, _ socket: Socket) async throws -> UInt32 {
        Transport.shared.next = socket
        let result = try await provider.startProvision(libDir: "", provisioningDir: "", identifier: [1], spim: [1])
        return result.session
    }
    static func main() async throws {
        let a = URL(string: "https://one.invalid/custom?key=private-marker")!
        let b = URL(string: "https://two.invalid")!
        for code in [401, 403, 429, 500, 503] {
            let client = Attempt(AnisetteKit.AnisetteError.httpError(statusCode: code,
                                 message: "Apple PTM/TK endpoint returned HTTP \(code) private-marker"))
            do { _ = try await client.fetchAnisetteDataWithFailover(servers: [a, b], identifier: UUID()); fatalError() }
            catch {
                precondition(error.localizedDescription.contains("PTM/TK"))
                precondition(error.localizedDescription.contains("HTTP \(code)"))
                precondition(!error.localizedDescription.contains("private-marker"))
            }
            precondition(client.calls == [a])
        }
        let cancel = Attempt(CancellationError())
        do { _ = try await cancel.fetchAnisetteDataWithFailover(servers: [a,b], identifier: UUID()); fatalError() }
        catch is CancellationError {}
        precondition(cancel.calls == [a])
        let unavailable = Attempt(AnisetteError.badServerResponse(statusCode: 502, payload: "private-marker"))
        _ = try await unavailable.fetchAnisetteDataWithFailover(servers: [a,b], startIndex: 1, identifier: UUID())
        precondition(unavailable.calls == [b,a])
        let requestID = #"{"result":"GiveIdentifier"}"#
        let requestStart = #"{"result":"GiveStartProvisioningData"}"#
        let finish = #"{"result":"GiveEndProvisioningData","cpim":"AQ=="}"#
        let success = #"{"result":"ProvisioningSuccess","adi_pb":"Ag=="}"#
        let first = RemoteAnisetteDataProvider(serverURL: a)
        let second = RemoteAnisetteDataProvider(serverURL: b)
        let interrupted = Socket(), good = Socket()
        interrupted.replies = [requestID, requestStart, finish]
        good.replies = [requestID, requestStart, finish, success]
        _ = try await begin(first, interrupted)
        precondition(Transport.shared.target?.path == "/custom/v3/provisioning_session")
        precondition(Transport.shared.target?.scheme == "wss")
        let ticket = try await begin(second, good)
        first.closePendingSessions()
        precondition(interrupted.closed && !good.closed)
        let blob = try await second.endProvision(libDir: "", provisioningDir: "", identifier: [1],
                                                  session: ticket, ptm: [1], tk: [1])
        precondition(blob == Data([2]) && good.closed)
        for replies in [Array(repeating: requestID, count: 6),
                        [#"{"result":"GiveEndProvisioningData","cpim":""}"#],
                        [#"{"result":"Fault","message":"private-marker"}"#]] {
            let bad = Socket()
            bad.replies = replies
            do { _ = try await begin(first, bad); fatalError() }
            catch { precondition(!error.localizedDescription.contains("private-marker")) }
            precondition(bad.closed)
        }
        let silent = Socket()
        do { _ = try await begin(first, silent); fatalError() }
        catch let e as URLError { precondition(e.code == .timedOut) }
        precondition(silent.closed)
        print("PASS for isolated sockets, bounded provisioning, Apple errors, provider failover and cancellation")
    }
}
"""
    assert "URLSession.shared" not in swift
    return swift


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "ProvisionRegression.swift"
        source.write_text(fixture())
        binary = Path(tmp) / "check"
        subprocess.run(["swiftc", "-swift-version", "6", "-O", "-parse-as-library", str(source),
                        "-o", str(binary)], check=True)
        subprocess.run([str(binary)], check=True, timeout=15)
