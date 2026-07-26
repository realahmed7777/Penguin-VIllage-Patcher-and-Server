#!/usr/bin/env python3
from __future__ import annotations
import platform
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT / "tools" / "CecilPatcher" / "CecilPatcher.csproj"
OUT = ROOT / "tools" / "cecil-patcher"

def run(cmd: list[str]) -> None:
    print("+", " ".join(cmd), flush=True)
    subprocess.run(cmd, check=True)

def main() -> None:
    dotnet = shutil.which("dotnet")
    if not dotnet:
        raise SystemExit(".NET 8 SDK is required to build the helper. Release packages can include a prebuilt self-contained helper.")
    rid_map = {
        ("Windows", "AMD64"): "win-x64",
        ("Windows", "ARM64"): "win-arm64",
        ("Linux", "x86_64"): "linux-x64",
        ("Linux", "aarch64"): "linux-arm64",
        ("Darwin", "x86_64"): "osx-x64",
        ("Darwin", "arm64"): "osx-arm64",
    }
    key = (platform.system(), platform.machine())
    rid = rid_map.get(key)
    if not rid:
        raise SystemExit(f"Unsupported build platform: {key[0]} {key[1]}")
    target = OUT / rid
    target.mkdir(parents=True, exist_ok=True)
    run([dotnet, "publish", str(PROJECT), "-c", "Release", "-r", rid,
         "--self-contained", "true", "-p:PublishSingleFile=true",
         "-p:IncludeNativeLibrariesForSelfExtract=true", "-o", str(target)])
    print(f"Built self-contained helper: {target}")

if __name__ == "__main__":
    main()
