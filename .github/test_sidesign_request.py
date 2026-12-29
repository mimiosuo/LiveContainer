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

    return r"""
import Foundation
enum Constants {
    enum GrandSlam { static let userAgent = "stock" }
    enum URLs {
        static let grandSlamAuth = URL(string: "https://example.invalid/auth")!
    }
}
struct FixtureHeaders {
    var grandSlam = (headerVersion: "1.0.1", userAgent: "stock")
}
struct ClientFixture {
    let clientInfo = "test-client"
    let userAgent: String
}
for (configured, provisioned, expected) in [
    ("stock", "provider", "provider"),
    ("test-agent", "provider", "test-agent"),
    ("stock", " ", "stock"),
    ("stock", "bad\r\nvalue", "stock")
] {
  var customHeaders = FixtureHeaders()
  customHeaders.grandSlam.userAgent = configured
  let anisetteData = ClientFixture(userAgent: provisioned)
  for operation in ["init", "complete", "apptokens"] {
    let requestParameters: [String: any Sendable] = ["o": operation]
""" + builder + """
    precondition(request.httpMethod == "POST")
    precondition(request.url == Constants.URLs.grandSlamAuth)
    precondition(request.value(forHTTPHeaderField: "X-Apple-Client-App-Name") == "SideStore")
    precondition(request.value(forHTTPHeaderField: "X-Apple-I-Client-Bundle-Id") == "com.SideStore.SideStore")
    precondition(request.value(forHTTPHeaderField: "X-MMe-Client-Info") == "test-client")
    precondition(request.value(forHTTPHeaderField: "User-Agent") == expected)
    let body = try PropertyListSerialization.propertyList(from: request.httpBody!, format: nil)
    let plist = body as! [String: [String: String]]
    precondition(plist == ["Header": ["Version": "1.0.1"], "Request": ["o": operation]])
  }
}
print("PASS for 12 sign-in request variants, paired agents, overrides and plist contents")
"""


if __name__ == "__main__":
    source = Path(sys.argv[1]).read_text(encoding="utf-8")
    subprocess.run(["swift", "-"], input=fixture(source), text=True, check=True)
