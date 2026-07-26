#!/usr/bin/env python3
"""
Penguin Village preservation server.

Features
--------
- Persistent multi-account saves
- Multiplayer modes: off, lan, online
- Closed or open registration
- Optional IP/CIDR allowlist
- Player search and iceberg visiting
- Visitor-action queue
- Browser admin panel with Basic Authentication
- Create accounts, reset passwords, edit gold/silver, backups
- Automatic migration from player_data.json

Security model
--------------
The original game client does not send a modern API token with every request.
For that reason, the safest online setup is:

    --multiplayer online --registration closed --allow-cidr YOUR_IP/32

With closed registration, accounts can only be created from the admin website.
Players then use the game's Sign In screen with the username and password you
created for them.

Examples
--------
Local/LAN server:
    python3 server_multiplayer.py \
      --multiplayer lan \
      --registration closed \
      --admin-password "change-this"

Single-player only:
    python3 server_multiplayer.py --multiplayer off

Online with explicit allowed addresses:
    python3 server_multiplayer.py \
      --multiplayer online \
      --registration closed \
      --allow-cidr 203.0.113.25/32 \
      --allow-cidr 198.51.100.0/24 \
      --admin-host 127.0.0.1 \
      --admin-password "change-this"

Environment variables are also supported:
    GAME_HOST, GAME_PORT, ADMIN_HOST, ADMIN_PORT, ADMIN_PASSWORD,
    MULTIPLAYER_MODE, REGISTRATION_MODE
"""

from __future__ import annotations

import argparse
import copy
import html
import ipaddress
import json
import os
import secrets
import shutil
import threading
import time
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, urlparse


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "penguin_data"
PLAYERS_DIR = DATA_DIR / "players"
BACKUPS_DIR = DATA_DIR / "backups"
INDEX_FILE = DATA_DIR / "accounts.json"
LEGACY_FILE = BASE_DIR / "player_data.json"
GAME_PATH = "/PenguinServer"
LOCK = threading.RLock()
CONFIG: dict[str, Any] = {}
SETTINGS_FILE = DATA_DIR / "server_settings.json"
ACTIVE_PROFILE_FILE = DATA_DIR / "active_profile.json"
ADMIN_LOGIN_FILE = BASE_DIR / "ADMIN_LOGIN.txt"

EXPERIENCE_LEVELS = [
    (1, 0, "Novice"),
    (2, 200, "Pengoo Acolyte"),
    (3, 400, "Apprentice"),
    (4, 800, "Pengoo Keeper"),
    (5, 1500, "Pengoo Boss"),
    (6, 2500, "Iceberg Expert"),
    (7, 5000, "Pengoo Connoisseur"),
    (8, 10000, "Iceberg Master"),
    (9, 16000, "Pengoo Royalty"),
    (10, 25000, "Iceberg Virtuoso"),
    (11, 40000, "Pengoo Guru"),
    (12, 60000, "Iceberg Wizard"),
    (13, 100000, "Pengoo Blackbelt"),
    (14, 150000, "Icemaster"),
    (15, 220000, "Berglord"),
    (16, 300000, "Pengoo Wrangler"),
    (17, 400000, "Iceberg Monarch"),
    (18, 525000, "Pengoo Monarch"),
    (19, 750000, "Iceberg Emperor"),
    (20, 1000000, "Pengoo Emperor"),
    (21, 1400000, "Igloo Master"),
    (22, 2000000, "Igloo Grandmaster"),
    (23, 2500000, "Igloo Royalty"),
    (24, 3000000, "Igloo Monarch"),
    (25, 4000000, "Igloo Emperor"),
    (26, 5000000, "Igloo Super Emperor"),
    (27, 7000000, "Igloo Mega Emperor"),
    (28, 10000000, "Igloo Uber Emperor"),
    (29, 12500000, "Igloo Pinnacle Emperor"),
    (30, 20000000, "Grand Igloo Universal Emperor"),
]

def experience_level(exp_points: int) -> tuple[int, int, str]:
    points = max(0, safe_int(exp_points))
    result = EXPERIENCE_LEVELS[0]
    for level in EXPERIENCE_LEVELS:
        if points < level[1]:
            break
        result = level
    return result

def experience_for_level(level_number: int) -> int:
    level_number = max(1, min(30, safe_int(level_number, 1)))
    return EXPERIENCE_LEVELS[level_number - 1][1]
SAVE_FORMAT = "penguin-village-save"
SAVE_VERSION = 1

COLLECTION_BY_TYPE = {
    "ItemVO": "items",
    "PenguinVO": "penguins",
    "PlayerAwardVO": "playerAwards",
    "IcebergVO": "icebergs",
    "NewsItemVO": "newsItems",
    "AmbienceVO": "ambiences",
}

ID_FIELD_BY_TYPE = {
    "ItemVO": "itemID",
    "PenguinVO": "penguinID",
    "PlayerAwardVO": "playerAwardID",
    "IcebergVO": "icebergID",
    "NewsItemVO": "newsItemID",
    "AmbienceVO": "ambienceID",
    "PenguinGiftVO": "playerPenguinID",
    "PenguinAwardVO": "playerPenguinID",
    "MailVO": "mailID",
    "ReferralVO": "referralID",
    "LikeVO": "likeID",
    "MinigameScoreVO": "scoreID",
    "ReceiptVO": "receiptID",
    "VisitorActionVO": "visitorActionID",
}


def now_text() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:16]}"


def new_password() -> str:
    return secrets.token_urlsafe(9)


def atomic_write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    with temp.open("w", encoding="utf-8") as file:
        json.dump(value, file, ensure_ascii=False, indent=2)
        file.flush()
        os.fsync(file.fileno())
    temp.replace(path)


def read_json(path: Path, default: Any) -> Any:
    try:
        with path.open("r", encoding="utf-8") as file:
            return json.load(file)
    except (FileNotFoundError, OSError, json.JSONDecodeError):
        return copy.deepcopy(default)


def get_active_profile_id() -> str:
    state = read_json(ACTIVE_PROFILE_FILE, {})
    player_id = str(state.get("player_id", "")).strip() if isinstance(state, dict) else ""
    if player_id and load_player(player_id):
        return player_id

    players = list_players()
    if players:
        player_id = players[0]["id"]
        atomic_write_json(ACTIVE_PROFILE_FILE, {"player_id": player_id})
        return player_id
    return ""


def set_active_profile(player_id: str) -> bool:
    if not load_player(player_id):
        return False
    atomic_write_json(ACTIVE_PROFILE_FILE, {"player_id": player_id})
    return True


def make_export_package(player: dict[str, Any]) -> dict[str, Any]:
    return {
        "format": SAVE_FORMAT,
        "version": SAVE_VERSION,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "profile_name": str(player.get("username", "Local Profile")),
        "player": player,
    }


def import_export_package(payload: Any, *, replace_player_id: str = "") -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("Save file must contain a JSON object")

    if payload.get("format") == SAVE_FORMAT:
        version = safe_int(payload.get("version"), 0)
        if version != SAVE_VERSION:
            raise ValueError(f"Unsupported save version: {version}")
        raw_player = payload.get("player")
    else:
        # Also accept a raw player JSON export for compatibility.
        raw_player = payload

    if not isinstance(raw_player, dict):
        raise ValueError("Save file does not contain valid player data")

    imported = copy.deepcopy(raw_player)
    if replace_player_id:
        existing = load_player(replace_player_id)
        if not existing:
            raise ValueError("The profile selected for replacement no longer exists")
        imported["id"] = replace_player_id
        imported["password"] = existing.get("password", "localpass")
        imported["_server"] = existing.get("_server", {})
    else:
        imported["id"] = new_id("player")
        imported["password"] = new_password()
        imported.setdefault("_server", {})
        imported["_server"]["importedAt"] = now_text()

    imported = normalize_player(imported)
    save_player(imported)
    return imported


def make_players_bundle(player_ids: list[str]) -> dict[str, Any]:
    selected_players = []
    seen = set()
    for player_id in player_ids:
        if player_id in seen:
            continue
        seen.add(player_id)
        player = load_player(player_id)
        if player:
            selected_players.append(make_export_package(player))
    return {
        "format": "penguin-village-players",
        "version": 1,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "players": selected_players,
    }


def import_players_bundle(payload: Any) -> list[dict[str, Any]]:
    if not isinstance(payload, dict) or payload.get("format") != "penguin-village-players":
        raise ValueError("Not a Penguin Village players bundle")
    packages = payload.get("players")
    if not isinstance(packages, list):
        raise ValueError("Players bundle is missing its players list")
    imported = []
    backup_all()
    for package in packages:
        imported.append(import_export_package(package))
    return imported


def exportable_settings() -> dict[str, Any]:
    return {
        "format": "penguin-village-server-config",
        "version": 1,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "settings": {
            "game_host": CONFIG["game_host"],
            "game_port": CONFIG["game_port"],
            "admin_host": CONFIG["admin_host"],
            "admin_port": CONFIG["admin_port"],
            "multiplayer": CONFIG["multiplayer"],
            "registration": CONFIG["registration"],
            "allow_cidrs": [str(network) for network in CONFIG["allow_networks"]],
            "offline_profiles": bool(CONFIG.get("offline_profiles", True)),
        },
    }


def apply_imported_settings(payload: Any) -> None:
    if not isinstance(payload, dict):
        raise ValueError("Configuration must be a JSON object")
    settings = payload.get("settings", payload)
    if not isinstance(settings, dict):
        raise ValueError("Configuration settings must be an object")
    multiplayer = str(settings.get("multiplayer", CONFIG["multiplayer"]))
    registration = str(settings.get("registration", CONFIG["registration"]))
    if multiplayer not in {"off", "lan", "online"}:
        raise ValueError("Invalid multiplayer mode")
    if registration not in {"closed", "lan", "open"}:
        raise ValueError("Invalid registration mode")
    networks = []
    for entry in settings.get("allow_cidrs", []):
        if str(entry).strip():
            networks.append(ipaddress.ip_network(str(entry).strip(), strict=False))
    game_port = safe_int(settings.get("game_port"), CONFIG["game_port"])
    admin_port = safe_int(settings.get("admin_port"), CONFIG["admin_port"])
    if not (1 <= game_port <= 65535 and 1 <= admin_port <= 65535):
        raise ValueError("Ports must be between 1 and 65535")
    CONFIG.update({
        "game_host": str(settings.get("game_host", CONFIG["game_host"])) or "0.0.0.0",
        "game_port": game_port,
        "admin_host": str(settings.get("admin_host", CONFIG["admin_host"])) or "0.0.0.0",
        "admin_port": admin_port,
        "multiplayer": multiplayer,
        "registration": registration,
        "allow_networks": networks,
        "offline_profiles": bool(settings.get("offline_profiles", True)),
    })
    save_server_settings()


