#!/usr/bin/env python3
"""Exercise the actual post-code transport policy without Apple or a network."""
from pathlib import Path
import subprocess
import tempfile


def fixture():
    store = Path("Dependencies/PatchedSideStore")
    auth = (store / "Dependencies/SideSign/Sources/DeveloperPortal/Authentication.swift").read_text()
    op = (store / "SideStore/Core/Operations/StandaloneOperations/SignInOperation.swift").read_text()
    handler = (store / "SideStore/Handlers/SignInFlowHandler.swift").read_text()
    policy = auth[auth.index("public enum InteractiveSession {"):auth.index("public extension DeveloperPortal {")]
    assert "operation: requestParameters[\"o\"] as? String, afterCode: VerificationState.handled" in auth
    assert auth.count("SignInTransport.perform(") == 1
    assert auth.index("try await handle2FARequest(") < auth.index("actions.resumeAfterCode(") < auth.index("anisetteData: resumedData,")
    assert auth.count("try await authenticate(") == 1
    assert "Int(ttl)" not in auth
    assert "SideSign.InteractiveSession.$actions.withValue(actions)" in op
    assert "try await renewal.resumeAfterCode(current)" in op
    assert "self.signInHandler.confirmAppSessionRetry(status: status)" in op
    assert "Retry App Session" in handler and "choice.finish(false, dismiss: true)" in handler
    assert "session.data(" not in policy and "debugLog(" not in policy
    return r"""
import Foundation
enum Constants {
    enum URLs { static let grandSlamAuth = URL(string: "https://example.invalid/login")! }
}
public struct AnisetteData: Sendable {}
enum ServerError: Error { case underlyingError(code: Int, message: String) }
""" + policy + r"""
final class Offline: @unchecked Sendable {
    // All callbacks execute serially in the same simulated submission.
    var codes: [Int]
    var sent = 0
    var offered = 0
    var accept = true
    var cancel = false
    var wait: String?
    var url = Constants.URLs.grandSlamAuth
    init(_ codes: [Int]) { self.codes = codes }
    func send() throws -> (Data, URLResponse) {
        precondition(sent < codes.count)
        let code = codes[sent]
        sent += 1
        if code == -1 { throw URLError(.timedOut) }
        let http = HTTPURLResponse(url: url, statusCode: code, httpVersion: nil,
            headerFields: wait.map { ["rEtRy-AfTeR": $0] })!
        return (Data("private-marker".utf8), http)
    }
    func run(_ operation: String?, _ after: Bool, interactive: Bool = true) async throws -> Int {
        let actions = InteractiveSession.Actions(resumeAfterCode: { $0 }, confirmAppSession: { [self] status in
            precondition([502, 503, 504].contains(status))
            offered += 1
            if cancel { withUnsafeCurrentTask { $0?.cancel() } }
            return accept
        })
        return try await InteractiveSession.$actions.withValue(interactive ? actions : nil) {
            let response = try await SignInTransport.perform(operation: operation, afterCode: after) {
                try self.send()
            }
            return (response.1 as! HTTPURLResponse).statusCode
        }
    }
    func expectError(_ operation: String?, _ after: Bool, _ code: Int, _ hint: String,
                     interactive: Bool = true) async throws {
        do { _ = try await run(operation, after, interactive: interactive); fatalError() }
        catch ServerError.underlyingError(let actual, let message) {
            precondition(actual == code && message.contains(hint) && !message.contains("private-marker"))
        }
        precondition(InteractiveSession.actions == nil)
    }
}

@main struct Regression {
    static func main() async throws {
        for after in [true, false] {
            for op in ["init", "complete", "unknown"] {
                for status in [429, 500, 502, 503, 504, 599] {
                    let test = Offline([status])
                    let hint = after && op != "unknown" ? "after verification" : "signing"
                    try await test.expectError(op, after, status, op == "unknown" ? hint : (after ? hint : "sign-in"))
                    precondition(test.sent == 1 && test.offered == 0)
                }
            }
        }
        for status in [502, 503, 504] {
            let accepted = Offline([status, 200])
            let success = try await accepted.run("apptokens", true)
            precondition(success == 200 && accepted.sent == 2 && accepted.offered == 1)
            let declined = Offline([status])
            declined.accept = false
            try await declined.expectError("apptokens", true, status, "requesting the app session")
            precondition(declined.sent == 1 && declined.offered == 1)
            let repeated = Offline([status, status])
            try await repeated.expectError("apptokens", true, status, "retrying the app session")
            precondition(repeated.sent == 2 && repeated.offered == 1)
            let background = Offline([status])
            try await background.expectError("apptokens", true, status, "app session", interactive: false)
            precondition(background.offered == 0)
            let before = Offline([status])
            try await before.expectError("apptokens", false, status, "app session")
            precondition(before.offered == 0)
        }
        for status in [429, 500, 501, 505, 599] {
            let test = Offline([status])
            try await test.expectError("apptokens", true, status, "app session")
            precondition(test.sent == 1 && test.offered == 0)
        }
        for wait in ["60", "private-marker", "180000000000000000000000", "0"] {
            let test = Offline([503])
            test.wait = wait
            try await test.expectError("apptokens", true, 503, wait == "60" ? "60 seconds" : "Try later")
            precondition(test.sent == 1 && test.offered == 0)
        }
        let date = Date(timeIntervalSince1970: 0)
        precondition(SignInTransport.delayHint("Thu, 01 Jan 1970 00:01:00 GMT", now: date).contains("60 seconds"))
        let redirected = Offline([503])
        redirected.url = URL(string: "https://example.invalid/elsewhere")!
        try await redirected.expectError("apptokens", true, 503, "app session")
        precondition(redirected.offered == 0)
        let offline = Offline([-1])
        do { _ = try await offline.run("apptokens", true); fatalError() }
        catch let err as URLError { precondition(err.code == .timedOut && offline.offered == 0) }
        let stopped = Offline([503])
        stopped.cancel = true
        let child = Task { try await stopped.run("apptokens", true) }
        do { _ = try await child.value; fatalError() } catch is CancellationError {}
        precondition(stopped.sent == 1 && stopped.offered == 1)
        let good = Offline([200])
        let first = try await good.run("apptokens", true)
        precondition(first == 200 && good.sent == 1 && good.offered == 0)
        print("PASS for stage-specific HTTP failures, server delays, cancellation and one confirmed app-session retry")
    }
}
"""


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "SessionOutage.swift"
        source.write_text(fixture())
        binary = Path(tmp) / "check"
        subprocess.run(["swiftc", "-swift-version", "6", "-O", "-parse-as-library", str(source),
                        "-o", str(binary)], check=True)
        subprocess.run([str(binary)], check=True, timeout=15)
