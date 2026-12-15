#!/usr/bin/env python3
"""Mobile web UI served from Termux (standard library only).

    ./start.sh web      ->  open the printed http://127.0.0.1:7860/?t=<token> link in Chrome/Samsung Internet

Security: binds to 127.0.0.1 by default, rejects foreign Host headers (DNS rebinding) and requires a
random per-launch token on every API call (cross-site request forgery). Use --lan to bind 0.0.0.0.
"""
from __future__ import annotations

import argparse
import hmac
import json
import os
import re
import secrets
import shutil
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import orchestrator
import router
from common import TARGET_APK_DIR, load_config, load_env, WORKSPACE_DIR, BLUEPRINT_FILE

TOKEN = secrets.token_urlsafe(18)
MAX_UPLOAD = 500 * 1024 * 1024


class Job:
    def __init__(self):
        self.lock = threading.Lock()
        self.lines: list[str] = []
        self.name = ""
        self.running = False

    def log(self, msg: str = "") -> None:
        with self.lock:
            self.lines.extend(str(msg).splitlines() or [""])
            del self.lines[:-3000]

    def start(self, action: str, text: str) -> bool:
        with self.lock:
            if self.running:
                return False
            self.running, self.name, self.lines = True, action, [f"--- {action} started ---"]
        threading.Thread(target=self._run, args=(action, text), daemon=True).start()
        return True

    def _run(self, action: str, text: str) -> None:
        try:
            orchestrator.ACTIONS[action](text, self.log)
        except Exception as exc:  # surface everything in the UI log
            self.log(f"[!] {type(exc).__name__}: {exc}")
        finally:
            self.log(f"--- {action} finished ---")
            self.running = False


JOB = Job()