def create_player(
    username: str | None = None,
    password: str | None = None,
    player_id: str | None = None,
) -> dict[str, Any]:
    pid = player_id or new_id("player")
    username = (username or f"Pengoo{secrets.randbelow(9000) + 1000}").strip()
    password = password or new_password()
    iceberg_id = new_id("iceberg")
    now = now_text()

    return {
        "id": pid,
        "password": password,
        "username": username,
        "identity": {
            "playerID": pid,
            "username": username,
            "fullName": "",
            "email": "",
            "expPts": 0,
            "totalLikes": 0,
            "totalReferrals": 0,
            "avatar": 0,
            "fbID": "",
            "fbName": "",
            "groupName": "",
            "groupJoinTime": "",
            "visitOff": 0,
        },
        "dateJoined": now,
        "lastCheckin": now,
        "daysRow": 1,
        "freePull": 0,
        "gold": 100,
        "silver": 1000,
        "expPts": 0,
        "platform": "Android",
        "currIcebergID": iceberg_id,
        "referredBy": "",
        "currDate": now,
        "penguins": [],
        "playerAwards": [],
        "items": [],
        "icebergs": [{
            "playerID": pid,
            "icebergID": iceberg_id,
            "displayName": f"{username}'s Iceberg",
            "iceColor": "",
            "lastIceColored": now,
            "iglooColor": "",
            "lastIglooColored": now,
            "lastCleaned": now,
            "fireType": 0,
            "fireLastFed": now,
            "fireXPos": 0.0,
            "fireZPos": 0.0,
            "numLikes": 0,
            "ambience": "",
        }],
        "newsItems": [],
        "ambiences": [],
        "_server": {
            "createdAt": now,
            "updatedAt": now,
            "visitorActions": [],
            "extra": {},
        },
    }


def normalize_player(player: dict[str, Any]) -> dict[str, Any]:
    pid = str(player.get("id") or new_id("player"))
    player["id"] = pid
    player.setdefault("password", new_password())
    player.setdefault("username", f"Pengoo{secrets.randbelow(9000) + 1000}")

    identity = player.get("identity")
    if not isinstance(identity, dict):
        identity = {}
        player["identity"] = identity

    identity.setdefault("playerID", pid)
    identity.setdefault("username", player["username"])
    identity.setdefault("fullName", "")
    identity.setdefault("email", "")
    identity.setdefault("expPts", safe_int(player.get("expPts")))
    identity.setdefault("totalLikes", 0)
    identity.setdefault("totalReferrals", 0)
    identity.setdefault("avatar", 0)
    identity.setdefault("fbID", "")
    identity.setdefault("fbName", "")
    identity.setdefault("groupName", "")
    identity.setdefault("groupJoinTime", "")
    identity.setdefault("visitOff", 0)

    player["username"] = str(identity.get("username") or player["username"])

    for key in ("penguins", "playerAwards", "items", "icebergs", "newsItems", "ambiences"):
        if not isinstance(player.get(key), list):
            player[key] = []

    now = now_text()
    player.setdefault("dateJoined", now)
    player.setdefault("lastCheckin", now)
    player.setdefault("daysRow", 1)
    player.setdefault("freePull", 0)
    player.setdefault("gold", 100)
    player.setdefault("silver", 1000)
    player.setdefault("expPts", 0)
    player.setdefault("platform", "Android")
    player.setdefault("referredBy", "")
    player.setdefault("currDate", now)

    if not player["icebergs"]:
        iceberg_id = new_id("iceberg")
        player["icebergs"] = [{
            "playerID": pid,
            "icebergID": iceberg_id,
            "displayName": f"{player['username']}'s Iceberg",
            "iceColor": "",
            "lastIceColored": now,
            "iglooColor": "",
            "lastIglooColored": now,
            "lastCleaned": now,
            "fireType": 0,
            "fireLastFed": now,
            "fireXPos": 0.0,
            "fireZPos": 0.0,
            "numLikes": 0,
            "ambience": "",
        }]
        player["currIcebergID"] = iceberg_id

    valid_ids = {
        str(x.get("icebergID"))
        for x in player["icebergs"]
        if isinstance(x, dict) and x.get("icebergID")
    }
    if str(player.get("currIcebergID")) not in valid_ids:
        player["currIcebergID"] = player["icebergs"][0]["icebergID"]

    server = player.get("_server")
    if not isinstance(server, dict):
        server = {}
        player["_server"] = server
    server.setdefault("createdAt", player.get("dateJoined", now))
    server["updatedAt"] = now
    server.setdefault("visitorActions", [])
    server.setdefault("extra", {})

    return player


