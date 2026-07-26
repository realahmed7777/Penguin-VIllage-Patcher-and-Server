#!/usr/bin/env python3
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

OLD_SERVER = "https://penguin.triggerwave.com/PenguinServer"
SCRIPT_DIR = Path(__file__).resolve().parent


def die(message: str) -> "NoReturn":
    raise SystemExit(f"Error: {message}")


def find_tool(name: str) -> str | None:
    candidates = [name]
    if os.name == "nt":
        candidates += [f"{name}.exe", f"{name}.bat", f"{name}.cmd"]
    for candidate in candidates:
        found = shutil.which(candidate)
        if found:
            return found

    sdk_roots = [os.environ.get("ANDROID_SDK_ROOT"), os.environ.get("ANDROID_HOME")]
    if os.name == "nt":
        local = os.environ.get("LOCALAPPDATA")
        if local:
            sdk_roots.append(str(Path(local) / "Android" / "Sdk"))
    for root in filter(None, sdk_roots):
        build_tools = Path(root) / "build-tools"
        if not build_tools.is_dir():
            continue
        matches: list[Path] = []
        for candidate in candidates:
            matches.extend(build_tools.glob(f"*/{candidate}"))
        if matches:
            return str(sorted(matches, key=lambda p: p.parent.name)[-1])
    return None


def run(cmd: list[str], *, env: dict[str, str] | None = None) -> None:
    print("+", " ".join(str(x) for x in cmd), flush=True)
    subprocess.run(cmd, check=True, env=env)


def replace_dotnet_string(path: Path, old: str, new: str, required: bool = True) -> int:
    data = bytearray(path.read_bytes())
    old_bytes = old.encode("utf-16le")
    new_bytes = new.encode("utf-16le")
    if len(new_bytes) > len(old_bytes):
        die(f"Replacement too long: {new!r}; maximum {len(old)} characters")

    positions: list[int] = []
    start = 0
    while True:
        pos = data.find(old_bytes, start)
        if pos < 0:
            break
        positions.append(pos)
        start = pos + 2

    valid: list[tuple[int, int]] = []
    for pos in positions:
        prefix = pos - 1
        if prefix >= 0 and data[prefix] == len(old_bytes) + 1:
            valid.append((prefix, pos))

    if not valid:
        if required:
            die(f"Required .NET string not found: {old}")
        return 0

    for prefix, pos in valid:
        data[prefix] = len(new_bytes) + 1
        data[pos:pos + len(new_bytes)] = new_bytes
        flag = pos + len(new_bytes)
        data[flag] = 0
        end = pos + len(old_bytes) + 1
        if flag + 1 < end:
            data[flag + 1:end] = b"\0" * (end - flag - 1)

    path.write_bytes(data)
    return len(valid)


