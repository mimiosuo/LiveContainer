#!/usr/bin/env python3
"""Exercise the dependency parser, certificate cache and sign-in cache without network or accounts."""
from pathlib import Path
import json
import subprocess
import tempfile


def part(text, begin, end):
    start = text.index(begin)
    return text[start:text.index(end, start + len(begin))] + "\n"


def fixture():
    store = Path("Dependencies/PatchedSideStore")
    deps = store / "Dependencies"
    sign = deps / "SideSign"
    source = sign / "Sources"
    project = store / "AltStore.xcodeproj"
    pins = json.loads((project / "project.xcworkspace/xcshareddata/swiftpm/Package.resolved").read_text())
    pin = next(x for x in pins["pins"] if x["identity"] == "codesignkit")
    assert pin["state"]["revision"] == "d0c67710fda9a2646b9e829cb2cf443892728371"
    pbx = (project / "project.pbxproj").read_text()
    assert "relativePath = Dependencies/CodeSignKit;" in pbx
    assert 'XCRemoteSwiftPackageReference "CodeSignKit"' not in pbx
    assert '.package(path: "../CodeSignKit")' in (sign / "Package.swift").read_text()
    archive = (source / "Certificates/PKCS12Parser.swift").read_text()
    assert archive.index("ASN1Helper.isCompleteSequence(data)") < archive.index("try CodeSignKit.PKCS12Parser")
    asn = (deps / "CodeSignKit/Sources/ASN1Helper.swift").read_text()
    keychain = (store / "AltStore/Core/Components/Keychain.swift").read_text()
    manager = (store / "SideStore/Core/Certificates/CertificateManager.swift").read_text()
    assert "try Keychain.shared.cachePublicCertificate" in manager
    assert manager.count("try Self.requireSigningKey(cert)") == 2
    assert manager.count("Self.canSign(cert, requestedSerial: serialNumber)") == 2
    flow = (store / "SideStore/Core/Auth/Flows/CertificateProvisioningFlow.swift").read_text()
    assert "matchesBundleSerial(mainBundleCertSerial, certificateSerial: $0.serialNumber)" in flow
    assert "for: certificate.serialNumber, fallbackPassword: certificate.machineIdentifier" in flow
    embedded = part(manager, "private func loadEmbeddedCertificate(", "private func readBinaryCertificate(")
    assert embedded.index("guard Self.shouldReadEmbeddedCertificate(") < embedded.index("Data(contentsOf:")
    assert "guard Self.canSign(cert, requestedSerial: serialNumber)" in embedded
    auth = (store / "SideStore/Core/Operations/StandaloneOperations/SignInOperation.swift").read_text()
    assert "code == -20970" in auth and "SideSign.AnisetteDataManager.shared.clearCache()" in auth
    cache = (source / "Anisette/AnisetteDataManager.swift").read_text()
    assert "blob: newBlob ?? existingAdiBlob" in cache
    assert "if let hit = lookup.hit { return (hit, nil) }" in cache
    return r"""
import Foundation
import CryptoKit

enum ASN1Helper {
""" + part(asn, "// TLV Parsing", "public static func bitString(") + r"""
}

enum StoreError: Error { case unavailable }
final class Storage {
    var values: [String: Data] = [:]
    var unavailable = false
    var failWrite: String?
    var ignoreWrite: String?
    var mutateWrite: String?
    var writes = 0
    func getData(_ key: String) throws -> Data? {
        if unavailable { throw StoreError.unavailable }
        return values[key]
    }
    func getString(_ key: String) throws -> String? {
        try getData(key).flatMap { String(data: $0, encoding: .utf8) }
    }
    func set(_ data: Data, key: String) throws {
        if failWrite == key { throw StoreError.unavailable }
        if ignoreWrite == key { return }
        writes += 1
        values[key] = mutateWrite == key ? Data([77]) : data
    }
    func remove(_ key: String) throws { values[key] = nil }
}
final class TestKeychain {
    let keychain = Storage()
""" + part(keychain, "private let certificateWriteLock", "private init()") + r"""
}

enum Constants {
    enum Anisette {
        static let remoteCacheDuration: TimeInterval = 30
        static let defaultClientInfo = "<stock> <macOS;version> <client>"
    }
}
struct AnisetteRequestHeaders: Equatable, Sendable {
    var clientInfo: String? = nil
    var userAgent: String? = nil
}
struct AnisetteData: Equatable, Sendable { let value: Int }
struct ALTCertificate {
    let serialNumber: String
    let privateKey: Data
    var machineIdentifier: String? = nil
}
struct PortalCertificate { let serialNumber: String; let machineIdentifier: String? }
typealias CertificateManager = Regression
func debugLog(_ message: String) {}

@main struct Regression {
""" + part(manager, "static func matchesBundleSerial", "private static func requireSigningKey") + part(
        cache, "private final class RemoteCache", "public static var defaultBaseDirectory") + r"""
    static var shared: Regression { Regression() }
    func getSignableCertificate(for serial: String, fallbackPassword: String?) -> ALTCertificate? {
        // The signed archive is indexed by the exact serial from the portal.
        guard serial == "0ABC", fallbackPassword == "fixture" else { return nil }
        return ALTCertificate(serialNumber: serial, privateKey: Data([1]))
    }
    static func select(_ mainBundleCertSerial: String?, _ portalCertificates: [PortalCertificate]) -> ALTCertificate? {
""" + part(flow, "if let mainBundleCertSerial,\n           let certificate = portalCertificates.first",
           "if portalCertificates.isEmpty") + r"""
        return nil
    }
    static func main() throws {
        // Field offsets are relative to the slice. The returned bytes must have
        // a usable zero-based representation even if the input did not.
        let slice = Data([90, 91, 0x30, 5, 2, 1, 7, 4, 0]).dropFirst(2)
        precondition(slice.startIndex != 0 && ASN1Helper.isCompleteSequence(slice))
        let seq = ASN1Helper.parseTLV(from: slice)!
        precondition(seq.tag == 0x30 && seq.totalLength == slice.count && seq.value[0] == 2)
        let children = ASN1Helper.parseSequenceChildren(from: slice.dropFirst(2))
        precondition(children.count == 2 && children[0].rawDER == Data([2, 1, 7]))
        precondition(children[0].value == Data([7]) && children[1].value.isEmpty)
        let last = ASN1Helper.parseTLV(from: slice, at: 5)!
        precondition(last.tag == 4 && last.value.isEmpty && last.totalLength == 2)
        for offset in [-1, Int.min, Int.max, slice.count, slice.count - 1] {
            precondition(ASN1Helper.parseTLV(from: slice, at: offset) == nil)
        }
        let long = Data([4, 0x81, 128]) + Data(repeating: 3, count: 128)
        precondition(ASN1Helper.parseTLV(from: long)?.totalLength == 131)
        for n in 0..<long.count {
            precondition(ASN1Helper.parseTLV(from: long.prefix(n)) == nil)
        }
        for width in 1...127 {
            let bad = Data([0x30, 0x80 | UInt8(width)]) + Data(repeating: 0xff, count: width)
            precondition(ASN1Helper.parseTLV(from: bad) == nil)
        }
        // A signed-length overflow once reached the range constructor at line 173.
        let negative = Data([0x30, 0x88, 0x80, 0, 0, 0, 0, 0, 0, 0])
        let maxLength = Data([0x30, 0x88, 0x7f]) + Data(repeating: 0xff, count: 7)
        for malformed in [Data(), Data([0x30]), Data([0x30, 0x80]), negative, maxLength] {
            precondition(ASN1Helper.parseTLV(from: malformed) == nil)
            precondition(!ASN1Helper.isCompleteSequence(malformed))
        }
        precondition(!ASN1Helper.isCompleteSequence(Data([0x30, 0])))
        precondition(!ASN1Helper.isCompleteSequence(Data([0x30, 1, 7, 0])))
        precondition(ASN1Helper.parseSequenceChildren(from: Data([2, 1, 7]) + negative).isEmpty)

        let storage = TestKeychain()
        let first = Data([1]), second = Data([2])
        try storage.cachePublicCertificate(first, serial: "A")
        precondition(storage[certificateSerial: "A"] == first)
        storage[certificateSerial: "A"] = second
        try storage.cachePublicCertificate(first, serial: "A")
        precondition(storage[certificateSerial: "A"] == second)
        storage.keychain.unavailable = true
        do { try storage.cachePublicCertificate(first, serial: "A"); fatalError() }
        catch StoreError.unavailable {}
        storage.keychain.unavailable = false
        precondition(storage[certificateSerial: "A"] == second)
        let safe = TestKeychain()
        try safe.storeSigningArchive(first, serial: "A", activateWith: "A")
        let initial = safe.keychain.values
        let firstRead = try safe.readSigningArchive()
        precondition(firstRead?.data == first && firstRead?.password == "A")
        try safe.storeSigningArchive(first, serial: "A", activateWith: "A")
        precondition(safe.keychain.writes == 3)
        for key in ["importedCert_B", "signingCertificatePassword", "signingCertificate"] {
            for drop in [false, true] {
                safe.keychain.failWrite = drop ? nil : key
                safe.keychain.ignoreWrite = drop ? key : nil
                do { try safe.storeSigningArchive(second, serial: "B", activateWith: "B"); fatalError() }
                catch TestKeychain.CertificateStorageError.unavailable {}
                precondition(safe.keychain.values == initial)
            }
        }
        safe.keychain.ignoreWrite = nil
        safe.keychain.unavailable = true
        do { _ = try safe.readSigningArchive(); fatalError() }
        catch TestKeychain.CertificateStorageError.unavailable {}
        do { try safe.storeSigningArchive(second, serial: "B", activateWith: "B"); fatalError() }
        catch TestKeychain.CertificateStorageError.unavailable {}
        safe.keychain.unavailable = false
        precondition(safe.keychain.values == initial)
        try safe.storeSigningArchive(second, serial: "B")
        for (expected, active) in [(first, first), (second, second)] {
            do {
                try safe.replaceLocalArchive(expected, serial: "B", publicData: Data([99]), activeSnapshot: active)
                fatalError()
            } catch TestKeychain.CertificateStorageError.changed {}
            precondition(safe[certificateSerial: "B"] == second)
        }
        try safe.replaceLocalArchive(second, serial: "B", publicData: Data([99]), activeSnapshot: first)
        precondition(safe[certificateSerial: "B"] == Data([99]) && safe.keychain.values["signingCertificate"] == first)
        safe.keychain.mutateWrite = "signingCertificate"
        do { try safe.storeSigningArchive(second, serial: "B", activateWith: "B"); fatalError() }
        catch TestKeychain.CertificateStorageError.incomplete {}
        precondition(safe.keychain.values["signingCertificate"] == Data([77]))
        precondition(safe[certificateSerial: "B"] == Data([99]))
        print("PASS for verified Keychain writes, missing writes, rollback, conflicting edits and explicit clearing")

        let cert = ALTCertificate(serialNumber: "Ab", privateKey: second)
        precondition(canSign(cert, requestedSerial: "ab") && !canSign(cert, requestedSerial: "AC"))
        precondition(!canSign(ALTCertificate(serialNumber: "Ab", privateKey: Data()), requestedSerial: "Ab"))

        // isideload 1.0.2 formats the number without leading zeroes, while
        // CodeSignKit prints two hex digits per byte. Try every first byte.
        for firstByte in 1...255 {
            let fromBundle = String(firstByte, radix: 16) + "f0"
            let fromPortal = String(format: "%02XF0", firstByte)
            precondition(matchesBundleSerial(fromBundle, certificateSerial: fromPortal))
            precondition(matchesBundleSerial(fromPortal, certificateSerial: fromPortal))
            precondition(shouldReadEmbeddedCertificate(for: fromPortal, bundleSerial: fromBundle))
            precondition(!shouldReadEmbeddedCertificate(for: fromPortal, bundleSerial: fromBundle + "00"))
        }
        let portal = [PortalCertificate(serialNumber: "0ABD", machineIdentifier: "other"),
                      PortalCertificate(serialNumber: "0ABC", machineIdentifier: "fixture")]
        precondition(select("abc", portal)?.serialNumber == "0ABC")
        precondition(select("0ABC", portal)?.machineIdentifier == "fixture")
        precondition(select("ABC", Array(portal.prefix(1))) == nil)
        precondition(select("ABC", []) == nil && select(nil, portal) == nil)
        precondition(select("ABD", portal) == nil)
        let actual = "0123456789ABCDEF0123456789ABCDEF"
        precondition(matchesBundleSerial(String(actual.dropFirst()), certificateSerial: actual))
        for bad in ["", "00", "000abc", "ab:d", "ab c", "abc ", "0xABC", "AＢC", "ABC0", "abd"] {
            precondition(!matchesBundleSerial(bad, certificateSerial: "0ABC"))
        }
        precondition(!matchesBundleSerial("0", certificateSerial: "00"))
        precondition(!matchesBundleSerial("abc", certificateSerial: "0ABZ"))
        precondition(shouldReadEmbeddedCertificate(for: "0ABC", bundleSerial: nil))
        precondition(shouldReadEmbeddedCertificate(for: "0ABC", bundleSerial: ""))
        precondition(shouldReadEmbeddedCertificate(for: "", bundleSerial: "ABC"))
        precondition(!shouldReadEmbeddedCertificate(for: "0ABD", bundleSerial: "ABC"))
        // A metadata match alone never authorizes signing with another key.
        precondition(!canSign(cert, requestedSerial: "0ABC"))
        precondition(!canSign(ALTCertificate(serialNumber: "0ABC", privateKey: Data()), requestedSerial: "0ABC"))
        print("PASS for iloader serial matching across all 255 nonzero first bytes and unrelated archive skips")

        let stock = resolvedHeaders(nil)
        precondition(stock.clientInfo == "<stock> <Mac OS X;version> <client>")
        let custom = AnisetteRequestHeaders(clientInfo: "<custom> <macOS;v>", userAgent: "chosen")
        precondition(resolvedHeaders(custom) == custom)
        let c = RemoteCache(), server = URL(string: "https://example.invalid/")!, id = UUID()
        let answer = AnisetteData(value: 1)
        func lookup(_ time: TimeInterval, _ headers: AnisetteRequestHeaders = stock,
                    _ blob: Data? = first, _ url: URL = server, _ identifier: UUID = id)
            -> (hit: AnisetteData?, ticket: UInt64) {
            c.lookup(server: url, identifier: identifier, headers: headers, blob: blob, now: time)
        }
        func fill(_ ticket: UInt64) {
            c.store(ticket: ticket, server: server, identifier: id, headers: stock,
                    blob: first, data: answer, now: 100)
        }
        fill(lookup(100, stock, nil).ticket)
        precondition(lookup(129.9).hit == answer)
        precondition(lookup(130).hit == nil)
        let pending = lookup(130).ticket
        c.clear()
        fill(pending)
        precondition(lookup(110).hit == nil)
        for change in 0...6 {
            fill(lookup(100, stock, nil).ticket)
            precondition(lookup(101).hit == answer)
            switch change {
            case 0: precondition(lookup(99).hit == nil)
            case 1: precondition(lookup(110, custom).hit == nil)
            case 2: precondition(lookup(110, stock, nil).hit == nil)
            case 3: precondition(lookup(110, stock, second).hit == nil)
            case 4: precondition(lookup(110, stock, first, server.appendingPathComponent("other")).hit == nil)
            case 5: precondition(lookup(110, stock, first, server, UUID()).hit == nil)
            default: precondition(lookup(110, stock, Data()).hit == nil)
            }
        }
        let early = lookup(125).ticket
        _ = lookup(126, custom)
        fill(early)
        precondition(lookup(127).hit == nil)
        print("PASS for CodeSignKit length and slice checks, certificate storage, signability and Anisette cache boundaries")
    }
}
"""


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "ArchiveRegression.swift"
        source.write_text(fixture(), encoding="utf-8")
        binary = Path(tmp) / "check"
        subprocess.run(["swiftc", "-swift-version", "5", "-O", "-parse-as-library",
                        str(source), "-o", str(binary)], check=True)
        subprocess.run([str(binary)], check=True, timeout=30)
