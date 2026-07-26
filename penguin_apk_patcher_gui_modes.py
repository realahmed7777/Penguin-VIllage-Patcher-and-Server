#!/usr/bin/env python3
"""
Penguin Village APK Patcher — Browser GUI

Place this file in the same folder as:
    patch_penguin_apk.sh

Run:
    python3 penguin_apk_patcher_gui.py

Then the browser opens at:
    http://127.0.0.1:8090
"""

from __future__ import annotations

import argparse
import html
import os
import shutil
import socket
import sys
import subprocess
import tempfile
import threading
import time
import urllib.parse
import uuid
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


APP_TITLE = "Penguin Village APK Patcher"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8090
MAX_UPLOAD_SIZE = 2 * 1024 * 1024 * 1024  # 2 GiB

SCRIPT_DIR = Path(__file__).resolve().parent
PATCH_SCRIPT = SCRIPT_DIR / "patch_penguin_apk_modes.py"
WORK_ROOT = Path(tempfile.gettempdir()) / "penguin-apk-patcher-gui"
WORK_ROOT.mkdir(parents=True, exist_ok=True)

# token -> absolute file path
DOWNLOADS: dict[str, Path] = {}
DOWNLOAD_NAMES: dict[str, str] = {}
DOWNLOAD_LOCK = threading.Lock()


PAGE_STYLE = """
:root {
  color-scheme: dark;
  --bg: #0b1120;
  --card: #111827;
  --card2: #172033;
  --text: #e5e7eb;
  --muted: #9ca3af;
  --accent: #60a5fa;
  --accent2: #2563eb;
  --ok: #34d399;
  --danger: #f87171;
  --border: #334155;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  font-family: Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  background: linear-gradient(145deg, #07101f, var(--bg));
  color: var(--text);
}
main {
  width: min(900px, calc(100% - 32px));
  margin: 42px auto;
}
.card {
  background: rgba(17, 24, 39, .96);
  border: 1px solid var(--border);
  border-radius: 18px;
  padding: 24px;
  box-shadow: 0 20px 70px rgba(0,0,0,.34);
}
h1 { margin: 0 0 8px; font-size: clamp(28px, 5vw, 42px); }
h2 { margin-top: 28px; }
p { line-height: 1.55; }
.muted { color: var(--muted); }
.grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 16px;
}
.field { display: block; margin: 16px 0; }
.field span {
  display: block;
  margin-bottom: 8px;
  font-weight: 700;
}
input[type="text"], input[type="file"] {
  width: 100%;
  padding: 13px 14px;
  border: 1px solid var(--border);
  border-radius: 11px;
  background: #0f172a;
  color: var(--text);
}
input[type="file"] { padding: 10px; }
button, .button {
  display: inline-block;
  border: 0;
  border-radius: 11px;
  padding: 12px 18px;
  background: var(--accent2);
  color: white;
  font-weight: 800;
  text-decoration: none;
  cursor: pointer;
}
button:hover, .button:hover { filter: brightness(1.1); }
button:disabled { opacity: .55; cursor: wait; }
.help-btn {
  display:inline-flex; align-items:center; justify-content:center;
  width:24px; height:24px; padding:0; margin-left:7px;
  border-radius:999px; background:#334155; font-size:14px;
  vertical-align:middle;
}
.help-btn:hover { background:#475569; }
.modal-backdrop {
  display:none; position:fixed; inset:0; background:rgba(0,0,0,.68);
  align-items:center; justify-content:center; padding:20px; z-index:1000;
}
.modal-backdrop.open { display:flex; }
.modal-box { width:min(620px,100%); background:#111827; border:1px solid var(--border); border-radius:16px; padding:22px; }
.modal-box h2 { margin-top:0; }
.modal-close { float:right; background:#475569; padding:8px 12px; }

.notice {
  padding: 14px;
  border: 1px solid var(--border);
  border-radius: 11px;
  background: var(--card2);
}
.ok { border-color: #176b54; }
.error { border-color: #7f1d1d; }
pre {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  max-height: 460px;
  overflow: auto;
  padding: 15px;
  border-radius: 11px;
  background: #050b16;
  border: 1px solid var(--border);
  color: #d1fae5;
}
code { color: #bfdbfe; }
.help {
  border-top: 1px solid var(--border);
  margin-top: 26px;
  padding-top: 20px;
}
.progress {
  display: none;
  margin-top: 16px;
}
.spinner {
  display: inline-block;
  width: 18px;
  height: 18px;
  margin-right: 9px;
  border: 3px solid #64748b;
  border-top-color: white;
  border-radius: 50%;
  animation: spin .8s linear infinite;
  vertical-align: -4px;
}
@keyframes spin { to { transform: rotate(360deg); } }
@media (max-width: 700px) {
  .grid { grid-template-columns: 1fr; }
  main { margin: 20px auto; }
  .card { padding: 18px; }
}
"""