PAGE = r"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>S23 AI Studio</title>
<style>
:root{--bg:#f4f6f8;--card:#fff;--fg:#15181c;--mut:#667085;--acc:#2563eb;--ok:#16a34a;--bad:#dc2626;--bd:#dde2e8}
@media(prefers-color-scheme:dark){:root{--bg:#0d1014;--card:#171b21;--fg:#e8eaed;--mut:#9aa4b2;--acc:#6ea8fe;--bd:#2b323c}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.45 system-ui,sans-serif;padding:12px 12px 40px;max-width:720px;margin:auto}
h1{font-size:19px;margin:6px 2px 12px}h2{font-size:14px;margin:0 0 8px;color:var(--mut);text-transform:uppercase;letter-spacing:.04em}
.card{background:var(--card);border:1px solid var(--bd);border-radius:12px;padding:12px;margin-bottom:12px}
textarea,input,select{width:100%;padding:10px;border-radius:8px;border:1px solid var(--bd);background:var(--bg);color:var(--fg);font:inherit;margin-bottom:8px}
textarea{min-height:84px}button{background:var(--acc);color:#fff;border:0;border-radius:8px;padding:10px 14px;font:inherit;font-weight:600;margin:0 6px 6px 0}
button.s{background:transparent;color:var(--acc);border:1px solid var(--acc)}button:disabled{opacity:.5}
.chip{display:inline-block;padding:3px 9px;border-radius:99px;font-size:12.5px;margin:0 6px 6px 0;border:1px solid var(--bd)}
.up{color:var(--ok);border-color:var(--ok)}.down{color:var(--bad);border-color:var(--bad)}.off{color:var(--mut)}
pre{margin:0;white-space:pre-wrap;word-break:break-word;font:12.5px/1.4 ui-monospace,monospace;max-height:55vh;overflow:auto}
</style></head><body>
<h1>S23 AI Studio <span id="busy" class="chip off">idle</span></h1>
<div class="card"><h2>Mesh</h2><div id="nodes">checking...</div><button class="s" onclick="run('wake')">Wake PC</button><button class="s" onclick="refresh()">Refresh</button></div>
<div class="card"><h2>Build an app</h2><textarea id="goal" placeholder="Describe the Android app you want..."></textarea>
<button onclick="run('build',goal.value)">Build APK</button><button class="s" onclick="run('review')">Review code</button><button class="s" onclick="run('install')">Install APK</button></div>
<div class="card"><h2>Analyze an APK</h2><input type="file" id="file" accept=".apk"><button class="s" onclick="upload()">Upload to target-apk/</button>
<select id="apk"></select><button onclick="run('analyze',apk.value)">Analyze</button><button class="s" onclick="run('blueprint_build')">Build from blueprint</button>
<input id="q" placeholder="Ask about the decompiled APK (permissions, API URLs...)"><button class="s" onclick="run('ask',q.value)">Ask</button></div>
<div class="card"><h2>Project</h2><input id="repo" placeholder="GitHub repo name to publish to"><button class="s" onclick="run('publish',repo.value)">Publish workspace</button><button class="s" onclick="if(confirm('Reset workspace?'))run('reset')">Reset workspace</button></div>
<div class="card"><h2>Log</h2><pre id="log"></pre></div>
<script>
const T=new URLSearchParams(location.search).get('t')||'';let since=0;const $=id=>document.getElementById(id);
const api=(p,o={})=>fetch(p,{...o,headers:{'X-Token':T,...(o.headers||{})}}).then(r=>r.json());
async function refresh(){try{const s=await api('/api/status');
$('nodes').innerHTML=s.nodes.map(n=>`<span class="chip ${n.up?'up':n.enabled?'down':'off'}">${n.up?'●':n.enabled?'○':'–'} ${esc(n.name)}</span>`).join('');
$('apk').innerHTML=s.apks.length?s.apks.map(a=>`<option>${esc(a)}</option>`).join(''):'<option value="">(no APKs uploaded)</option>';}catch(e){$('nodes').textContent='API error (bad token?)'}}
const esc=t=>t.replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
async function run(action,text=''){const r=await api('/api/job',{method:'POST',body:JSON.stringify({action,text})});if(r.error)alert(r.error);}
async function upload(){const f=$('file').files[0];if(!f)return alert('Choose an .apk first');
const r=await api('/api/upload?name='+encodeURIComponent(f.name),{method:'POST',body:f});alert(r.error||('Uploaded '+r.saved));refresh();}
async function poll(){try{const r=await api('/api/log?since='+since);if(r.lines.length){const p=$('log');p.textContent+=(p.textContent?'\n':'')+r.lines.join('\n');p.scrollTop=p.scrollHeight;}
since=r.next;$('busy').textContent=r.running?('running: '+r.name):'idle';$('busy').className='chip '+(r.running?'up':'off');}catch(e){}setTimeout(poll,1000)}
refresh();poll();setInterval(refresh,20000);
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    server_version = "S23Studio/1.0"
    allowed_hosts: set[str] | None = None

    def log_message(self, fmt, *args):  # keep the Termux console quiet
        pass

    def _send(self, code: int, body, ctype: str = "application/json") -> None:
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def _host_ok(self) -> bool:
        return self.allowed_hosts is None or self.headers.get("Host", "") in self.allowed_hosts

    def _token_ok(self) -> bool:
        return hmac.compare_digest(self.headers.get("X-Token", ""), TOKEN)

    def do_GET(self):
        if not self._host_ok():
            return self._send(403, {"error": "bad host"})
        url = urlparse(self.path)
        if url.path == "/":
            return self._send(200, PAGE.encode(), "text/html; charset=utf-8")
        if not self._token_ok():
            return self._send(401, {"error": "bad token"})
        if url.path == "/api/status":
            return self._send(200, {
                "nodes": router.status(), "running": JOB.running,
                "apks": sorted(p.name for p in TARGET_APK_DIR.glob("*.apk")),
                "workspace": WORKSPACE_DIR.exists(), "blueprint": BLUEPRINT_FILE.exists()})
        if url.path == "/api/log":
            try:
                since = max(0, int(parse_qs(url.query).get("since", ["0"])[0]))
            except ValueError:
                since = 0
            with JOB.lock:
                total = len(JOB.lines)
                lines = JOB.lines[since:] if since <= total else JOB.lines[:]
                return self._send(200, {"lines": lines, "next": total, "running": JOB.running, "name": JOB.name})
        self._send(404, {"error": "not found"})

    def do_POST(self):
        if not self._host_ok():
            return self._send(403, {"error": "bad host"})
        if not self._token_ok():
            return self._send(401, {"error": "bad token"})
        url = urlparse(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        if url.path == "/api/job":
            try:
                req = json.loads(self.rfile.read(min(length, 1_000_000)) or b"{}")
            except json.JSONDecodeError:
                return self._send(400, {"error": "bad json"})
            action = req.get("action", "")
            if action not in orchestrator.ACTIONS:
                return self._send(400, {"error": f"unknown action '{action}'"})
            if not JOB.start(action, str(req.get("text", ""))):
                return self._send(409, {"error": "another job is still running"})
            return self._send(200, {"started": action})
        if url.path == "/api/upload":
            name = os.path.basename(parse_qs(url.query).get("name", [""])[0])
            name = re.sub(r"[^A-Za-z0-9._-]", "_", name)
            if not name.lower().endswith(".apk"):
                return self._send(400, {"error": "only .apk files are accepted"})
            if length <= 0 or length > MAX_UPLOAD:
                return self._send(413, {"error": "file empty or larger than 500 MB"})
            TARGET_APK_DIR.mkdir(exist_ok=True)
            dest = TARGET_APK_DIR / name
            remaining = length
            with open(dest, "wb") as fh:
                while remaining > 0:
                    chunk = self.rfile.read(min(1 << 20, remaining))
                    if not chunk:
                        break
                    fh.write(chunk)
                    remaining -= len(chunk)
            if remaining:
                dest.unlink(missing_ok=True)
                return self._send(400, {"error": "upload interrupted"})
            return self._send(200, {"saved": name})
        self._send(404, {"error": "not found"})


def main() -> None:
    load_env()
    cfg = load_config().get("web_ui", {})
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default=cfg.get("host", "127.0.0.1"))
    ap.add_argument("--port", type=int, default=int(cfg.get("port", 7860)))
    ap.add_argument("--lan", action="store_true", help="bind 0.0.0.0 (other devices on your network can reach it)")
    args = ap.parse_args()
    host = "0.0.0.0" if args.lan else args.host
    if host in ("127.0.0.1", "localhost"):
        Handler.allowed_hosts = {f"127.0.0.1:{args.port}", f"localhost:{args.port}"}
    try:
        server = ThreadingHTTPServer((host, args.port), Handler)
    except OSError as exc:
        raise SystemExit(f"Cannot bind {host}:{args.port} ({exc}). Is the web UI already running?")
    url = f"http://127.0.0.1:{args.port}/?t={TOKEN}"
    print(f"S23 AI Studio web UI running.\nOpen:  {url}\n(Ctrl+C to stop)")
    if shutil.which("termux-open-url"):
        os.system(f'termux-open-url "{url}" >/dev/null 2>&1 &')
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
