#!/usr/bin/env python3
"""Exercise the pinned Swift request builder without accounts or network access."""
from pathlib import Path
import subprocess
import sys


def fixture(source):
    # Compile only the production URLRequest construction. The transport, account
    # handling and dependencies are intentionally outside this offline test.
    method = source.index("func sendAuthenticationRequest(parameters ")
    start = source.index("let requestURL = Constants.URLs.grandSlamAuth", method)
    last = "headers.forEach { request.setValue($1, forHTTPHeaderField: $0) }"
    end = source.index(last, start) + len(last)
    builder = source[start:end]
    if "session." in builder or builder.count("URLRequest(") != 1:
        raise ValueError("review the SideSign request construction boundary")

    cpd_start = source.index("let clientDictionary: [String: any Sendable]")
    cpd = source[cpd_start:source.index("\n        ]", cpd_start) + len("\n        ]")]
    if source.count('"cpd": clientDictionary') != 3:
        raise ValueError("review the profile sent by each sign-in step")

    return r"""
import Foundation
enum Constants {
    enum GrandSlam { static let userAgent = "stock" }
    enum URLs {
        static let grandSlamAuth = URL(string: "https://example.invalid/auth")!
    }
}
struct FixtureHeaders {
    var grandSlam = (headerVersion: "1.0.1", userAgent: "stock", service: "test")
}
struct ClientFixture {
    let clientInfo = "test-client"
    let userAgent: String
    let serialNumber: String
    let locale = "en_US", timeZone = "UTC", clientTime = "test"
    let oneTimePassword = "test", machineID = "test", deviceID = "test"
    let localUserID = "test", routingInfo = "test"
}
let profiles: [(String, String?)] = [
    ("TEST01ABCxyz", "TEST01ABCxyz"), ("0", nil), ("", nil), (" ", nil),
    ("bad value", nil), ("bad\r\nX-Test: injected", nil), ("bad\t", nil), ("é123", nil)
]
for (configured, provisioned, expected) in [
    ("stock", "provider", "provider"),
    ("test-agent", "provider", "test-agent"),
    ("stock", " ", "stock"),
    ("stock", "bad\r\nvalue", "stock")
] {
  var customHeaders = FixtureHeaders()
  customHeaders.grandSlam.userAgent = configured
  for (serial, expectedSerial) in profiles {
    let anisetteData = ClientFixture(userAgent: provisioned, serialNumber: serial)
""" + cpd + r"""
    for operation in ["init", "complete", "apptokens"] {
      let requestParameters: [String: any Sendable] = ["o": operation, "cpd": clientDictionary]
""" + builder + """
      precondition(request.httpMethod == "POST")
      precondition(request.url == Constants.URLs.grandSlamAuth)
      precondition(request.value(forHTTPHeaderField: "X-Apple-Client-App-Name") == "SideStore")
      precondition(request.value(forHTTPHeaderField: "X-Apple-I-Client-Bundle-Id") == "com.SideStore.SideStore")
      precondition(request.value(forHTTPHeaderField: "X-MMe-Client-Info") == "test-client")
      precondition(request.value(forHTTPHeaderField: "User-Agent") == expected)
      let serialKey = "X-Apple-I-SRL-NO"
      precondition(request.value(forHTTPHeaderField: serialKey) == expectedSerial)
      precondition(request.value(forHTTPHeaderField: "X-Test") == nil)
      let body = try PropertyListSerialization.propertyList(from: request.httpBody!, format: nil)
      let plist = body as! [String: [String: Any]]
      precondition(plist["Header"]?["Version"] as? String == "1.0.1")
      precondition(plist["Request"]?["o"] as? String == operation)
      let profile = plist["Request"]?["cpd"] as! [String: Any]
      precondition(clientDictionary[serialKey] as? String == serial)
      if let expectedSerial { precondition(profile[serialKey] as? String == expectedSerial) }
      if serial == "0" { precondition(profile[serialKey] as? String == "0") }
    }
  }
}
print("PASS for 96 sign-in request variants, client profiles, serial headers and paired agents")
"""


if __name__ == "__main__":
    source = Path(sys.argv[1]).read_text(encoding="utf-8")
    subprocess.run(["swift", "-"], input=fixture(source), text=True, check=True)