def page(content: str, title: str = APP_TITLE) -> bytes:
    document = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}</title>
<style>{PAGE_STYLE}</style>
</head>
<body>
<main>
  <div class="card">
    {content}
  </div>
</main>
</body>
</html>"""
    return document.encode("utf-8")


def home_content(message: str = "") -> str:
    script_status = (
        '<div class="notice ok">Mode-aware patch script found and ready.</div>'
        if PATCH_SCRIPT.is_file()
        else f'<div class="notice error">Missing <code>{html.escape(PATCH_SCRIPT.name)}</code>.</div>'
    )
    return f"""
<h1>🐧 {APP_TITLE}</h1>
<p class="muted">Online and offline builds are patched separately.</p>
{script_status}{message}
<form id="patch-form" method="post" action="/patch" enctype="multipart/form-data">
  <label class="field"><span>Original APK <button class="help-btn" type="button" data-help="Choose a clean, unmodified Penguin Village APK. Use a fresh original APK each time you create an offline or online build.">?</button></span><input type="file" name="apk" accept=".apk" required></label>
  <div class="notice">
    <label><input type="radio" name="mode" value="offline" checked> <b>Offline mode</b> — profiles, Web Admin button, XP/level admin <button class="help-btn" type="button" data-help="Offline mode is intended for the integrated preservation server. It enables local profiles, automatic profile login, and replaces the old Visit Icebergs button with a Web Admin button.">?</button></label><br><br>
    <label><input type="radio" name="mode" value="online"> <b>Online mode</b> — server redirect only; keeps original visit feature <button class="help-btn" type="button" data-help="Online mode only changes the server address. It keeps the original visit/search behavior and expects normal game account sign-in.">?</button></label>
  </div>
  <label class="field"><span>Game server URL <button class="help-btn" type="button" data-help="The address the game uses for saves and multiplayer requests. It must end with /PenguinServer. Use your PC LAN address when the APK runs on another device.">?</button></span><input type="text" name="server_url" value="http://192.168.240.1:8080/PenguinServer" required></label>
  <div id="offline-fields">
    <label class="field"><span>Web Admin URL <button class="help-btn" type="button" data-help="The browser admin panel address opened by the replacement in-game button. Usually this is the same PC address with port 8081.">?</button></span><input type="text" name="admin_url" value="http://192.168.240.1:8081/"></label>
    <label class="field"><span>Replacement button text <button class="help-btn" type="button" data-help="The text shown on the in-game button that replaces Visit Icebergs. Keep it short because the game UI has limited space.">?</button></span><input type="text" name="button_text" value="Web Admin" maxlength="9"></label>
    <div class="notice">Offline mode replaces <b>Visit Icebergs</b> with this button and opens the Web Admin URL.</div>
  </div>
  <label class="field"><span>Output filename <button class="help-btn" type="button" data-help="The filename of the patched APK you will download. The patcher adds .apk automatically if needed.">?</button></span><input type="text" name="output_name" value="PenguinVillage-offline.apk" required></label>
  <button id="submit-button" type="submit">Patch APK</button>
  <div id="progress" class="progress notice"><span class="spinner"></span>Patching…</div>
</form>
<div class="help"><p class="muted">Offline and online APKs are independent builds. Use a clean original APK for each.</p></div>
<div id="help-modal" class="modal-backdrop" role="dialog" aria-modal="true">
  <div class="modal-box"><button type="button" class="modal-close" id="help-close">Close</button><h2>Help</h2><p id="help-text"></p></div>
</div>
<script>
const fields=document.getElementById('offline-fields');
const helpModal=document.getElementById('help-modal');
const helpText=document.getElementById('help-text');
for (const b of document.querySelectorAll('[data-help]')) b.addEventListener('click',()=>{{helpText.textContent=b.dataset.help;helpModal.classList.add('open');}});
document.getElementById('help-close').addEventListener('click',()=>helpModal.classList.remove('open'));
helpModal.addEventListener('click',e=>{{if(e.target===helpModal)helpModal.classList.remove('open');}});

