#!/usr/bin/env python3
from __future__ import annotations
import os, platform, shutil, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent

def helper_candidates() -> list[Path]:
    rid_map = {
        ("Windows", "AMD64"): "win-x64", ("Windows", "ARM64"): "win-arm64",
        ("Linux", "x86_64"): "linux-x64", ("Linux", "aarch64"): "linux-arm64",
        ("Darwin", "x86_64"): "osx-x64", ("Darwin", "arm64"): "osx-arm64",
    }
    rid = rid_map.get((platform.system(), platform.machine()), "")
    name = "CecilPatcher.exe" if os.name == "nt" else "CecilPatcher"
    return [ROOT / "tools" / "cecil-patcher" / rid / name,
            ROOT / "tools" / "CecilPatcher" / "bin" / "Release" / "net8.0" / name]

checks = {
    "Python 3.10+": sys.version_info >= (3, 10),
    "Java runtime": shutil.which("java") is not None,
    "uber-apk-signer.jar": (ROOT / "tools" / "uber-apk-signer.jar").is_file(),
    "self-contained CecilPatcher": any(p.is_file() for p in helper_candidates()),
}
for name, ok in checks.items(): print(f"{'OK' if ok else 'MISSING':7} {name}")
if not checks["self-contained CecilPatcher"]:
    print("\nDeveloper fallback: install .NET 8 SDK and run: python build_helpers.py")
raise SystemExit(0 if all(checks.values()) else 1)
