#!/usr/bin/env python3
"""PC build agent: the phone POSTs a zipped Android project, this builds it with Gradle and returns the APK.

Standard library only. Started automatically by pc_node.py. Auth: X-Build-Token header.
Responses to POST /build:  200 = APK bytes | 401 bad token | 409 busy | 422 {"log": compiler output}
"""
from __future__ import annotations

import argparse
import hmac
import io
import json
import os
import shutil
import subprocess
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

MAX_UPLOAD = 300 * 1024 * 1024
BUILD_TIMEOUT = 1500
LOCK = threading.Lock()
STATE = {"busy": False}
CFG = {"root": Path("builds"), "token": "", "sdk": None}


def safe_extract(data: bytes, dest: Path) -> None:
    dest = dest.resolve()
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        for info in zf.infolist():
            target = (dest / info.filename).resolve()
            if target != dest and not target.is_relative_to(dest):
                raise ValueError(f"unsafe path in zip: {info.filename}")
        zf.extractall(dest)


def run_build(data: bytes) -> tuple[bool, str, bytes | None]:
    root: Path = CFG["root"]
    root.mkdir(parents=True, exist_ok=True)
    for old in sorted(root.glob("b*"))[:-2]:  # keep the 2 newest builds
        shutil.rmtree(old, ignore_errors=True)
    proj = root / f"b{time.time_ns()}"
    proj.mkdir()
    safe_extract(data, proj)
    wrapper = proj / ("gradlew.bat" if os.name == "nt" else "gradlew")
    if wrapper.exists():
        if os.name != "nt":
            wrapper.chmod(0o755)
        cmd = [str(wrapper)]
    else:
        gradle = shutil.which("gradle") or shutil.which("gradle.bat")
        if not gradle:
            return False, "No gradlew in the project and no `gradle` on this PC's PATH.", None
        cmd = [gradle]
    cmd += ["assembleDebug", "-Dorg.gradle.jvmargs=-Xmx3g"]
    env = dict(os.environ)
    if CFG["sdk"] and Path(CFG["sdk"]).exists():
        env["ANDROID_HOME"] = str(CFG["sdk"])
    res = subprocess.run(cmd, cwd=proj, env=env, capture_output=True, text=True, timeout=BUILD_TIMEOUT)
    apks = sorted(proj.glob("app/build/outputs/apk/debug/*.apk"))
    if res.returncode == 0 and apks:
        return True, "", apks[0].read_bytes()
    return False, (res.stdout + "\n" + res.stderr).strip()[-3500:], None


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        print(f"[agent] {self.address_string()} {fmt % args}", flush=True)

    def _send(self, code: int, body: bytes = b"", ctype: str = "application/json") -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            return self._send(200, json.dumps({"status": "ok", "busy": STATE["busy"]}).encode())
        self._send(404, b'{"error":"not found"}')

    def do_POST(self):
        if self.path != "/build":
            return self._send(404, b'{"error":"not found"}')
        if not hmac.compare_digest(self.headers.get("X-Build-Token", ""), CFG["token"]):
            return self._send(401, b'{"error":"bad token"}')
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > MAX_UPLOAD:
            return self._send(413, b'{"error":"upload empty or too large"}')
        if not LOCK.acquire(blocking=False):
            return self._send(409, b'{"error":"agent busy with another build"}')
        STATE["busy"] = True
        try:
            data = self.rfile.read(length)
            print(f"[agent] build requested ({length // 1024} KB)", flush=True)
            ok, text, apk = run_build(data)
            if ok:
                print("[agent] build OK", flush=True)
                return self._send(200, apk, "application/vnd.android.package-archive")
            print("[agent] build FAILED", flush=True)
            self._send(422, json.dumps({"log": text}).encode())
        except Exception as exc:
            self._send(422, json.dumps({"log": f"agent error: {exc}"}).encode())
        finally:
            STATE["busy"] = False
            LOCK.release()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8090)
    ap.add_argument("--node-dir", default=os.environ.get("AI_NODE_DIR", r"C:\ai-node"))
    ap.add_argument("--token-file", default="")
    ap.add_argument("--host", default="0.0.0.0")
    args = ap.parse_args()
    node_dir = Path(args.node_dir)
    token_file = Path(args.token_file) if args.token_file else node_dir / "agent_token.txt"
    CFG["token"] = os.environ.get("BUILD_AGENT_TOKEN") or (token_file.read_text().strip() if token_file.exists() else "")
    if not CFG["token"]:
        raise SystemExit(f"No token: set BUILD_AGENT_TOKEN or create {token_file} (pc_node.py setup does this).")
    CFG["root"], CFG["sdk"] = node_dir / "builds", node_dir / "android-sdk"
    print(f"[agent] listening on {args.host}:{args.port}", flush=True)
    ThreadingHTTPServer((args.host, args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
