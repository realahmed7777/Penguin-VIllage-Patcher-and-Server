# README Updates

## Requirements

### End Users

The release package includes all required runtime components.

No installation of the following is required:

- Mono
- Android SDK
- Android Studio
- .NET Runtime

Only the following are required:

- Java Runtime (17+ recommended)
- Python 3.10+

> Release packages include the self-contained CecilPatcher helper and APK signing tools.

### Developers

To build the helper from source:

- Python 3.10+
- Java Runtime
- .NET 8 SDK

## Project Structure

```text
penguin_patcher/
│
├── penguin_server.py
├── start_gui.py
├── start_quick_offline.py
├── install_dependencies.py
├── check_requirements.py
├── build_helpers.py
│
├── tools/
│   ├── CecilPatcher/
│   ├── cecil-patcher/
│   └── uber-apk-signer.jar
│
├── LICENSE
├── THIRD_PARTY_NOTICES.txt
└── LEGAL_NOTICE.txt
```

## Dependencies

| Component | Purpose |
|-----------|---------|
| Python | Server and GUI |
| Mono.Cecil | Modify Assembly-CSharp.dll |
| .NET 8 | Builds the self-contained Cecil helper |
| uber-apk-signer | APK signing |

Mono and the Android SDK are no longer required.

## Building

```bash
python install_dependencies.py
python check_requirements.py
python build_helpers.py
```

## Running

### Quick Offline

```bash
python start_quick_offline.py
```

### Full GUI

```bash
python start_gui.py
```

## Server

The project uses a single unified server:

- `penguin_server.py`

The server supports:

- Offline mode
- LAN multiplayer
- Online multiplayer
- Browser administration
- Offline profiles
- Registration modes

Behavior is controlled entirely through the configuration.

## Licensing

This project's source code is licensed under the MIT License.

Bundled third-party software retains their original licenses.

See:

- LICENSE
- THIRD_PARTY_NOTICES.txt
- LEGAL_NOTICE.txt