const output=document.querySelector('[name=output_name]');
for (const r of document.querySelectorAll('[name=mode]')) r.addEventListener('change',()=>{{
  const off=document.querySelector('[name=mode]:checked').value==='offline';
  fields.style.display=off?'block':'none';
  output.value=off?'PenguinVillage-offline.apk':'PenguinVillage-online.apk';
}});
document.getElementById('patch-form').addEventListener('submit',()=>{{document.getElementById('submit-button').disabled=true;document.getElementById('progress').style.display='block';}});
</script>
"""


class PatcherHandler(BaseHTTPRequestHandler):
    server_version = "PenguinPatcherGUI/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args: object) -> None:
        print(f"[{self.address_string()}] {fmt % args}")

    def send_html(self, content: str, status: int = HTTPStatus.OK) -> None:
        data = page(content)
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)

        if parsed.path == "/":
            self.send_html(home_content())
            return

        if parsed.path.startswith("/download/"):
            token = parsed.path.removeprefix("/download/")
            self.serve_download(token)
            return

        self.send_error(HTTPStatus.NOT_FOUND, "Not found")

    def do_POST(self) -> None:
        if self.path != "/patch":
            self.send_error(HTTPStatus.NOT_FOUND, "Not found")
            return

        try:
            self.handle_patch()
        except Exception as exc:
            self.send_html(
                home_content(
                    '<div class="notice error"><b>Patching failed:</b><br>'
                    + html.escape(str(exc))
                    + "</div>"
                ),
                HTTPStatus.INTERNAL_SERVER_ERROR,
            )

    def handle_patch(self) -> None:
        if not PATCH_SCRIPT.is_file():
            raise RuntimeError(
                f"{PATCH_SCRIPT.name} is missing. Put it beside this GUI script."
            )

        content_length = int(self.headers.get("Content-Length", "0"))
        if content_length <= 0:
            raise RuntimeError("No upload was received.")
        if content_length > MAX_UPLOAD_SIZE:
            raise RuntimeError("The uploaded request is too large.")

        content_type = self.headers.get("Content-Type", "")
        if "multipart/form-data" not in content_type:
            raise RuntimeError("Expected a multipart form upload.")

        body = self.rfile.read(content_length)
        boundary_marker = "boundary="
        if boundary_marker not in content_type:
            raise RuntimeError("Multipart boundary is missing.")

        boundary = content_type.split(boundary_marker, 1)[1].strip().strip('"')
        delimiter = ("--" + boundary).encode("utf-8")

        fields: dict[str, str] = {}
        uploaded_filename = ""
        uploaded_data: bytes | None = None

        for part in body.split(delimiter):
            part = part.strip(b"\r\n")
            if not part or part == b"--":
                continue
            if b"\r\n\r\n" not in part:
                continue

            raw_headers, data = part.split(b"\r\n\r\n", 1)
            data = data.rstrip(b"\r\n")
            header_text = raw_headers.decode("utf-8", errors="replace")

            disposition = ""
            for line in header_text.split("\r\n"):
                if line.lower().startswith("content-disposition:"):
                    disposition = line
                    break

            if 'name="' not in disposition:
                continue

            name = disposition.split('name="', 1)[1].split('"', 1)[0]

            if 'filename="' in disposition:
                uploaded_filename = disposition.split('filename="', 1)[1].split('"', 1)[0]
                uploaded_data = data
            else:
                fields[name] = data.decode("utf-8", errors="replace")

        if not uploaded_filename or uploaded_data is None:
            raise RuntimeError("Choose an APK file.")

        mode = fields.get("mode", "offline").strip()
        server_url = fields.get("server_url", "").strip()
        admin_url = fields.get("admin_url", "").strip()
        button_text = fields.get("button_text", "Web Admin").strip()
        output_name = fields.get("output_name", "").strip()

        if mode not in {"online", "offline"}:
            raise RuntimeError("Mode must be online or offline.")

        if not (server_url.startswith("http://") or server_url.startswith("https://")):
            raise RuntimeError("The server URL must begin with http:// or https://.")
        server_url = server_url.rstrip("/")
        if not server_url.endswith("/PenguinServer"):
            raise RuntimeError("The server URL must end with /PenguinServer.")

        output_name = Path(output_name).name
        if not output_name.lower().endswith(".apk"):
            output_name += ".apk"

        job_dir = WORK_ROOT / str(uuid.uuid4())
        job_dir.mkdir(parents=True, exist_ok=False)

        input_name = Path(uploaded_filename).name or "original.apk"
        if not input_name.lower().endswith(".apk"):
            input_name += ".apk"

        input_path = job_dir / input_name
        output_path = job_dir / output_name

        with input_path.open("wb") as destination:
            destination.write(uploaded_data)

        if input_path.stat().st_size == 0:
            raise RuntimeError("The uploaded APK is empty.")

        if mode == "offline":
            if not (admin_url.startswith("http://") or admin_url.startswith("https://")):
                raise RuntimeError("The Web Admin URL must begin with http:// or https://.")
            if not button_text:
                raise RuntimeError("The replacement button text cannot be empty.")
            command = [sys.executable, str(PATCH_SCRIPT), "offline", str(input_path), server_url, admin_url, button_text, str(output_path)]
        else:
            command = [sys.executable, str(PATCH_SCRIPT), "online", str(input_path), server_url, str(output_path)]

        completed = subprocess.run(
            command,
            cwd=str(SCRIPT_DIR),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=20 * 60,
            check=False,
        )

        log = completed.stdout or "(No command output.)"

        if completed.returncode != 0 or not output_path.is_file():
            self.send_html(
                f"""
