"""Shared helpers for the swarm. Standard library only, so Termux needs no pip installs."""
from __future__ import annotations

import json
import os
import shutil
import socket
import urllib.error
import urllib.request
from pathlib import Path

REPO_DIR = Path(__file__).resolve().parent.parent
WORKSPACE_DIR = REPO_DIR / "workspace"
TEMPLATE_DIR = REPO_DIR / "android-template"
DECOMPILED_DIR = REPO_DIR / ".decompiled_tmp"
APKTOOL_DIR = REPO_DIR / ".apktool_tmp"
TARGET_APK_DIR = REPO_DIR / "target-apk"
OUTPUT_DIR = REPO_DIR / "outputs"
TOOLS_DIR = REPO_DIR / "tools"
BLUEPRINT_FILE = REPO_DIR / "last_apk_blueprint.md"
CONFIG_FILE = REPO_DIR / "mesh_config.json"
EXAMPLE_CONFIG = REPO_DIR / "mesh_config.example.json"
ENV_FILE = REPO_DIR / ".env"
PLACEHOLDER_HOSTS = {"", "your-pc-name.nord", "friend-pc-name.nord"}
APK_NAME = "S23_AI_Built_App.apk"
USER_AGENT = "s23-ai-studio/1.0"


def log(msg: str = "") -> None:
    print(msg, flush=True)


def load_env() -> None:
    """Load KEY=VALUE pairs from .env without overriding real environment variables."""
    if not ENV_FILE.exists():
        return
    for line in ENV_FILE.read_text(errors="ignore").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and value and key not in os.environ:
            os.environ[key] = value


def load_config() -> dict:
    """Read mesh_config.json; create it from the example ONLY if it does not exist."""
    if not CONFIG_FILE.exists() and EXAMPLE_CONFIG.exists():
        shutil.copy2(EXAMPLE_CONFIG, CONFIG_FILE)
    if not CONFIG_FILE.exists():
        return {"nodes": [], "build": {}}
    try:
        return json.loads(CONFIG_FILE.read_text())
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"mesh_config.json is not valid JSON: {exc}") from exc


def safe_join(base: Path, rel: str) -> Path:
    """Join rel onto base, refusing anything that escapes base."""
    base = base.resolve()
    target = (base / rel).resolve()
    if target != base and not target.is_relative_to(base):
        raise ValueError(f"path escapes {base.name}/: {rel}")
    return target


def http_request(method: str, url: str, body: bytes | None = None,
                 headers: dict | None = None, timeout: float = 5.0):
    """Return (status, body_bytes, headers). status 0 means a network error (body = message)."""
    hdrs = {"User-Agent": USER_AGENT, **(headers or {})}
    req = urllib.request.Request(url, data=body, method=method, headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read(), dict(resp.headers)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(), dict(exc.headers)
    except Exception as exc:  # DNS failure, refused, timeout...
        return 0, str(exc).encode(), {}


def http_json(method: str, url: str, payload=None, headers: dict | None = None, timeout: float = 5.0):
    hdrs = dict(headers or {})
    body = None
    if payload is not None:
        body = json.dumps(payload).encode()
        hdrs["Content-Type"] = "application/json"
    status, raw, _ = http_request(method, url, body, hdrs, timeout)
    try:
        return status, json.loads(raw)
    except Exception:
        return status, raw.decode("utf-8", "replace")


def tcp_open(host: str, port: int, timeout: float = 1.0) -> bool:
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def apk_dest_dir() -> Path:
    """Phone Downloads folder when available, otherwise ./outputs."""
    downloads = Path("/sdcard/Download")
    if downloads.is_dir() and os.access(downloads, os.W_OK):
        return downloads
    OUTPUT_DIR.mkdir(exist_ok=True)
    return OUTPUT_DIR
