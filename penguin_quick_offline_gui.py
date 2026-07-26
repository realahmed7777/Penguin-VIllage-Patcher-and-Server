#!/usr/bin/env python3
"""One-button Penguin Village offline setup for Waydroid."""
from __future__ import annotations

import json
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path
from http.server import ThreadingHTTPServer

import penguin_apk_patcher_gui_modes as base

SCRIPT_DIR = Path(__file__).resolve().parent
DATA_DIR = SCRIPT_DIR / "penguin_data"
SETTINGS_FILE = DATA_DIR / "server_settings.json"
SERVER_SCRIPT = SCRIPT_DIR / "server_offline_profiles_integrated.py"
SERVER_LOG = DATA_DIR / "quick_offline_server.log"

GAME_URL = "http://192.168.240.1:8080/PenguinServer"
ADMIN_URL = "http://192.168.240.1:8081/"


def configure_offline_server() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    existing = {}
    if SETTINGS_FILE.exists():
        try:
            existing = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        except Exception:
            existing = {}
    existing.update({
        "game_host": "0.0.0.0",
        "game_port": 8080,
        "admin_host": "0.0.0.0",
        "admin_port": 8081,
        "multiplayer": "off",
        "registration": "closed",
        "allow_cidrs": [],
        "offline_profiles": True,
    })
    existing.setdefault("admin_password", "penguin-admin")
    SETTINGS_FILE.write_text(json.dumps(existing, indent=2), encoding="utf-8")


def port_is_open(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.25):
            return True
    except OSError:
        return False


def start_integrated_server() -> None:
    if port_is_open(8080) and port_is_open(8081):
        return
    SERVER_LOG.parent.mkdir(parents=True, exist_ok=True)
    log = SERVER_LOG.open("a", encoding="utf-8")
    subprocess.Popen(
        [sys.executable, str(SERVER_SCRIPT)],
        cwd=str(SCRIPT_DIR),
        stdout=log,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )


def quick_home(message: str = "") -> str:
    status = (
        '<div class="notice ok">Ready. This creates an offline-only APK and configures the integrated server automatically.</div>'
        if base.PATCH_SCRIPT.is_file() and SERVER_SCRIPT.is_file()
        else '<div class="notice error">A required patcher or server file is missing.</div>'
    )
    return f"""
<h1>🐧 Penguin Village — Instant Offline Setup</h1>
<p class="muted">Choose the original APK, then press one button. No server username or password is required.</p>
{status}{message}
<form id="patch-form" method="post" action="/patch" enctype="multipart/form-data">
  <label class="field"><span>Original Penguin Village APK</span><input type="file" name="apk" accept=".apk" required></label>
  <input type="hidden" name="mode" value="offline">
  <input type="hidden" name="server_url" value="{GAME_URL}">
  <input type="hidden" name="admin_url" value="{ADMIN_URL}">
  <input type="hidden" name="button_text" value="Web Admin">
  <input type="hidden" name="output_name" value="PenguinVillage-instant-offline.apk">
  <button id="submit-button" type="submit">Set Up Offline Game</button>
  <div id="progress" class="progress notice"><span class="spinner"></span>Configuring server and patching APK…</div>
</form>
<div class="help">
  <p><b>Automatically configured:</b> offline profiles enabled, multiplayer off, registration closed, game API on port 8080, admin page on port 8081, and password-free Web Admin.</p>
  <p class="muted">Designed for Waydroid using the host address <code>192.168.240.1</code>. Server log: <code>penguin_data/quick_offline_server.log</code>.</p>
</div>
<script>document.getElementById('patch-form').addEventListener('submit',()=>{{document.getElementById('submit-button').disabled=true;document.getElementById('progress').style.display='block';}});</script>
"""


base.home_content = quick_home


class QuickHandler(base.PatcherHandler):
    server_version = "PenguinQuickOffline/1.0"

    def handle_patch(self) -> None:
        configure_offline_server()
        start_integrated_server()
        super().handle_patch()


def main() -> None:
    configure_offline_server()
    host, port = "127.0.0.1", 8090
    server = ThreadingHTTPServer((host, port), QuickHandler)
    url = f"http://{host}:{port}/"
    print("Penguin Village Instant Offline Setup")
    print(f"Open: {url}")
    print("Press Ctrl+C to stop the setup page. The game server continues running separately.")
    threading.Thread(target=lambda: (time.sleep(0.5), webbrowser.open(url)), daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping setup page.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
