#!/usr/bin/env python3
from __future__ import annotations
import subprocess
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent
print("Downloading the Apache-2.0 APK signing helper...")
subprocess.run([sys.executable, str(ROOT / "tools" / "download_signer.py")], check=True)
print("\nFor source/development builds, run build_helpers.py with the .NET 8 SDK installed.")
print("Release packages should ship the self-contained CecilPatcher helper, so end users do not install .NET.")
