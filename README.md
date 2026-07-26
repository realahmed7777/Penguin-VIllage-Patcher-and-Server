# Requirements

## End Users

The release package includes all required patching components.

Required:

- Python 3.10+
- Java Runtime (17+ recommended)

The following are **not** required:

- Mono
- .NET Runtime
- .NET SDK
- Android SDK Build Tools
- `zipalign`
- Android SDK `apksigner`
- `keytool`

> Release packages should include the self-contained `CecilPatcher` helper and `uber-apk-signer.jar`, so end users do not need to install additional build tools.

## Developers

To build the helper from source:

- Python 3.10+
- Java Runtime (17+ recommended)
- .NET 8 SDK

---

# Project Structure

```text
penguin_patcher/
│
├── penguin_server.py
├── patch_penguin_apk.py
├── start_gui.py
├── start_quick_offline.py
│
├── install_dependencies.py
├── check_requirements.py
├── build_helpers.py
│
├── tools/
│   ├── CecilPatcher/
│   ├── cecil-patcher/
│   └── uber-apk-signer.jar
│
├── docs/
├── LICENSE
├── THIRD_PARTY_NOTICES.txt
└── LEGAL_NOTICE.txt
```

---

# Dependencies

| Component | Purpose |
|-----------|---------|
| Python | Server, GUI and orchestration |
| Mono.Cecil | Patch Unity managed assemblies (`Assembly-CSharp.dll`) |
| .NET 8 SDK | Build the self-contained Cecil patcher (developers only) |
| Java Runtime | Execute `uber-apk-signer` |
| uber-apk-signer | Sign patched APKs |

The project no longer depends on:

- Mono
- Android SDK Build Tools
- `zipalign`
- Android SDK `apksigner`
- `keytool`

---

# Building

Install the required dependencies:

```bash
python install_dependencies.py
```

Verify the environment:

```bash
python check_requirements.py
```

Build the self-contained Cecil helper:

```bash
python build_helpers.py
```

---

# Running

## Quick Offline

Launches the one-click offline setup.

```bash
python start_quick_offline.py
```

## Full GUI

Launches the complete patcher and server management interface.

```bash
python start_gui.py
```

---

# Server

The project uses a single configurable server:

`penguin_server.py`

Supported modes:

- Offline mode
- LAN multiplayer
- Online multiplayer
- Browser administration
- Offline profiles
- Registration modes

All behaviour is controlled through the server configuration.

---

# Licensing

This project's source code is licensed under the MIT License.

Bundled third-party software retains its original licenses.

This project does **not** include the Penguin Village APK or any copyrighted game assets.

See:

- LICENSE
- THIRD_PARTY_NOTICES.txt
- LEGAL_NOTICE.txt
