#!/usr/bin/env python3
"""Exercise the actual pre/post Swift parsers with fabricated, offline inputs."""
from pathlib import Path
import subprocess
import tempfile


def part(text, begin, end):
    start = text.index(begin)
    return text[start:text.index(end, start + len(begin))] + "\n"


def fixture():
    store = Path("Dependencies/PatchedSideStore")
    core = store / "SideStore/Core"
    sign = store / "Dependencies/SideSign"
    src = sign / "Sources"
    auth_path = "Sources/DeveloperPortal/Authentication.swift"
    auth = (sign / auth_path).read_text()
    old = subprocess.check_output(["git", "show", "HEAD:" + auth_path], cwd=sign, text=True)
    api = (src / "DeveloperPortal/DeveloperPortalAPI.swift").read_text()
    cert = (src / "DeveloperPortal/Certificates.swift").read_text()
    codes = (src / "Constants.swift").read_text()
    manager = (core / "Auth/AuthManager.swift").read_text()
    asn = (core / "Certificates/CertificateASN1Parser.swift").read_text()
    ocsp = (core / "Certificates/OCSPValidator.swift").read_text()
    flow = (core / "Auth/Flows/CertificateProvisioningFlow.swift").read_text()
    op = (core / "Operations/StandaloneOperations/SignInOperation.swift").read_text()
    login = (store / "AltStore/Authentication/AuthenticationViewController.swift").read_text()
    handler = (store / "SideStore/Handlers/SignInFlowHandler.swift").read_text()

    # Wiring checks complement the executable cases below. They do not execute UIKit.
    assert "prettyJSONString(" not in auth and "verboseLog(" not in auth
    assert "try checkSignInStatus(status, operation:" in auth
    assert "hasSerialHeader: request.value(forHTTPHeaderField: serialField) != nil" in auth
    assert "code == -20970 || code == -29004" in op
    assert auth.count("try checkVerificationService(statusCode)") == 3
    assert auth.count("return .retry(") == 1
    assert "guard !VerificationState.handled" in auth and "VerificationState.$handled.withValue(true)" in auth
    assert api.count("try requirePortalSuccess(statusCode)") == 4 and "rawStr" not in api
    assert cert.count("try certificateInventory(response.data)") == 2
    assert "guard interactiveSignIn.begin()" in manager and "defer { interactiveSignIn.end() }" in manager
    assert "guard !submitting" in login and "let password = self.passwordTextField.text," in login
    assert "self.signInCancelled = true" in handler and "self.activeAuthCompletionHandler == nil" in handler
    assert ".signOut(" not in op and op.index("checkSignInActive(finishing: true)") < op.index("AuthManager.shared.adsid = session.dsid")
    assert flow.count("try await DeveloperPortalProxy.shared.createCertificate(") == 1

    def parser(text):
        return (part(text, "private func parseXMLUIAlertMessage", "private func parseXMLUIServerInfo")
                + part(text, "private func parsePlistOrJSON", "\n}")
                + part(text, "private enum TwoFactorAuthValidationResult", "private func handle2FARequest")
                + part(text, "private func parseTwoFactorAuthVerifyResponse", "private func makeTwoFactorAuthRequest"))

    return r"""
import Foundation
import Security
enum Constants { static let defaultAccountRepairMessage = "repair" }
func debugLog(_ message: String) {}
func prettyJSONString(from: Data) -> String { "synthetic" }
struct X509Certificate { let serialNumber: String }
enum CertificateParser { static func extractDER(_ data: Data) -> Data? { data } }
""" + part((src / "Models/Errors.swift").read_text(), "public enum DeveloperPortalError", "public enum SignerError") + part(
        codes, "public enum GrandSlamAuthErrorCodes", "public enum DeveloperPortalResultCodes") + part(
        codes, "public enum HTTPStatusCodes", "public enum UIDeviceFamilyCodes") + part(
        (src / "Logging.swift").read_text(), "public func sanitizeHeadersForLogging", "private func formatPayloadString") + part(
        (src / "Models/DeveloperPortalResponses.swift").read_text(), "private func portalCertificateData", "struct CertificatesResponseDeveloperServices2") + part(
        manager, "private final class InteractiveSignInGate", "public final class AuthManager") + part(
        asn, "public struct ASN1Item", "public struct CertificateBriefInfo") + part(
        asn, "public func parseASN1TLV", "public func getBriefInfo") + r"""
struct Before {
""" + parser(old) + r"""
    func reproduce() throws {
        let response = try parseTwoFactorAuthVerifyResponse(data: Data("<html>outage</html>".utf8),
            statusCode: 503, requirePeToken: false, httpResponse: nil)
        guard case .retry = response else { fatalError("Revisit the upstream patch") }
    }
}

@main struct Regression {
""" + parser(auth) + part(auth, "private func checkSignInStatus", "func sendAuthenticationRequest(") + part(
        auth, "private func checkVerificationService", "private func sendTrustedDevice2FACodeRequest") + part(
        auth, "private func verificationErrorCode", "private func parseTwoFactorAuthVerifyResponse") + part(
        api, "private func requirePortalSuccess", "public func fetchAccount") + part(
        cert, "private func certificateInventory", "func fetchCertificates(") + part(
        ocsp, "private static func derEncode(", "private static func extractSubjectNameDER") + r"""
    static func main() throws {
        try Before().reproduce()
        try Regression().run()
        print("PASS for pre/post verification, sign-in diagnostics, redaction, portal responses, certificate fields and login gate")
    }

    private func verify(_ status: Int, _ data: Data = Data(), phone: Bool = false,
                        token: String? = nil) throws -> TwoFactorAuthValidationResult {
        let http = HTTPURLResponse(url: URL(string: "https://example.invalid/")!, statusCode: status,
            httpVersion: nil, headerFields: token.map { ["x-APPLE-pe-token": $0] })
        return try parseTwoFactorAuthVerifyResponse(data: data, statusCode: status,
            requirePeToken: phone, httpResponse: http)
    }

    func run() throws {
        let html = Data("<html>private-marker</html>".utf8)
        let bad = Data(#"{"ec":-21669}"#.utf8)
        let nested = Data(#"{"ec":0,"Status":{"ec":"-21669"}}"#.utf8)
        for status in [401, 403, 500, 502, 503, 504, 599] {
            for body in [Data(), html] {
                for phone in [true, false] {
                    do { _ = try verify(status, body, phone: phone); fatalError() }
                    catch DeveloperPortalError.invalid2FAResponse(let msg) {
                        precondition(msg?.contains(String(status)) == true && msg?.contains("private-marker") == false)
                    }
                }
            }
        }
        do { _ = try verify(503, bad); fatalError() } catch DeveloperPortalError.invalid2FAResponse(_) {}
        do { _ = try verify(429, bad); fatalError() } catch DeveloperPortalError.tooManyAttempts(_) {}
        do { _ = try verify(200, html); fatalError() } catch DeveloperPortalError.invalid2FAResponse(_) {}
        for failure in [-21668, -22411, -20102] {
            let plist = try PropertyListSerialization.data(fromPropertyList: ["Status": ["ec": failure]],
                format: .xml, options: 0)
            do { _ = try verify(200, plist); fatalError() } catch DeveloperPortalError.tooManyAttempts(_) {}
        }
        for body in [bad, nested] {
            guard case .retry(let msg) = try verify(401, body), msg.contains("-21669") else { fatalError() }
        }
        do { _ = try verify(403, Data(#"{"ec":-19000}"#.utf8)); fatalError() }
        catch ServerError.underlyingError(let code, _) { precondition(code == -19000) }
        do { _ = try verify(200, Data(#"<alert title="Stop"/>"#.utf8)); fatalError() }
        catch DeveloperPortalError.invalid2FAResponse(_) {}
        guard case .success = try verify(200) else { fatalError() }
        guard case .success = try verify(200, phone: true, token: "synthetic") else { fatalError() }
        for value in [nil, "", "   "] as [String?] {
            do { _ = try verify(200, phone: true, token: value); fatalError() }
            catch DeveloperPortalError.invalid2FAResponse(_) {}
        }
        for (stage, hint) in [("init", "starting"), ("complete", "completing"),
                              ("apptokens", "session"), ("private-marker", "signing in")] {
            for included in [false, true] {
                for value in [-29004, "-29004"] as [any Sendable] {
                    do {
                        try checkSignInStatus(["ec": value, "em": "private-marker"], operation: stage,
                                              hasSerialHeader: included)
                        fatalError()
                    } catch ServerError.underlyingError(let code, let message) {
                        precondition(code == -29004 && message.contains(hint) && !message.contains("private-marker"))
                        precondition(message.contains(included ? "header included" : "header absent"))
                    }
                }
            }
            do { try checkSignInStatus(["ec": "-20970", "em": "private-marker"], operation: stage,
                                       hasSerialHeader: true); fatalError() }
            catch ServerError.underlyingError(let code, let message) {
                precondition(code == -20970 && message.contains(hint) && !message.contains("private-marker"))
            }
        }
        try checkSignInStatus(["ec": -22406], operation: "complete", hasSerialHeader: true)
        try checkSignInStatus(["ec": 0], operation: "init", hasSerialHeader: false)
        print("PASS for 16 environment mismatch diagnostics across all sign-in stages")
        let safe = sanitizeHeadersForLogging(["Security-Code": "123456", "X-Apple-GS-Token": "xyz",
            "X-Apple-I-MD": "private-marker", "X-Apple-I-SRL-NO": "private-marker", "Cookie": "value", "X-Unknown": "other", "Accept": "json"])
        precondition(safe["Accept"] == "json" && safe.values.filter { $0 == "[redacted]" }.count == 6)

        for status in [200, 201, 204] { try requirePortalSuccess(status) }
        for status in [0, 301, 401, 403, 429, 500, 503] {
            do { try requirePortalSuccess(status); fatalError() }
            catch ServerError.underlyingError(let code, _) { precondition(code == status) }
        }
        for items in [nil, ["ok", "missing"], [""], ["missing"]] as [[String]?] {
            do {
                _ = try certificateInventory(items) { $0 == "missing" ? nil : X509Certificate(serialNumber: $0) }
                fatalError()
            } catch ServerError.badServerResponse(_, let raw) { precondition(raw.isEmpty) }
        }
        for rows in [[], ["one", "two"]] as [[String]] {
            let inventory = try certificateInventory(rows) { X509Certificate(serialNumber: $0) }
            precondition(inventory.map { $0.serialNumber } == rows)
        }
        precondition(portalCertificateData(nil) == nil && portalCertificateData("") == nil)
        precondition(portalCertificateData(Data("invalid".utf8).base64EncodedString()) == nil)
        let input = Data([0xff, 2, 1, 7, 4, 0x81, 1, 8]).dropFirst()
        var i = 0
        precondition(parseASN1TLV(input, offset: &i)?.data == Data([7]) && i == 3)
        precondition(parseASN1TLV(input, offset: &i)?.data == Data([8]) && i == 7)
        for bytes in [Data(), Data([2]), Data([2, 0x80]), Data([2, 0x85, 0]), Data([2, 4, 0]),
                      Data([2, 0x88]) + Data(repeating: 0xff, count: 8)] {
            var position = 0
            precondition(parseASN1TLV(bytes, offset: &position) == nil && position == 0)
        }
        for position in [-1, Int.max] {
            var cursor = position
            precondition(parseASN1TLV(input, offset: &cursor) == nil && cursor == position)
        }
        precondition(Self.derInteger(Data([0, 0, 1])) == Data([2, 1, 1]))
        precondition(Self.derInteger(Data([0, 0])) == Data([2, 1, 0]))
        precondition(Self.derInteger(Data([9, 0, 0x80]).dropFirst()) == Data([2, 2, 0, 0x80]))
        let gate = InteractiveSignInGate()
        precondition(gate.begin() && !gate.begin())
        gate.end()
        precondition(gate.begin())
        gate.end()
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
