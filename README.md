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

after running the building commands,  
use 'start_quick_offline' to patch the 1.0.2 version of game apk quickly, then run the penguin_server.py server adn you can play by pressing the "new user" button in the game
 offline mode allow configuration and chear inside the game from the ice home, though require restart to apply changes

for multiplayer configuration use the 'start_gui' for an patcher that change to which ip to connect (i havent tested multiplayer to be honest, but if it work it would be self hosted)
i have ran the server on my pc host while the game on an android emulator that support 32bit games, for windows there there is an app called bluestack that have both 64 and 32bit emulators in it

for linux you can waydoid for playing the game

more details are in documentation.txt i think

consider putting the repository zip file in chatgpt to ask any question you need

The server supports:

- Offline mode
- LAN multiplayer
- Online multiplayer
- Browser administration
- Offline profiles
- Registration modes

Behavior is controlled entirely through the configuration.
offline mode caallow configured inside the game from the ice home, though require restart to apply changes
there is admin login file that contain the password and username if you want to access the admin configuration rom browser


## Licensing

This project's source code is licensed under the MIT License.

Bundled third-party software retains their original licenses.

See:

- LICENSE
- THIRD_PARTY_NOTICES.txt
- LEGAL_NOTICE.txt