def main() -> None:
    args = sys.argv[1:]
    if not args:
        die("Missing mode: online or offline")
    mode = args.pop(0)

    if mode == "online":
        if len(args) != 3:
            die("Usage: patch_penguin_apk_modes.py online INPUT.apk SERVER_URL OUTPUT.apk")
        input_apk, server_url, output_apk = args
        admin_url = ""
        button_text = ""
    elif mode == "offline":
        if len(args) != 5:
            die("Usage: patch_penguin_apk_modes.py offline INPUT.apk SERVER_URL ADMIN_URL BUTTON_TEXT OUTPUT.apk")
        input_apk, server_url, admin_url, button_text, output_apk = args
        admin_url = admin_url.rstrip("/") + "/"
    else:
        die(f"Unknown mode {mode!r}. Use online or offline.")

    input_path = Path(input_apk).expanduser().resolve()
    output_path = Path(output_apk).expanduser().resolve()
    server_url = server_url.rstrip("/")

    if not input_path.is_file():
        die(f"Input APK not found: {input_path}")
    if not server_url.startswith(("http://", "https://")):
        die("Server URL must begin with http:// or https://")
    if not server_url.endswith("/PenguinServer"):
        die("Server URL must end with /PenguinServer")
    if mode == "offline":
        if not admin_url.startswith(("http://", "https://")):
            die("Admin URL must begin with http:// or https://")
        if not button_text:
            die("Button text cannot be empty")

    java = find_tool("java") or die("Java runtime not found. Install OpenJDK/Temurin 8 or newer.")
    signer_jar = SCRIPT_DIR / "tools" / "uber-apk-signer.jar"
    if not signer_jar.is_file():
        print("uber-apk-signer is missing; downloading the pinned Apache-2.0 release...")
        run([sys.executable, str(SCRIPT_DIR / "tools" / "download_signer.py")])
    if not signer_jar.is_file():
        die(f"APK signer was not found: {signer_jar}")

    with tempfile.TemporaryDirectory(prefix="penguin-patcher-") as temp_dir:
        work = Path(temp_dir)
        dll_path = work / "Assembly-CSharp.dll"

        with zipfile.ZipFile(input_path) as archive:
            entries = [n for n in archive.namelist() if n == "Assembly-CSharp.dll" or n.endswith("/Assembly-CSharp.dll")]
            if not entries:
                die("Assembly-CSharp.dll was not found")
            entries.sort(key=lambda n: ("assets/bin/Data/Managed/" not in n, len(n), n))
            dll_entry = entries[0]
            dll_path.write_bytes(archive.read(dll_entry))

        if mode == "offline":
            rid_map = {
                ("Windows", "AMD64"): "win-x64",
                ("Windows", "ARM64"): "win-arm64",
                ("Linux", "x86_64"): "linux-x64",
                ("Linux", "aarch64"): "linux-arm64",
                ("Darwin", "x86_64"): "osx-x64",
                ("Darwin", "arm64"): "osx-arm64",
            }
            rid = rid_map.get((platform.system(), platform.machine()))
            helper_name = "CecilPatcher.exe" if os.name == "nt" else "CecilPatcher"
            helper = SCRIPT_DIR / "tools" / "cecil-patcher" / (rid or "unsupported") / helper_name
            if not helper.is_file():
                dotnet = find_tool("dotnet")
                project = SCRIPT_DIR / "tools" / "CecilPatcher" / "CecilPatcher.csproj"
                if dotnet and project.is_file():
                    print("Self-contained CecilPatcher is missing; running the .NET project directly...")
                    helper_cmd = [dotnet, "run", "--project", str(project), "--configuration", "Release", "--"]
                else:
                    die("Offline mode needs the prebuilt self-contained CecilPatcher helper. Developers can install the .NET 8 SDK and run build_helpers.py.")
            else:
                helper_cmd = [str(helper)]

            patched_dll = work / "Assembly-CSharp.offline.dll"
            print("Patching original Assembly-CSharp.dll directly...")
            run(helper_cmd + [str(dll_path), admin_url, button_text, str(patched_dll)])
            patched_dll.replace(dll_path)

        count = 0
        for old in (
            OLD_SERVER,
            "http://192.168.240.1:8080/PenguinServer",
            "http://172.17.0.1:8080/PenguinServer",
        ):
            count = replace_dotnet_string(dll_path, old, server_url, required=False)
            if count:
                break
        if not count:
            die("No replaceable PenguinServer URL was found")
        print(f"Patched server URL ({count} occurrence(s)).")

        unsigned = work / "unsigned.apk"
        with zipfile.ZipFile(input_path) as source, zipfile.ZipFile(unsigned, "w", allowZip64=True) as target:
            patched = dll_path.read_bytes()
            for info in source.infolist():
                if info.filename.startswith("META-INF/"):
                    continue
                content = patched if info.filename == dll_entry else source.read(info.filename)
                new_info = zipfile.ZipInfo(info.filename, info.date_time)
                new_info.compress_type = info.compress_type
                new_info.comment = info.comment
                new_info.extra = info.extra
                new_info.internal_attr = info.internal_attr
                new_info.external_attr = info.external_attr
                new_info.create_system = info.create_system
                new_info.flag_bits = info.flag_bits
                target.writestr(new_info, content)

        # Sign with the Apache-2.0 uber-apk-signer tool. We intentionally skip
        # zip alignment to avoid depending on Android SDK Build Tools. Alignment
        # is optional for local installation and mainly matters for Play Store publishing.
        sign_input_dir = work / "sign-input"
        sign_output_dir = work / "sign-output"
        sign_input_dir.mkdir()
        sign_output_dir.mkdir()
        sign_input = sign_input_dir / "penguin-patched-unsigned.apk"
        shutil.copy2(unsigned, sign_input)
        run([
            java, "-jar", str(signer_jar), "--apks", str(sign_input),
            "--out", str(sign_output_dir), "--allowResign", "--skipZipAlign",
        ])
        signed_candidates = sorted(sign_output_dir.glob("*.apk"), key=lambda x: x.stat().st_mtime)
        if not signed_candidates:
            die("The signer completed but did not produce a signed APK")
        signed_apk = signed_candidates[-1]
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.unlink(missing_ok=True)
        shutil.copy2(signed_apk, output_path)

    print(f"Finished: {output_path}")
    print(f"Mode: {mode}")


if __name__ == "__main__":
    main()