<h1>Patch failed</h1>
<div class="notice error">
  The patching command exited with status {completed.returncode}.
</div>
<pre>{html.escape(log)}</pre>
<a class="button" href="/">Try again</a>
""",
                HTTPStatus.BAD_REQUEST,
            )
            return

        token = uuid.uuid4().hex
        with DOWNLOAD_LOCK:
            DOWNLOADS[token] = output_path
            DOWNLOAD_NAMES[token] = output_name

        self.send_html(
            f"""
<h1>APK patched successfully</h1>
<div class="notice ok">
  Mode: <b>{html.escape(mode.title())}</b><br>
  Server URL: <code>{html.escape(server_url)}</code>
</div>

<p>
  <a class="button" href="/download/{token}">Download {html.escape(output_name)}</a>
</p>

<h2>Patch log</h2>
<pre>{html.escape(log)}</pre>

<p><a class="button" href="/">Patch another APK</a></p>

<div class="help">
  <p class="muted">
    The APK is signed with the patcher's local keystore. If Android reports a
    signature conflict, uninstall the previously installed build before installing
    this one.
  </p>
</div>
"""
        )

    def serve_download(self, token: str) -> None:
        with DOWNLOAD_LOCK:
            file_path = DOWNLOADS.get(token)
            filename = DOWNLOAD_NAMES.get(token)

        if not file_path or not filename or not file_path.is_file():
            self.send_error(HTTPStatus.NOT_FOUND, "Download expired or missing")
            return

        size = file_path.stat().st_size
        safe_filename = filename.replace('"', "")

        self.send_response(HTTPStatus.OK)
        self.send_header(
            "Content-Type", "application/vnd.android.package-archive"
        )
        self.send_header(
            "Content-Disposition", f'attachment; filename="{safe_filename}"'
        )
        self.send_header("Content-Length", str(size))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

        with file_path.open("rb") as source:
            shutil.copyfileobj(source, self.wfile, length=1024 * 1024)


def wait_for_server(host: str, port: int, timeout: float = 5.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with socket.create_connection((host, port), timeout=0.25):
                return True
        except OSError:
            time.sleep(0.1)
    return False


def main() -> None:
    parser = argparse.ArgumentParser(description=APP_TITLE)
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Do not open the browser automatically.",
    )
    args = parser.parse_args()

    server = ThreadingHTTPServer((args.host, args.port), PatcherHandler)
    url_host = "127.0.0.1" if args.host in {"0.0.0.0", "::"} else args.host
    url = f"http://{url_host}:{args.port}/"

    print(f"{APP_TITLE}")
    print(f"Patch script: {PATCH_SCRIPT}")
    print(f"Open: {url}")
    print("Press Ctrl+C to stop.")

    if not args.no_browser:
        def open_browser() -> None:
            if wait_for_server(url_host, args.port):
                webbrowser.open(url)
        threading.Thread(target=open_browser, daemon=True).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