def public_player(player: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(player)
    result.pop("_server", None)
    return result


def safe_filename(value: str) -> str:
    return "".join(ch for ch in value if ch.isalnum() or ch in "-_.")


def player_path(player_id: str) -> Path:
    return PLAYERS_DIR / f"{safe_filename(player_id)}.json"


def load_index() -> dict[str, Any]:
    index = read_json(INDEX_FILE, {"version": 3, "players": {}})
    if not isinstance(index, dict):
        index = {"version": 3, "players": {}}
    if not isinstance(index.get("players"), dict):
        index["players"] = {}
    index["version"] = 3
    return index


def save_index(index: dict[str, Any]) -> None:
    atomic_write_json(INDEX_FILE, index)


def save_player(player: dict[str, Any]) -> None:
    with LOCK:
        player = normalize_player(player)
        atomic_write_json(player_path(player["id"]), player)
        index = load_index()
        index["players"][player["id"]] = {
            "username": player.get("username", ""),
            "usernameLower": str(player.get("username", "")).casefold(),
            "groupName": player.get("identity", {}).get("groupName", ""),
            "createdAt": player["_server"].get("createdAt", now_text()),
            "updatedAt": now_text(),
        }
        save_index(index)


def load_player(player_id: str) -> dict[str, Any] | None:
    with LOCK:
        path = player_path(player_id)
        if not path.exists():
            return None
        player = read_json(path, None)
        if not isinstance(player, dict):
            return None
        player = normalize_player(player)
        save_player(player)
        return player


def list_players() -> list[dict[str, Any]]:
    index = load_index()
    players = []
    for player_id in list(index["players"].keys()):
        player = load_player(player_id)
        if player:
            players.append(player)
    players.sort(key=lambda p: str(p.get("username", "")).casefold())
    return players


def username_exists(username: str, excluding: str = "") -> bool:
    key = username.casefold()
    return any(
        p["id"] != excluding
        and str(p.get("username", "")).casefold() == key
        for p in list_players()
    )


def find_by_credentials(username: str, password: str) -> dict[str, Any] | None:
    username_key = username.casefold()
    for player in list_players():
        names = {
            str(player.get("username", "")).casefold(),
            str(player.get("identity", {}).get("username", "")).casefold(),
        }
        if username_key in names and secrets.compare_digest(
            str(player.get("password", "")), password
        ):
            return player
    return None


def find_by_iceberg(iceberg_id: str) -> dict[str, Any] | None:
    for player in list_players():
        for iceberg in player.get("icebergs", []):
            if isinstance(iceberg, dict) and str(iceberg.get("icebergID")) == iceberg_id:
                return player
    return None


def first(form: dict[str, list[str]], key: str, default: str = "") -> str:
    values = form.get(key)
    return values[0] if values else default


def client_ip(handler: BaseHTTPRequestHandler) -> ipaddress._BaseAddress:
    raw = handler.client_address[0]
    try:
        return ipaddress.ip_address(raw)
    except ValueError:
        return ipaddress.ip_address("127.0.0.1")


def address_allowed(handler: BaseHTTPRequestHandler, *, multiplayer: bool = False) -> bool:
    ip = client_ip(handler)

    if ip.is_loopback:
        return True

    allowlist = CONFIG["allow_networks"]
    if allowlist and not any(ip in network for network in allowlist):
        return False

    if not multiplayer:
        return True

    mode = CONFIG["multiplayer"]
    if mode == "off":
        return False
    if mode == "lan":
        return ip.is_private or ip.is_link_local
    return True  # online


def search_identities(
    *,
    name: str = "",
    group: str = "",
    requester_id: str = "",
) -> list[dict[str, Any]]:
    name_key = name.casefold().strip()
    group_key = group.casefold().strip()
    results: list[dict[str, Any]] = []

    for player in list_players():
        if player["id"] == requester_id:
            continue

        identity = copy.deepcopy(player.get("identity", {}))
        username = str(identity.get("username") or player.get("username", ""))
        group_name = str(identity.get("groupName", ""))

        if name_key and name_key not in username.casefold():
            continue
        if group_key and group_key not in group_name.casefold():
            continue
        if safe_int(identity.get("visitOff"), 0) != 0:
            continue

        identity["playerID"] = player["id"]
        identity["username"] = username
        results.append(identity)

    return results


def infer_id_field(vo_type: str, obj: dict[str, Any]) -> str:
    if vo_type in ID_FIELD_BY_TYPE:
        return ID_FIELD_BY_TYPE[vo_type]
    for key in obj:
        if key != "playerID" and key.endswith("ID"):
            return key
    stem = vo_type.removesuffix("VO")
    return stem[:1].lower() + stem[1:] + "ID"


def upsert(collection: list[dict[str, Any]], obj: dict[str, Any], id_field: str) -> None:
    object_id = obj.get(id_field)
    if object_id:
        for index, existing in enumerate(collection):
            if isinstance(existing, dict) and existing.get(id_field) == object_id:
                merged = copy.deepcopy(existing)
                merged.update(copy.deepcopy(obj))
                collection[index] = merged
                return
    collection.append(copy.deepcopy(obj))


def remove_object(collection: list[dict[str, Any]], obj: dict[str, Any], id_field: str) -> bool:
    object_id = obj.get(id_field)
    before = len(collection)
    collection[:] = [
        existing
        for existing in collection
        if not (
            isinstance(existing, dict)
            and existing.get(id_field) == object_id
        )
    ]
    return len(collection) != before


def authenticate_form(form: dict[str, list[str]]) -> dict[str, Any] | None:
    # Offline profile mode deliberately ignores the player ID/password sent by
    # the old game. Every request is attached to the profile currently selected
    # in the admin panel. This is required because the game may retain an ID
    # from an older installation or send save requests before a fresh login.
    if CONFIG.get("offline_profiles"):
        active_id = get_active_profile_id()
        if not active_id:
            return None

        # Refuse a save that explicitly belongs to a different profile. This
        # prevents the old in-memory profile from overwriting the newly selected
        # profile during a switch.
        submitted_id = (
            first(form, "id")
            or first(form, "playerID")
            or first(form, "PlayerID")
        ).strip()
        if submitted_id and submitted_id != active_id:
            print(
                f"BLOCKED PROFILE MISMATCH submitted={submitted_id} "
                f"active={active_id}"
            )
            return None

        return load_player(active_id)

    player_id = first(form, "id")
    password = first(form, "pass") or first(form, "password")
    if not player_id:
        return None

    player = load_player(player_id)
    if not player:
        return None

    # Older game requests sometimes omit the password after local login.
    if password and not secrets.compare_digest(str(player.get("password", "")), password):
        return None

    return player


def save_vo(owner: dict[str, Any], vo_type: str, obj: dict[str, Any]) -> str:
    if vo_type == "PlayerVO":
        protected = {
            "penguins", "playerAwards", "items", "icebergs",
            "newsItems", "ambiences", "_server", "id", "password",
        }
        for key, value in obj.items():
            if key not in protected and value is not None:
                owner[key] = copy.deepcopy(value)

        if isinstance(obj.get("identity"), dict):
            requested_username = str(obj["identity"].get("username", "")).strip()
            if requested_username and not username_exists(requested_username, owner["id"]):
                owner["identity"].update(obj["identity"])
                owner["username"] = requested_username
            else:
                safe_identity = dict(obj["identity"])
                safe_identity.pop("username", None)
                owner["identity"].update(safe_identity)

        save_player(owner)
        return owner["id"]

    id_field = infer_id_field(vo_type, obj)
    object_id = obj.get(id_field)
    if object_id in (None, "", "0"):
        object_id = new_id(vo_type.removesuffix("VO").lower() or "object")
        obj[id_field] = object_id

    obj.setdefault("playerID", owner["id"])

    collection_name = COLLECTION_BY_TYPE.get(vo_type)
    if collection_name:
        collection = owner.setdefault(collection_name, [])
    else:
        collection = owner["_server"]["extra"].setdefault(vo_type, [])

    upsert(collection, obj, id_field)
    save_player(owner)
    return str(object_id)


def delete_vo(owner: dict[str, Any], vo_type: str, obj: dict[str, Any]) -> bool:
    id_field = infer_id_field(vo_type, obj)
    collection_name = COLLECTION_BY_TYPE.get(vo_type)
    if collection_name:
        collection = owner.setdefault(collection_name, [])
    else:
        collection = owner["_server"]["extra"].setdefault(vo_type, [])

    removed = remove_object(collection, obj, id_field)
    if removed:
        save_player(owner)
    return removed


def add_visitor_action(sender: dict[str, Any], vo_type: str, obj: dict[str, Any]) -> str:
    target_id = str(
        obj.get("targetPlayerID")
        or obj.get("toPlayerID")
        or obj.get("ownerID")
        or ""
    )
    target = load_player(target_id) if target_id else None

    if not target:
        iceberg_id = str(obj.get("icebergID") or obj.get("targetIcebergID") or "")
        target = find_by_iceberg(iceberg_id) if iceberg_id else None

    if not target:
        candidate = str(obj.get("playerID") or "")
        if candidate and candidate != sender["id"]:
            target = load_player(candidate)

    if not target:
        raise ValueError("Could not determine target player")

    id_field = infer_id_field(vo_type, obj)
    action_id = obj.get(id_field) or new_id("visit")
    obj[id_field] = action_id
    obj.setdefault("visitorID", sender["id"])
    obj.setdefault("visitorName", sender.get("username", ""))
    obj["_voType"] = vo_type
    obj["_createdAt"] = now_text()

    target["_server"]["visitorActions"].append(copy.deepcopy(obj))

    if vo_type == "LikeVO" or "like" in vo_type.casefold():
        target["identity"]["totalLikes"] = safe_int(
            target["identity"].get("totalLikes")
        ) + 1
        iceberg_id = str(obj.get("icebergID") or target.get("currIcebergID", ""))
        for iceberg in target.get("icebergs", []):
            if str(iceberg.get("icebergID")) == iceberg_id:
                iceberg["numLikes"] = safe_int(iceberg.get("numLikes")) + 1
                break

    save_player(target)
    return str(action_id)


def backup_all() -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    destination = BACKUPS_DIR / f"backup-{stamp}"
    destination.mkdir(parents=True, exist_ok=True)

    if INDEX_FILE.exists():
        shutil.copy2(INDEX_FILE, destination / INDEX_FILE.name)
    for source in PLAYERS_DIR.glob("*.json"):
        shutil.copy2(source, destination / source.name)

    return destination


def migrate_legacy() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    PLAYERS_DIR.mkdir(parents=True, exist_ok=True)
    BACKUPS_DIR.mkdir(parents=True, exist_ok=True)

    if load_index()["players"]:
        return

    if LEGACY_FILE.exists():
        legacy = read_json(LEGACY_FILE, None)
        if isinstance(legacy, dict):
            player = normalize_player(legacy)
            save_player(player)
            backup = BACKUPS_DIR / f"legacy-player_data-{int(time.time())}.json"
            shutil.copy2(LEGACY_FILE, backup)
            print(f"Migrated existing account: {player['username']} ({player['id']})")
            print(f"Legacy backup: {backup}")
            return

    player = create_player("LocalPlayer", "localpass", "local-player-1")
    save_player(player)
    print("Created initial account: LocalPlayer / localpass")


class BaseHandler(BaseHTTPRequestHandler):
    server_version = "PenguinVillagePreservation/3.1"

    def log_message(self, fmt: str, *args: Any) -> None:
        print(f"{self.client_address[0]} - {fmt % args}")

    def send_bytes(
        self,
        data: bytes,
        *,
        status: int = 200,
        content_type: str = "text/plain; charset=utf-8",
        headers: dict[str, str] | None = None,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if headers:
            for key, value in headers.items():
                self.send_header(key, value)
        self.end_headers()
        self.wfile.write(data)

    def send_text(
        self,
        text: str,
        *,
        status: int = 200,
        content_type: str = "text/plain; charset=utf-8",
        headers: dict[str, str] | None = None,
    ) -> None:
        self.send_bytes(
            text.encode("utf-8"),
            status=status,
            content_type=content_type,
            headers=headers,
        )

    def send_json(self, value: Any, *, status: int = 200) -> None:
        self.send_text(
            json.dumps(value, ensure_ascii=False, separators=(",", ":")),
            status=status,
            content_type="application/json; charset=utf-8",
        )

    def read_form(self) -> dict[str, list[str]]:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        raw = self.rfile.read(length).decode("utf-8", errors="replace")
        return parse_qs(raw, keep_blank_values=True)


class GameHandler(BaseHandler):
    def valid_path(self) -> bool:
        return urlparse(self.path).path.rstrip("/") == GAME_PATH

    def do_GET(self) -> None:
        if not self.valid_path():
            self.send_json({"error": "not found"}, status=404)
            return
        if not address_allowed(self):
            self.send_text("Forbidden", status=403)
            return

        parsed = urlparse(self.path)
        query = parse_qs(parsed.query, keep_blank_values=True)
        requester_id = first(query, "id")

        if "name" in query or "groups" in query:
            if not address_allowed(self, multiplayer=True):
                self.send_json([])
                return
            requester = load_player(requester_id)
            if not requester:
                self.send_text("Unknown player", status=403)
                return

            if "name" in query:
                self.send_json(search_identities(
                    name=first(query, "name"),
                    requester_id=requester_id,
                ))
            else:
                self.send_json(search_identities(
                    group=first(query, "groups"),
                    requester_id=requester_id,
                ))
            return

        target_id = (
            first(query, "playerID")
            or first(query, "targetID")
            or requester_id
        )

        # In offline-profile mode, a normal account-load request must return
        # the profile selected in the admin panel, even when the game still
        # asks for the ID cached from the previously used profile.
        #
        # Explicit targetID/playerID requests are left alone because those may
        # represent visiting another player rather than loading the local save.
        if CONFIG.get("offline_profiles") and not (
            first(query, "playerID") or first(query, "targetID")
        ):
            active_id = get_active_profile_id()
            if active_id:
                target_id = active_id
                requester_id = active_id

        # Loading another player's account is multiplayer.
        if requester_id and target_id != requester_id:
            if not address_allowed(self, multiplayer=True):
                self.send_text("Multiplayer disabled", status=403)
                return
            if not load_player(requester_id):
                self.send_text("Unknown player", status=403)
                return

        player = load_player(target_id)
        if not player:
            self.send_text("Invalid player", status=404)
            return

        self.send_json(public_player(player))

    def do_POST(self) -> None:
        if not self.valid_path():
            self.send_json({"error": "not found"}, status=404)
            return
        if not address_allowed(self):
            self.send_text("Forbidden", status=403)
            return

        form = self.read_form()
        method = first(form, "method")
        custom_op = first(form, "customOp")

        print(f"GAME {self.client_address[0]} method={method} custom={custom_op}")

        if first(form, "NewPlayer").lower() == "true":
            if CONFIG.get("offline_profiles"):
                active_id = get_active_profile_id()
                player = load_player(active_id) if active_id else None
                if not player:
                    player = create_player()
                    player["username"] = "Local Profile"
                    player.setdefault("identity", {})["username"] = "Local Profile"
                    save_player(player)
                    set_active_profile(player["id"])
                    print(f"Created default offline profile: {player['id']}")
                self.send_json(public_player(player))
                return

            if CONFIG["registration"] == "closed":
                self.send_text(
                    "Registration is closed. Ask the server administrator to create an account.",
                    status=403,
                )
                return

            if CONFIG["registration"] == "lan" and not (
                client_ip(self).is_loopback
                or client_ip(self).is_private
                or client_ip(self).is_link_local
            ):
                self.send_text("Registration is LAN-only", status=403)
                return

            player = create_player()
            save_player(player)
            print(
                f"Created account: {player['username']} / "
                f"{player['password']} ({player['id']})"
            )
            self.send_json(public_player(player))
            return

        if method == "custom" and custom_op == "SignIn":
            if CONFIG.get("offline_profiles"):
                active_id = get_active_profile_id()
                player = load_player(active_id) if active_id else None
            else:
                username = first(form, "username")
                password = first(form, "password")
                player = find_by_credentials(username, password)

            if not player:
                self.send_text("No active local profile" if CONFIG.get("offline_profiles") else "Invalid username or password", status=403)
                return
            self.send_json(public_player(player))
            return

        owner = authenticate_form(form)
        if not owner:
            self.send_text("Unknown or unauthenticated player", status=403)
            return

        if method == "custom":
            if custom_op == "Username":
                username = (first(form, "Username") or first(form, "username")).strip()
                if not username:
                    self.send_text("false")
                    return
                if username_exists(username, owner["id"]):
                    self.send_text("false")
                    return
                owner["username"] = username
                owner["identity"]["username"] = username
                save_player(owner)
                self.send_text("true")
                return

            if custom_op == "Password":
                password = first(form, "Password") or first(form, "password")
                if password:
                    owner["password"] = password
                    save_player(owner)
                    self.send_text("true")
                else:
                    self.send_text("false")
                return

            if custom_op == "Group":
                group = first(form, "Group")
                owner["identity"]["groupName"] = group
                save_player(owner)
                self.send_text("true")
                return

            if custom_op == "FBToIdentity":
                self.send_json([])
                return

            self.send_text("")
            return

        if method in {"save", "delete", "visit"}:
            vo_type = first(form, "voType")
            body = first(form, "voBody")

            if not vo_type or not body:
                self.send_text("Missing voType or voBody", status=400)
                return

            try:
                obj = json.loads(body)
            except json.JSONDecodeError:
                self.send_text("Invalid JSON", status=400)
                return

            if not isinstance(obj, dict):
                self.send_text("voBody must be an object", status=400)
                return

            if method == "visit":
                if not address_allowed(self, multiplayer=True):
                    self.send_text("Multiplayer disabled", status=403)
                    return
                try:
                    action_id = add_visitor_action(owner, vo_type, obj)
                except ValueError as error:
                    self.send_text(str(error), status=400)
                    return
                self.send_text(action_id)
                return

            if method == "save":
                object_id = save_vo(owner, vo_type, obj)
                self.send_text(object_id)
                return

            self.send_text("true" if delete_vo(owner, vo_type, obj) else "false")
            return

        # Some builds poll queued visitor actions through a request without voBody.
        if method in {"getVisitors", "visitorActions"}:
            if not address_allowed(self, multiplayer=True):
                self.send_json([])
                return
            actions = copy.deepcopy(owner["_server"]["visitorActions"])
            owner["_server"]["visitorActions"] = []
            save_player(owner)
            self.send_json(actions)
            return

        self.send_text("")


def admin_authorized(handler: BaseHTTPRequestHandler) -> bool:
    # Offline preservation mode is intentionally password-free.
    if CONFIG.get("offline_profiles"):
        return True
    expected = CONFIG["admin_password"]
    header = handler.headers.get("Authorization", "")
    if not header.startswith("Basic "):
        return False

    import base64

    try:
        decoded = base64.b64decode(header[6:]).decode("utf-8")
        username, password = decoded.split(":", 1)
    except Exception:
        return False

    return (
        secrets.compare_digest(username, "admin")
        and secrets.compare_digest(password, expected)
    )


def save_server_settings() -> None:
    """Save settings that can be changed from the admin website."""
    atomic_write_json(SETTINGS_FILE, {
        "game_host": CONFIG["game_host"],
        "game_port": CONFIG["game_port"],
        "admin_host": CONFIG["admin_host"],
        "admin_port": CONFIG["admin_port"],
        "admin_password": CONFIG["admin_password"],
        "multiplayer": CONFIG["multiplayer"],
        "registration": CONFIG["registration"],
        "allow_cidrs": [str(network) for network in CONFIG["allow_networks"]],
        "offline_profiles": bool(CONFIG.get("offline_profiles", False)),
    })



def write_admin_login_file() -> None:
    """Write the current local admin login in a simple text file."""
    content = (
        "Penguin Village Web Admin login\n"
        "================================\n"
        "Username: admin\n"
        f"Password: {CONFIG.get('admin_password', 'penguin-admin')}\n"
        f"Admin URL: http://127.0.0.1:{CONFIG.get('admin_port', 8081)}/\n\n"
        "This file contains the password in plain text. Keep it private.\n"
    )
    ADMIN_LOGIN_FILE.write_text(content, encoding="utf-8")

def selected(current: str, candidate: str) -> str:
    return " selected" if current == candidate else ""


def page_template(title: str, body: str, message: str = "", active: str = "") -> str:
    alert = f'<div class="message">{html.escape(message)}</div>' if message else ""

    def nav_item(label: str, href: str, key: str) -> str:
        class_name = "active" if active == key else ""
        return f'<a class="{class_name}" href="{href}">{label}</a>'

    navigation = "".join([
        nav_item("Dashboard", "/", "dashboard"),
        nav_item("Profiles", "/profiles", "profiles"),
        nav_item("Players", "/players", "players"),
        nav_item("Create Account", "/create", "create"),
        nav_item("Server Settings", "/settings", "settings"),
        nav_item("Backups", "/backups", "backups"),
    ])

    return f"""<!doctype html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(title)}</title>
<style>
:root {{ color-scheme: dark; font-family: Inter, system-ui, sans-serif; }}
* {{ box-sizing: border-box; }}
body {{ margin: 0; background:#0b1020; color:#e5e7eb; }}
.layout {{ min-height:100vh; display:grid; grid-template-columns:230px minmax(0,1fr); }}
aside {{ background:#111827; border-right:1px solid #263244; padding:24px 16px; }}
.brand {{ font-size:20px; font-weight:800; color:white; margin:0 10px 22px; }}
nav {{ display:flex; flex-direction:column; gap:7px; }}
nav a {{ color:#cbd5e1; text-decoration:none; padding:11px 13px; border-radius:9px; }}
nav a:hover, nav a.active {{ background:#24324a; color:white; }}
main {{ width:100%; max-width:1250px; padding:28px; }}
a {{ color:#93c5fd; }}
h1,h2,h3 {{ color:white; margin-top:0; }}
.grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(220px,1fr)); gap:14px; }}
.card {{ background:#151e2f; border:1px solid #2b3950; border-radius:13px; padding:18px; margin:14px 0; overflow:auto; }}
.stat {{ font-size:28px; font-weight:800; margin-top:8px; }}
table {{ width:100%; border-collapse:collapse; min-width:650px; }}
th,td {{ padding:11px; border-bottom:1px solid #2b3950; text-align:left; vertical-align:middle; }}
th {{ color:#cbd5e1; }}
.selectable-player {{ cursor:pointer; user-select:none; }}
.selected-row {{ background:#243b64; outline:1px solid #60a5fa; }}
input,select,textarea,button {{ padding:10px; border-radius:8px; border:1px solid #46566f; background:#0d1524; color:white; }}
textarea {{ width:100%; min-height:420px; font-family:monospace; resize:vertical; }}
button {{ cursor:pointer; background:#2563eb; border:0; font-weight:650; }}
button.secondary {{ background:#475569; }}
button.danger {{ background:#b91c1c; }}
button.help-button {{
  width:24px; height:24px; padding:0; margin-left:6px; border-radius:50%;
  background:#475569; font-size:13px; line-height:24px;
}}
form.inline {{ display:inline-flex; gap:7px; align-items:center; flex-wrap:wrap; }}
.form-grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(250px,1fr)); gap:16px; }}
.field {{ display:flex; flex-direction:column; gap:7px; }}
.actions {{ display:flex; gap:9px; flex-wrap:wrap; margin-top:14px; }}
.message {{ background:#064e3b; border:1px solid #059669; padding:13px; border-radius:9px; margin-bottom:16px; }}
.warning {{ background:#4a2c0a; border:1px solid #b45309; padding:13px; border-radius:9px; }}
small,.muted {{ color:#9ca3af; }}
.badge {{ display:inline-block; padding:4px 9px; border-radius:999px; background:#334155; }}
code {{ word-break:break-all; }}
details {{ border:1px solid #334155; border-radius:10px; padding:12px; margin:10px 0; }}
summary {{ cursor:pointer; font-weight:700; }}
@media (max-width:800px) {{
  .layout {{ display:block; }}
  aside {{ border-right:0; border-bottom:1px solid #263244; }}
  nav {{ flex-direction:row; overflow:auto; }}
  nav a {{ white-space:nowrap; }}
  main {{ padding:18px; }}
}}
</style>
</head>
<body>
<div class="layout">
<aside>
<div class="brand">Penguin Village</div>
<nav>{navigation}</nav>
</aside>
<main>
{alert}
{body}
</main>
</div>
</body>
</html>"""


class AdminHandler(BaseHandler):
    def require_auth(self) -> bool:
        if admin_authorized(self):
            return True
        self.send_text(
            "Authentication required",
            status=401,
            headers={"WWW-Authenticate": 'Basic realm="Penguin Admin"'},
        )
        return False

    def redirect(self, location: str) -> None:
        self.send_response(303)
        self.send_header("Location", location)
        self.end_headers()

    def html_page(
        self,
        title: str,
        body: str,
        message: str = "",
        active: str = "",
    ) -> None:
        self.send_text(
            page_template(title, body, message, active),
            content_type="text/html; charset=utf-8",
        )

    def get_player_or_404(self, player_id: str) -> dict[str, Any] | None:
        player = load_player(player_id)
        if not player:
            self.send_text("Player not found", status=404)
            return None
        return player

    def do_GET(self) -> None:
        if not self.require_auth():
            return

        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query, keep_blank_values=True)
        message = first(query, "message")

        if path == "/":
            players = list_players()
            total_gold = sum(safe_int(p.get("gold")) for p in players)
            total_silver = sum(safe_int(p.get("silver")) for p in players)
            queued_actions = sum(
                len(p.get("_server", {}).get("visitorActions", []))
                for p in players
            )
            body = f"""
<h1>Dashboard</h1>
<div class="grid">
<div class="card"><span class="muted">Players</span><div class="stat">{len(players)}</div></div>
<div class="card"><span class="muted">Total Gold</span><div class="stat">{total_gold}</div></div>
<div class="card"><span class="muted">Total Silver</span><div class="stat">{total_silver}</div></div>
<div class="card"><span class="muted">Queued Visitor Actions</span><div class="stat">{queued_actions}</div></div>
</div>
<div class="card">
<h2>Server status</h2>
<p><b>Multiplayer:</b> <span class="badge">{html.escape(CONFIG['multiplayer'])}</span></p>
<p><b>Registration:</b> <span class="badge">{html.escape(CONFIG['registration'])}</span></p>\n<p><b>Offline profile auto-login:</b> <span class="badge">{html.escape(str(bool(CONFIG.get('offline_profiles'))))}</span></p>
<p><b>Game address:</b> <code>http://{html.escape(str(CONFIG['game_host']))}:{CONFIG['game_port']}{GAME_PATH}</code></p>
<p><b>Admin address:</b> <code>http://{html.escape(str(CONFIG['admin_host']))}:{CONFIG['admin_port']}/</code></p>
</div>
<div class="actions">
<a href="/players"><button>Manage players</button></a>
<a href="/settings"><button class="secondary">Server settings</button></a>
</div>"""
            self.html_page("Dashboard", body, message, "dashboard")
            return

        if path == "/profiles":
            active_id = get_active_profile_id()
            rows = []
            for player in list_players():
                pid = str(player["id"])
                active = pid == active_id
                status = '<span class="badge">Active</span>' if active else ''
                rows.append(f"""
<tr>
<td><a href="/player?id={quote(pid)}">{html.escape(str(player.get('username', '')))}</a> {status}</td>
<td><code>{html.escape(pid)}</code></td>
<td>{safe_int(player.get('gold'))}</td>
<td>{safe_int(player.get('silver'))}</td>
<td>
<div class="actions">
<form method="post" action="/activate-profile">
<input type="hidden" name="id" value="{html.escape(pid)}">
<button{' class="secondary"' if active else ''} {'disabled' if active else ''}>Use profile</button>
</form>
<a href="/export-profile?id={quote(pid)}"><button class="secondary">Export</button></a>
<form method="post" action="/duplicate-profile">
<input type="hidden" name="id" value="{html.escape(pid)}">
<button class="secondary">Duplicate</button>
</form>
</div>
</td>
</tr>""")

            body = f"""
<h1>Local profiles</h1>
<div class="warning">
Switching profiles changes which save Offline Mode returns at login.
Restart or reload the game after switching so its in-memory state cannot overwrite the new profile.
</div>
<div class="actions">
<a href="/create"><button>Create profile</button></a>
<a href="/import-profile"><button class="secondary">Import save</button></a>
</div>
<div class="card">
<table>
<thead><tr><th>Profile</th><th>ID</th><th>Gold</th><th>Silver</th><th>Actions</th></tr></thead>
<tbody>{''.join(rows) or '<tr><td colspan="5">No profiles found.</td></tr>'}</tbody>
</table>
</div>"""
            self.html_page("Profiles", body, message, "profiles")
            return

        if path == "/export-profile":
            player = self.get_player_or_404(first(query, "id"))
            if not player:
                return
            package = make_export_package(player)
            filename_base = "".join(
                ch if ch.isalnum() or ch in "-_" else "_"
                for ch in str(player.get("username", "profile"))
            ).strip("_") or "profile"
            payload = json.dumps(package, ensure_ascii=False, indent=2).encode("utf-8")
            self.send_bytes(
                payload,
                content_type="application/json",
                headers={
                    "Content-Disposition": f'attachment; filename="{filename_base}.penguinsave"'
                },
            )
            return

        if path == "/import-profile":
            options = "".join(
                f'<option value="{html.escape(p["id"])}">{html.escape(str(p.get("username", "")))}</option>'
                for p in list_players()
            )
            body = f"""
<h1>Import profile</h1>
<div class="card">
<form id="import-form" method="post" action="/import-profile">
<label class="field">Save file
<input id="save-file" type="file" accept=".penguinsave,.json,application/json" required>
</label>
<label class="field">Import mode
<select name="mode" id="import-mode">
<option value="new">Import as a new profile</option>
<option value="replace">Replace an existing profile</option>
</select>
</label>
<label class="field" id="replace-wrap" style="display:none">Profile to replace
<select name="replace_id">{options}</select>
</label>
<input type="hidden" name="payload" id="save-payload">
<div class="actions"><button>Import save</button></div>
</form>
</div>
<script>
const fileInput = document.getElementById('save-file');
const payload = document.getElementById('save-payload');
const mode = document.getElementById('import-mode');
const replaceWrap = document.getElementById('replace-wrap');
mode.addEventListener('change', () => {{
  replaceWrap.style.display = mode.value === 'replace' ? 'flex' : 'none';
}});
document.getElementById('import-form').addEventListener('submit', async (event) => {{
  if (!fileInput.files.length) {{
    event.preventDefault();
    alert('Choose a save file first.');
    return;
  }}
  event.preventDefault();
  try {{
    payload.value = await fileInput.files[0].text();
    event.target.submit();
  }} catch (error) {{
    alert('Could not read the selected file: ' + error);
  }}
}});
</script>"""
            self.html_page("Import profile", body, message, "profiles")
            return

        if path == "/export-settings":
            payload = json.dumps(exportable_settings(), ensure_ascii=False, indent=2).encode("utf-8")
            self.send_bytes(payload, content_type="application/json", headers={"Content-Disposition": 'attachment; filename="penguin-server-config.json"'})
            return

        if path == "/import-settings":
            body = """
<h1>Import server configuration</h1>
<div class="warning">Imported host or port changes require restarting the server.</div>
<div class="card">
<form id="config-import" method="post" action="/import-settings">
<label class="field">Configuration file<input id="config-file" type="file" accept=".json,application/json" required></label>
<input type="hidden" name="payload" id="config-payload">
<div class="actions"><button>Import configuration</button></div>
</form></div>
<script>document.getElementById('config-import').addEventListener('submit',async e=>{e.preventDefault();const f=document.getElementById('config-file').files[0];if(!f)return;document.getElementById('config-payload').value=await f.text();e.target.submit();});</script>
"""
            self.html_page("Import configuration", body, message, "settings")
            return

        if path == "/import-players":
            body = """
<h1>Import players</h1>
<div class="card">
<form id="players-import" method="post" action="/import-players">
<label class="field">Players bundle<input id="players-file" type="file" accept=".penguinplayers,.json,application/json" required></label>
<input type="hidden" name="payload" id="players-payload">
<div class="actions"><button>Import players</button></div>
</form></div>
<script>document.getElementById('players-import').addEventListener('submit',async e=>{e.preventDefault();const f=document.getElementById('players-file').files[0];if(!f)return;document.getElementById('players-payload').value=await f.text();e.target.submit();});</script>
"""
            self.html_page("Import players", body, message, "players")
            return

        if path == "/players":
            search = first(query, "q").strip().casefold()
            rows = []
            for player in list_players():
                username = str(player.get("username", ""))
                player_id = player["id"]
                if search and search not in username.casefold() and search not in player_id.casefold():
                    continue
                rows.append(f"""
<tr class="selectable-player" data-player-id="{html.escape(player_id)}">
<td><input class="player-check" type="checkbox" name="id" value="{html.escape(player_id)}"></td>
<td><a href="/player?id={quote(player_id)}">{html.escape(username)}</a></td>
<td><code>{html.escape(player_id)}</code></td>
<td>{safe_int(player.get('gold'))}</td>
<td>{safe_int(player.get('silver'))}</td>
<td>{len(player.get('items', []))}</td>
<td>{len(player.get('penguins', []))}</td>
<td>{len(player.get('_server', {}).get('visitorActions', []))}</td>
</tr>""")

            body = f"""
<h1>Players</h1>
<div class="card">
<form class="inline" method="get" action="/players">
<input name="q" value="{html.escape(first(query, 'q'))}" placeholder="Search username or player ID">
<button>Search</button>
<a href="/players"><button class="secondary" type="button">Clear</button></a>
</form>
</div>
<form id="players-form" method="post">
<div class="actions">
<button type="button" id="select-all" class="secondary">Select all</button>
<button type="button" id="clear-selection" class="secondary">Clear selection</button>
<button formaction="/export-players">Export selected players</button>
<a href="/import-players"><button type="button" class="secondary">Import players</button></a>
<button formaction="/delete-players" class="danger" onclick="return confirm('Delete all selected players? A backup will be created first.');">Delete selected</button>
</div>
<p class="muted">Click a row to select it. Ctrl-click toggles individual rows. Shift-click selects a range, like a file manager.</p>
<div class="card">
<table id="players-table">
<thead><tr><th></th><th>Username</th><th>Player ID</th><th>Gold</th><th>Silver</th><th>Items</th><th>Pengoos</th><th>Visits</th></tr></thead>
<tbody>{''.join(rows) or '<tr><td colspan="8">No players found.</td></tr>'}</tbody>
</table>
</div>
</form>
<script>
const rows=[...document.querySelectorAll('.selectable-player')];
let lastIndex=-1;
function syncRow(row){{row.classList.toggle('selected-row',row.querySelector('.player-check').checked);}}
rows.forEach((row,index)=>{{
  const box=row.querySelector('.player-check');
  row.addEventListener('click',event=>{{
    if(event.target.closest('a,input,button')){{syncRow(row);lastIndex=index;return;}}
    if(event.shiftKey && lastIndex>=0){{
      const start=Math.min(lastIndex,index), end=Math.max(lastIndex,index);
      const wanted=event.ctrlKey ? !box.checked : true;
      for(let i=start;i<=end;i++){{rows[i].querySelector('.player-check').checked=wanted;syncRow(rows[i]);}}
    }} else if(event.ctrlKey){{box.checked=!box.checked;syncRow(row);}}
    else {{rows.forEach(r=>{{r.querySelector('.player-check').checked=false;syncRow(r);}});box.checked=true;syncRow(row);}}
    lastIndex=index;
  }});
  box.addEventListener('click',event=>{{event.stopPropagation();syncRow(row);lastIndex=index;}});
}});
document.getElementById('select-all').onclick=()=>rows.forEach(r=>{{r.querySelector('.player-check').checked=true;syncRow(r);}});
document.getElementById('clear-selection').onclick=()=>rows.forEach(r=>{{r.querySelector('.player-check').checked=false;syncRow(r);}});
</script>"""
            self.html_page("Players", body, message, "players")
            return

        if path == "/create":
            body = """
<h1>Create account</h1>
<div class="card">
<form method="post" action="/create">
<div class="form-grid">
<label class="field">Username<input name="username" required></label>
<label class="field">Password<input name="password" placeholder="Leave blank to generate"></label>
<label class="field">Starting gold<input name="gold" type="number" min="0" value="100"></label>
<label class="field">Starting silver<input name="silver" type="number" min="0" value="1000"></label>
</div>
<div class="actions"><button>Create account</button></div>
</form>
</div>"""
            self.html_page("Create account", body, message, "create")
            return

        if path == "/player":
            player = self.get_player_or_404(first(query, "id"))
            if not player:
                return

            pid = html.escape(player["id"])
            username = html.escape(str(player.get("username", "")))
            exp_points = max(0, safe_int(player.get("expPts")))
            exp_level_num, exp_level_min, exp_level_name = experience_level(exp_points)
            level_options = "".join(
                f'<option value="{number}"{" selected" if number == exp_level_num else ""}>'
                f'{number} — {html.escape(name)} ({points:,} XP)</option>'
                for number, points, name in EXPERIENCE_LEVELS
            )
            body = f"""
<h1>{username}</h1>
<div class="grid">
<div class="card"><span class="muted">Gold</span><div class="stat">{safe_int(player.get('gold'))}</div></div>
<div class="card"><span class="muted">Silver</span><div class="stat">{safe_int(player.get('silver'))}</div></div>
<div class="card"><span class="muted">Level</span><div class="stat">{exp_level_num}</div><span class="muted">{html.escape(exp_level_name)}</span></div>
<div class="card"><span class="muted">Experience</span><div class="stat">{exp_points:,}</div></div>
<div class="card"><span class="muted">Items</span><div class="stat">{len(player.get('items', []))}</div></div>
<div class="card"><span class="muted">Pengoos</span><div class="stat">{len(player.get('penguins', []))}</div></div>
</div>

<div class="card">
<h2>Account details</h2>
<p><b>Player ID:</b> <code>{pid}</code></p>
<p><b>Password:</b> <code>{html.escape(str(player.get('password','')))}</code></p>
<form class="inline" method="post" action="/rename">
<input type="hidden" name="id" value="{pid}">
<input name="username" value="{username}" required>
<button>Rename player</button>
</form>
</div>

<div class="card">
<h2>Currency</h2>
<form class="inline" method="post" action="/currency">
<input type="hidden" name="id" value="{pid}">
<select name="currency"><option value="gold">Gold</option><option value="silver">Silver</option></select>
<select name="operation"><option value="add">Add</option><option value="subtract">Subtract</option><option value="set">Set exact value</option></select>
<input name="amount" type="number" min="0" required value="100">
<button>Apply</button>
</form>
</div>

<div class="card">
<h2>Experience and level</h2>
<p class="muted">The game derives the level from experience points. Choosing a level sets XP to that level's exact minimum.</p>
<form class="inline" method="post" action="/experience">
<input type="hidden" name="id" value="{pid}">
<select name="mode"><option value="experience">Set exact XP</option><option value="level">Set level</option></select>
<input name="experience" type="number" min="0" max="2147483647" value="{exp_points}">
<select name="level">{level_options}</select>
<button>Apply</button>
</form>
</div>

<div class="card">
<h2>Password</h2>
<form class="inline" method="post" action="/password">
<input type="hidden" name="id" value="{pid}">
<input name="password" placeholder="New password" required>
<button>Reset password</button>
</form>
</div>

<div class="card">
<h2>Game data</h2>
<div class="actions">
<a href="/data?id={quote(player['id'])}&section=items"><button class="secondary">Items</button></a>
<a href="/data?id={quote(player['id'])}&section=penguins"><button class="secondary">Pengoos</button></a>
<a href="/data?id={quote(player['id'])}&section=playerAwards"><button class="secondary">Awards</button></a>
<a href="/data?id={quote(player['id'])}&section=icebergs"><button class="secondary">Icebergs</button></a>
<a href="/data?id={quote(player['id'])}&section=all"><button class="secondary">Full player JSON</button></a>
<a href="/visitors?id={quote(player['id'])}"><button class="secondary">Visitor actions</button></a>
</div>
</div>

<div class="card">
<h2>Danger zone</h2>
<form method="post" action="/delete-player" onsubmit="return confirm('Permanently delete this player? A backup will be created first.');">
<input type="hidden" name="id" value="{pid}">
<button class="danger">Delete player</button>
</form>
</div>"""
            self.html_page(username, body, message, "players")
            return

        if path == "/data":
            player = self.get_player_or_404(first(query, "id"))
            if not player:
                return
            section = first(query, "section", "all")
            allowed = {"items", "penguins", "playerAwards", "icebergs", "all"}
            if section not in allowed:
                self.send_text("Invalid section", status=400)
                return
            data = public_player(player) if section == "all" else player.get(section, [])
            body = f"""
<h1>Edit {html.escape(section)}</h1>
<div class="warning">Advanced editor: invalid or incorrect JSON may break this account. A backup is created before saving.</div>
<div class="card">
<form method="post" action="/data">
<input type="hidden" name="id" value="{html.escape(player['id'])}">
<input type="hidden" name="section" value="{html.escape(section)}">
<textarea name="json_data" spellcheck="false">{html.escape(json.dumps(data, ensure_ascii=False, indent=2))}</textarea>
<div class="actions">
<button>Validate and save</button>
<a href="/player?id={quote(player['id'])}"><button class="secondary" type="button">Cancel</button></a>
</div>
</form>
</div>"""
            self.html_page("Edit data", body, message, "players")
            return

        if path == "/visitors":
            player = self.get_player_or_404(first(query, "id"))
            if not player:
                return
            actions = player.get("_server", {}).get("visitorActions", [])
            rows = []
            for action in actions:
                rows.append(
                    "<tr>"
                    f"<td>{html.escape(str(action.get('_createdAt','')))}</td>"
                    f"<td>{html.escape(str(action.get('_voType','')))}</td>"
                    f"<td>{html.escape(str(action.get('visitorName','')))}</td>"
                    f"<td><code>{html.escape(json.dumps(action, ensure_ascii=False))}</code></td>"
                    "</tr>"
                )
            body = f"""
<h1>Visitor actions: {html.escape(str(player.get('username','')))}</h1>
<div class="card">
<table>
<thead><tr><th>Time</th><th>Type</th><th>Visitor</th><th>Data</th></tr></thead>
<tbody>{''.join(rows) or '<tr><td colspan="4">No queued visitor actions.</td></tr>'}</tbody>
</table>
</div>
<form method="post" action="/clear-visitors" onsubmit="return confirm('Clear all queued visitor actions?');">
<input type="hidden" name="id" value="{html.escape(player['id'])}">
<button class="danger">Clear visitor actions</button>
</form>"""
            self.html_page("Visitor actions", body, message, "players")
            return

        if path == "/settings":
            allowlist_text = "\n".join(str(network) for network in CONFIG["allow_networks"])
            body = f"""
<h1>Server settings</h1>
<div class="warning">
Multiplayer, registration, allowlist, and admin password change immediately.
Port and host changes are saved but require restarting the server.
</div>

<div class="card">
<h2>Configuration import/export</h2>
<p class="muted">Export server settings to a JSON file or restore them later. Player data is handled separately on the Players page.</p>
<div class="actions"><a href="/export-settings"><button>Export configuration</button></a><a href="/import-settings"><button class="secondary">Import configuration</button></a></div>
</div>

<div class="card">
<h2>Access and multiplayer</h2>
<form method="post" action="/settings/access">
<div class="form-grid">
<label class="field">Multiplayer mode <button class="help-button" type="button" onclick="alert('Off disables visiting and search. LAN allows devices on your local network. Online allows remote internet clients and should be protected with an allowlist.')">?</button>
<select name="multiplayer">
<option value="off"{selected(CONFIG['multiplayer'],'off')}>Off — no visiting/search</option>
<option value="lan"{selected(CONFIG['multiplayer'],'lan')}>LAN only</option>
<option value="online"{selected(CONFIG['multiplayer'],'online')}>Online</option>
</select></label>
<label class="field">Registration mode <button class="help-button" type="button" onclick="alert('Closed means only the admin can create accounts. LAN allows registration from local-network clients. Open allows any permitted client to register.')">?</button>
<select name="registration">
<option value="closed"{selected(CONFIG['registration'],'closed')}>Closed — admin creates accounts</option>
<option value="lan"{selected(CONFIG['registration'],'lan')}>LAN clients may register</option>
<option value="open"{selected(CONFIG['registration'],'open')}>Open registration</option>
</select></label>
<label class="field">Offline profile auto-login <button class="help-button" type="button" onclick="alert('Enable this for the patched Offline mode APK. Requests without normal game login credentials are connected to the profile selected as Active in the Profiles page.')">?</button>
<span class="inline"><input name="offline_profiles" type="checkbox" value="1"{' checked' if CONFIG.get('offline_profiles') else ''}> Enable automatic use of the active local profile</span>
<small>Enable this for the patched Offline mode APK. Changes apply immediately.</small>
</label>
<label class="field">Allowed IP addresses or CIDRs <button class="help-button" type="button" onclick="alert('Optional network restriction. Leave empty to accept all addresses allowed by the selected multiplayer mode. A /32 entry permits one IPv4 address; /24 permits a typical local subnet.')">?</button>
<textarea name="allow_cidrs" style="min-height:150px" placeholder="One per line, for example:&#10;192.168.1.0/24&#10;203.0.113.20/32">{html.escape(allowlist_text)}</textarea>
<small>Leave empty for no explicit IP allowlist.</small>
</label>
</div>
<div class="actions"><button>Save access settings</button></div>
</form>
</div>

<div class="card">
<h2>Ports and bind addresses</h2>
<form method="post" action="/settings/network">
<div class="form-grid">
<label class="field">Game host <button class="help-button" type="button" onclick="alert('0.0.0.0 listens on every network interface so phones or emulators can connect. 127.0.0.1 accepts only this PC. Restart required.')">?</button><input name="game_host" value="{html.escape(str(CONFIG['game_host']))}"></label>
<label class="field">Game port <button class="help-button" type="button" onclick="alert('Port used by the game API. The patcher default is 8080. Restart required after changing it.')">?</button><input name="game_port" type="number" min="1" max="65535" value="{CONFIG['game_port']}"></label>
<label class="field">Admin host <button class="help-button" type="button" onclick="alert('0.0.0.0 makes the admin page reachable from other devices. 127.0.0.1 limits it to this PC and is safer. Restart required.')">?</button><input name="admin_host" value="{html.escape(str(CONFIG['admin_host']))}"></label>
<label class="field">Admin port <button class="help-button" type="button" onclick="alert('Port used by the Web Admin page. The default is 8081. Restart required after changing it.')">?</button><input name="admin_port" type="number" min="1" max="65535" value="{CONFIG['admin_port']}"></label>
</div>
<div class="actions"><button>Save for next restart</button></div>
</form>
</div>

<div class="card">
<h2>Admin login</h2>
<div class="notice ok"><b>No password is required while Offline profile auto-login is enabled.</b></div>
<p class="muted">If you disable Offline profile auto-login, HTTP Basic authentication becomes active again and uses the username <b>admin</b>.</p>
<form class="inline" method="post" action="/settings/password">
<input name="password" type="password" placeholder="Password for non-offline mode" required>
<input name="confirm_password" type="password" placeholder="Confirm password" required>
<button>Set fallback password</button>
</form>
</div>"""
            self.html_page("Server settings", body, message, "settings")
            return

        if path == "/backups":
            backups = sorted(
                [entry for entry in BACKUPS_DIR.iterdir() if entry.is_dir()],
                reverse=True,
            ) if BACKUPS_DIR.exists() else []
            rows = []
            for backup in backups:
                rows.append(f"""
<tr>
<td>{html.escape(backup.name)}</td>
<td>{datetime.fromtimestamp(backup.stat().st_mtime).strftime('%Y-%m-%d %H:%M:%S')}</td>
<td>
<form class="inline" method="post" action="/restore-backup" onsubmit="return confirm('Restore this backup? Current data will be backed up first.');">
<input type="hidden" name="backup" value="{html.escape(backup.name)}">
<button class="danger">Restore</button>
</form>
</td>
</tr>""")
            body = f"""
<h1>Backups</h1>
<div class="actions">
<form method="post" action="/backup"><button>Create backup now</button></form>
</div>
<div class="card">
<table>
<thead><tr><th>Backup</th><th>Created</th><th>Action</th></tr></thead>
<tbody>{''.join(rows) or '<tr><td colspan="3">No backups yet.</td></tr>'}</tbody>
</table>
</div>"""
            self.html_page("Backups", body, message, "backups")
            return

        self.send_text("Not found", status=404)

    def do_POST(self) -> None:
        if not self.require_auth():
            return

        path = urlparse(self.path).path
        form = self.read_form()

        if path == "/import-settings":
            try:
                apply_imported_settings(json.loads(first(form, "payload")))
                write_admin_login_file()
            except (ValueError, json.JSONDecodeError) as error:
                self.redirect("/import-settings?message=" + quote(f"Import failed: {error}"))
                return
            self.redirect("/settings?message=" + quote("Configuration imported. Restart required for host or port changes."))
            return

        if path == "/export-players":
            ids = form.get("id", [])
            if isinstance(ids, str):
                ids = [ids]
            bundle = make_players_bundle(ids)
            if not bundle["players"]:
                self.redirect("/players?message=" + quote("Select at least one player"))
                return
            payload = json.dumps(bundle, ensure_ascii=False, indent=2).encode("utf-8")
            self.send_bytes(payload, content_type="application/json", headers={"Content-Disposition": 'attachment; filename="penguin-players.penguinplayers"'})
            return

        if path == "/import-players":
            try:
                imported = import_players_bundle(json.loads(first(form, "payload")))
            except (ValueError, json.JSONDecodeError) as error:
                self.redirect("/import-players?message=" + quote(f"Import failed: {error}"))
                return
            self.redirect("/players?message=" + quote(f"Imported {len(imported)} player(s)"))
            return

        if path == "/delete-players":
            ids = form.get("id", [])
            if isinstance(ids, str):
                ids = [ids]
            valid = [pid for pid in ids if load_player(pid)]
            if not valid:
                self.redirect("/players?message=" + quote("Select at least one player"))
                return
            backup_all()
            with LOCK:
                index = load_index()
                for pid in valid:
                    path_to_player = player_path(pid)
                    if path_to_player.exists():
                        path_to_player.unlink()
                    index["players"].pop(pid, None)
                save_index(index)
            if get_active_profile_id() in valid:
                remaining = list_players()
                if remaining:
                    set_active_profile(remaining[0]["id"])
                elif ACTIVE_PROFILE_FILE.exists():
                    ACTIVE_PROFILE_FILE.unlink()
            self.redirect("/players?message=" + quote(f"Deleted {len(valid)} player(s); backup created"))
            return

        if path == "/activate-profile":
            player_id = first(form, "id")
            if not set_active_profile(player_id):
                self.redirect("/profiles?message=" + quote("Profile not found"))
                return
            player = load_player(player_id)
            self.redirect(
                "/profiles?message=" + quote(
                    f"Active profile changed to {player.get('username', player_id)}. Restart the game to apply safely."
                )
            )
            return

        if path == "/duplicate-profile":
            player = self.get_player_or_404(first(form, "id"))
            if not player:
                return
            duplicate = copy.deepcopy(player)
            duplicate["id"] = new_id("player")
            duplicate["password"] = new_password()
            duplicate["username"] = f"{player.get('username', 'Profile')} Copy"
            duplicate.setdefault("identity", {})["playerID"] = duplicate["id"]
            duplicate["identity"]["username"] = duplicate["username"]
            duplicate.setdefault("_server", {})["duplicatedAt"] = now_text()
            duplicate = normalize_player(duplicate)
            save_player(duplicate)
            self.redirect(
                "/profiles?message=" + quote(f"Duplicated as {duplicate['username']}")
            )
            return

        if path == "/import-profile":
            raw_payload = first(form, "payload")
            mode = first(form, "mode", "new")
            replace_id = first(form, "replace_id") if mode == "replace" else ""
            try:
                decoded = json.loads(raw_payload)
                if replace_id:
                    backup_all()
                imported = import_export_package(decoded, replace_player_id=replace_id)
            except (ValueError, json.JSONDecodeError) as error:
                self.redirect("/import-profile?message=" + quote(f"Import failed: {error}"))
                return
            self.redirect(
                "/profiles?message=" + quote(
                    f"Imported profile: {imported.get('username', imported['id'])}"
                )
            )
            return

        if path == "/create":
            username = first(form, "username").strip()
            password = first(form, "password") or new_password()
            if not username:
                self.redirect("/create?message=" + quote("Username is required"))
                return
            if username_exists(username):
                self.redirect("/create?message=" + quote("Username already exists"))
                return
            player = create_player(username, password)
            player["gold"] = max(0, safe_int(first(form, "gold"), 100))
            player["silver"] = max(0, safe_int(first(form, "silver"), 1000))
            save_player(player)
            print(f"Admin created account: {username} / {password}")
            self.redirect(
                "/player?id=" + quote(player["id"])
                + "&message=" + quote(f"Created. Password: {password}")
            )
            return

        if path == "/currency":
            player = self.get_player_or_404(first(form, "id"))
            if not player:
                return
            currency = first(form, "currency")
            operation = first(form, "operation")
            amount = max(0, safe_int(first(form, "amount")))
            if currency not in {"gold", "silver"}:
                self.send_text("Invalid currency", status=400)
                return
            current = safe_int(player.get(currency))
            if operation == "add":
                current += amount
            elif operation == "subtract":
                current = max(0, current - amount)
            elif operation == "set":
                current = amount
            else:
                self.send_text("Invalid operation", status=400)
                return
            player[currency] = current
            save_player(player)
            self.redirect(
                "/player?id=" + quote(player["id"])
                + "&message=" + quote(f"{currency.title()} is now {current}")
            )
            return

        if path == "/experience":
            player = self.get_player_or_404(first(form, "id"))
            if not player:
                return
            mode = first(form, "mode", "experience")
            if mode == "level":
                level_number = max(1, min(30, safe_int(first(form, "level"), 1)))
                exp_points = experience_for_level(level_number)
            elif mode == "experience":
                exp_points = max(0, min(2147483647, safe_int(first(form, "experience"))))
            else:
                self.send_text("Invalid experience mode", status=400)
                return

            player["expPts"] = exp_points
            identity = player.get("identity")
            if not isinstance(identity, dict):
                identity = {}
                player["identity"] = identity
            identity["expPts"] = exp_points
            save_player(player)
            level_number, _, level_name = experience_level(exp_points)
            self.redirect(
                "/player?id=" + quote(player["id"])
                + "&message=" + quote(
                    f"Experience set to {exp_points:,} — level {level_number}: {level_name}"
                )
            )
            return

        if path == "/password":
            player = self.get_player_or_404(first(form, "id"))
            if not player:
                return
            password = first(form, "password")
            if not password:
                self.send_text("Password is required", status=400)
                return
            player["password"] = password
            save_player(player)
            self.redirect(
                "/player?id=" + quote(player["id"])
                + "&message=" + quote("Password updated")
            )
            return

        if path == "/rename":
            player = self.get_player_or_404(first(form, "id"))
            if not player:
                return
            username = first(form, "username").strip()
            if not username:
                self.redirect("/player?id=" + quote(player["id"]) + "&message=" + quote("Username cannot be empty"))
                return
            if username_exists(username, player["id"]):
                self.redirect("/player?id=" + quote(player["id"]) + "&message=" + quote("Username already exists"))
                return
            player["username"] = username
            player["identity"]["username"] = username
            save_player(player)
            self.redirect("/player?id=" + quote(player["id"]) + "&message=" + quote("Player renamed"))
            return

        if path == "/delete-player":
            player = self.get_player_or_404(first(form, "id"))
            if not player:
                return
            backup_all()
            with LOCK:
                path_to_player = player_path(player["id"])
                if path_to_player.exists():
                    path_to_player.unlink()
                index = load_index()
                index["players"].pop(player["id"], None)
                save_index(index)
            if get_active_profile_id() == player["id"]:
                remaining = list_players()
                if remaining:
                    set_active_profile(remaining[0]["id"])
                elif ACTIVE_PROFILE_FILE.exists():
                    ACTIVE_PROFILE_FILE.unlink()
            self.redirect("/profiles?message=" + quote("Profile deleted; backup created first"))
            return

        if path == "/data":
            player = self.get_player_or_404(first(form, "id"))
            if not player:
                return
            section = first(form, "section")
            if section not in {"items", "penguins", "playerAwards", "icebergs", "all"}:
                self.send_text("Invalid section", status=400)
                return
            try:
                parsed_data = json.loads(first(form, "json_data"))
            except json.JSONDecodeError as error:
                self.redirect(
                    "/data?id=" + quote(player["id"]) + "&section=" + quote(section)
                    + "&message=" + quote(f"Invalid JSON: {error}")
                )
                return

            if section == "all" and not isinstance(parsed_data, dict):
                self.send_text("Full player JSON must be an object", status=400)
                return
            if section != "all" and not isinstance(parsed_data, list):
                self.send_text("This section must be a JSON array", status=400)
                return

            backup_all()
            if section == "all":
                protected_password = player.get("password")
                protected_server = player.get("_server")
                parsed_data["id"] = player["id"]
                parsed_data["password"] = protected_password
                parsed_data["_server"] = protected_server
                player = normalize_player(parsed_data)
            else:
                player[section] = parsed_data
            save_player(player)
            self.redirect(
                "/data?id=" + quote(player["id"]) + "&section=" + quote(section)
                + "&message=" + quote("Data saved; backup created first")
            )
            return

        if path == "/clear-visitors":
            player = self.get_player_or_404(first(form, "id"))
            if not player:
                return
            player["_server"]["visitorActions"] = []
            save_player(player)
            self.redirect(
                "/visitors?id=" + quote(player["id"])
                + "&message=" + quote("Visitor actions cleared")
            )
            return

        if path == "/settings/access":
            multiplayer = first(form, "multiplayer")
            registration = first(form, "registration")
            if multiplayer not in {"off", "lan", "online"}:
                self.send_text("Invalid multiplayer mode", status=400)
                return
            if registration not in {"closed", "lan", "open"}:
                self.send_text("Invalid registration mode", status=400)
                return

            networks = []
            raw_entries = first(form, "allow_cidrs").replace(",", "\n").splitlines()
            try:
                for entry in raw_entries:
                    entry = entry.strip()
                    if entry:
                        networks.append(ipaddress.ip_network(entry, strict=False))
            except ValueError as error:
                self.redirect("/settings?message=" + quote(f"Invalid IP/CIDR: {error}"))
                return

            offline_profiles = first(form, "offline_profiles") == "1"

            CONFIG["multiplayer"] = multiplayer
            CONFIG["registration"] = registration
            CONFIG["allow_networks"] = networks
            CONFIG["offline_profiles"] = offline_profiles
            save_server_settings()
            self.redirect(
                "/settings?message="
                + quote(
                    "Access settings saved and applied. Offline profile auto-login is "
                    + ("enabled" if offline_profiles else "disabled")
                )
            )
            return

        if path == "/settings/network":
            game_host = first(form, "game_host").strip() or "0.0.0.0"
            admin_host = first(form, "admin_host").strip() or "127.0.0.1"
            game_port = safe_int(first(form, "game_port"), 8080)
            admin_port = safe_int(first(form, "admin_port"), 8081)
            if not (1 <= game_port <= 65535 and 1 <= admin_port <= 65535):
                self.redirect("/settings?message=" + quote("Ports must be between 1 and 65535"))
                return
            if game_port == admin_port and game_host == admin_host:
                self.redirect("/settings?message=" + quote("Game and admin servers cannot use the same host and port"))
                return
            CONFIG["game_host"] = game_host
            CONFIG["game_port"] = game_port
            CONFIG["admin_host"] = admin_host
            CONFIG["admin_port"] = admin_port
            save_server_settings()
            write_admin_login_file()
            self.redirect("/settings?message=" + quote("Network settings saved. Restart the server to apply them"))
            return

        if path == "/settings/password":
            password = first(form, "password")
            confirm = first(form, "confirm_password")
            if len(password) < 4:
                self.redirect("/settings?message=" + quote("Admin password must be at least 4 characters"))
                return
            if password != confirm:
                self.redirect("/settings?message=" + quote("Passwords do not match"))
                return
            CONFIG["admin_password"] = password
            save_server_settings()
            write_admin_login_file()
            self.redirect("/settings?message=" + quote("Admin password changed. Log in again with the new password"))
            return

        if path == "/backup":
            destination = backup_all()
            self.redirect("/backups?message=" + quote(f"Backup created: {destination.name}"))
            return

        if path == "/restore-backup":
            name = safe_filename(first(form, "backup"))
            source_dir = BACKUPS_DIR / name
            if not source_dir.is_dir() or source_dir.parent != BACKUPS_DIR:
                self.send_text("Invalid backup", status=400)
                return
            safety_backup = backup_all()
            with LOCK:
                for existing in PLAYERS_DIR.glob("*.json"):
                    existing.unlink()
                source_index = source_dir / INDEX_FILE.name
                if source_index.exists():
                    shutil.copy2(source_index, INDEX_FILE)
                for source_player in source_dir.glob("*.json"):
                    if source_player.name != INDEX_FILE.name:
                        shutil.copy2(source_player, PLAYERS_DIR / source_player.name)
            self.redirect(
                "/backups?message=" + quote(
                    f"Restored {name}. Safety backup created: {safety_backup.name}"
                )
            )
            return

        self.send_text("Not found", status=404)

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Penguin Village preservation server")
    parser.add_argument("--game-host", default=os.getenv("GAME_HOST", "0.0.0.0"))
    parser.add_argument("--game-port", type=int, default=int(os.getenv("GAME_PORT", "8080")))
    parser.add_argument("--admin-host", default=os.getenv("ADMIN_HOST", "0.0.0.0"))
    parser.add_argument("--admin-port", type=int, default=int(os.getenv("ADMIN_PORT", "8081")))
    parser.add_argument(
        "--admin-password",
        default=os.getenv("ADMIN_PASSWORD", "penguin-admin"),
    )
    parser.add_argument(
        "--multiplayer",
        choices=("off", "lan", "online"),
        default=os.getenv("MULTIPLAYER_MODE", "lan"),
    )
    parser.add_argument(
        "--registration",
        choices=("closed", "lan", "open"),
        default=os.getenv("REGISTRATION_MODE", "closed"),
    )
    parser.add_argument(
        "--offline-profiles",
        action="store_true",
        default=os.getenv("OFFLINE_PROFILES", "1").lower() in {"1", "true", "yes", "on"},
        help="Ignore game login credentials and always return the active local profile.",
    )
    parser.add_argument(
        "--allow-cidr",
        action="append",
        default=[],
        help="Allowed client IP/CIDR. May be repeated. Empty means no explicit allowlist.",
    )
    return parser.parse_args()


def run_server(server: ThreadingHTTPServer, label: str) -> None:
    print(label)
    server.serve_forever()


def main() -> None:
    args = parse_args()

    saved = read_json(SETTINGS_FILE, {})
    if not isinstance(saved, dict):
        saved = {}

    game_host = str(saved.get("game_host", args.game_host))
    game_port = safe_int(saved.get("game_port"), args.game_port)
    admin_host = str(saved.get("admin_host", args.admin_host))
    admin_port = safe_int(saved.get("admin_port"), args.admin_port)
    admin_password = str(saved.get("admin_password", args.admin_password))
    multiplayer = str(saved.get("multiplayer", args.multiplayer))
    registration = str(saved.get("registration", args.registration))
    offline_profiles = bool(saved.get("offline_profiles", args.offline_profiles))

    cidr_entries = saved.get("allow_cidrs", args.allow_cidr)
    if not isinstance(cidr_entries, list):
        cidr_entries = args.allow_cidr

    allow_networks = []
    for entry in cidr_entries:
        try:
            allow_networks.append(ipaddress.ip_network(str(entry), strict=False))
        except ValueError as error:
            raise SystemExit(f"Invalid allowed CIDR {entry!r}: {error}")

    if multiplayer not in {"off", "lan", "online"}:
        multiplayer = args.multiplayer
    if registration not in {"closed", "lan", "open"}:
        registration = args.registration

    CONFIG.update({
        "game_host": game_host,
        "game_port": game_port,
        "admin_host": admin_host,
        "admin_port": admin_port,
        "admin_password": admin_password,
        "multiplayer": multiplayer,
        "registration": registration,
        "allow_networks": allow_networks,
        "offline_profiles": offline_profiles,
    })

    migrate_legacy()
    save_server_settings()
    write_admin_login_file()

    if admin_password == "penguin-admin":
        print("WARNING: Change the default admin password before exposing the admin page.")

    game_server = ThreadingHTTPServer(
        (game_host, game_port),
        GameHandler,
    )
    admin_server = ThreadingHTTPServer(
        (admin_host, admin_port),
        AdminHandler,
    )

    game_thread = threading.Thread(
        target=run_server,
        args=(
            game_server,
            f"Game server: http://{game_host}:{game_port}{GAME_PATH}",
        ),
        daemon=True,
    )
    admin_thread = threading.Thread(
        target=run_server,
        args=(
            admin_server,
            f"Admin panel: http://{admin_host}:{admin_port}/ "
            f"(username: admin)",
        ),
        daemon=True,
    )

    game_thread.start()
    admin_thread.start()

    print(f"Multiplayer mode: {multiplayer}")
    print(f"Registration mode: {registration}")
    print(f"Offline profile auto-login: {offline_profiles}")
    if allow_networks:
        print("Allowed networks:", ", ".join(str(x) for x in allow_networks))
    else:
        print("Allowed networks: unrestricted by explicit allowlist")
    print(f"Data directory: {DATA_DIR}")
    print(f"Settings file: {SETTINGS_FILE}")
    print("Press Ctrl+C to stop.")

    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        print("\nStopping servers...")
    finally:
        game_server.shutdown()
        admin_server.shutdown()
        game_server.server_close()
        admin_server.server_close()


if __name__ == "__main__":
    main()
