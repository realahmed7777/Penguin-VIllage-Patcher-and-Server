#!/usr/bin/env python3
from __future__ import annotations
import hashlib
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VERSION = "1.3.0"
URL = f"https://github.com/patrickfav/uber-apk-signer/releases/download/v{VERSION}/uber-apk-signer-{VERSION}.jar"
SHA256 = "e1299fd6fcf4da527dd53735b56127e8ea922a321128123b9c32d619bba1d835"
DEST = ROOT / "uber-apk-signer.jar"

def main() -> None:
    if DEST.is_file() and hashlib.sha256(DEST.read_bytes()).hexdigest() == SHA256:
        print(f"Already present: {DEST}")
        return
    print(f"Downloading uber-apk-signer {VERSION}...")
    data = urllib.request.urlopen(URL, timeout=60).read()
    actual = hashlib.sha256(data).hexdigest()
    if actual != SHA256:
        raise SystemExit(f"SHA-256 mismatch: expected {SHA256}, got {actual}")
    DEST.write_bytes(data)
    print(f"Saved: {DEST}")

if __name__ == "__main__":
    main()
