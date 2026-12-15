#!/usr/bin/env python3
"""Windows 10/11 PC node manager (standard library only).

    python pc_node.py setup    download llama.cpp (CUDA), Android SDK, models for your VRAM; create build token
    python pc_node.py start    detect GPUs, pick the biggest model tier that fits, start build agent + llama-server
    python pc_node.py status   show detected GPUs, chosen tier, token

Add a second GPU later -> just run `setup` again (downloads the bigger tier) and `start`: no config edits.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
NODE_DIR = Path(os.environ.get("AI_NODE_DIR", r"C:\ai-node"))
LLAMA_DIR, MODELS_DIR, SDK_DIR = NODE_DIR / "llama-bin", NODE_DIR / "models", NODE_DIR / "android-sdk"
TOKEN_FILE = NODE_DIR / "agent_token.txt"
LLM_PORT, AGENT_PORT = 8080, 8090
CMDLINE_TOOLS_URL = "https://dl.google.com/android/repository/commandlinetools-win-11076708_latest.zip"
UA = {"User-Agent": "s23-ai-studio-pc-node"}


def load_models() -> dict:
    return json.loads((HERE / "models.json").read_text())


def fetch(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
        return r.read()


def download(url: str, dest: Path) -> None:
    """Resumable download with simple progress output."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    have = part.stat().st_size if part.exists() else 0
    headers = dict(UA)
    if have:
        headers["Range"] = f"bytes={have}-"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=60) as resp:
        resumed = resp.status == 206
        total = int(resp.headers.get("Content-Length") or 0) + (have if resumed else 0)
        done = have if resumed else 0
        last = -1
        with open(part, "ab" if resumed else "wb") as fh:
            while chunk := resp.read(1 << 20):
                fh.write(chunk)
                done += len(chunk)
                pct = int(done * 100 / total) if total else 0
                if pct // 5 != last // 5:
                    print(f"    {dest.name}: {pct}%  ({done >> 20} MB)", flush=True)
                    last = pct
    part.replace(dest)


def detect_gpus() -> list[tuple[str, int]]:
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    gpus = []
    for line in out.strip().splitlines():
        name, _, mib = line.rpartition(",")
        if mib.strip().isdigit():
            gpus.append((name.strip(), int(mib.strip())))
    return gpus


def vram_gb(gpus) -> float:
    return sum(m for _, m in gpus) / 1024


def tier_files_present(tier: dict) -> bool:
    return all((MODELS_DIR / f["name"]).exists() for f in tier["files"])


def choose_tier(models: dict, total_gb: float, require_files: bool = True):
    for name, tier in sorted(models["tiers"].items(), key=lambda kv: kv[1]["min_vram_gb"], reverse=True):
        if total_gb >= tier["min_vram_gb"] and (tier_files_present(tier) or not require_files):
            return name, tier
    return None, None


def ensure_firewall() -> None:
    """Allow the LLM + build-agent ports ONLY from NordVPN Meshnet's range (100.64.0.0/10)."""
    if os.name != "nt":
        return
    name = "S23-AI-Studio-Meshnet"
    if subprocess.run(["netsh", "advfirewall", "firewall", "show", "rule", f"name={name}"],
                      capture_output=True).returncode == 0:
        return
    res = subprocess.run(["netsh", "advfirewall", "firewall", "add", "rule", f"name={name}", "dir=in",
                          "action=allow", "protocol=TCP", f"localport={LLM_PORT},{AGENT_PORT}",
                          "remoteip=100.64.0.0/10"], capture_output=True, text=True)
    if res.returncode != 0:
        print("[!] Could not add the firewall rule (run this window as Administrator once).")
    else:
        print(f"[+] Firewall rule '{name}' added (ports {LLM_PORT},{AGENT_PORT} from Meshnet only).")


def get_token() -> str:
    if not TOKEN_FILE.exists():
        TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
        TOKEN_FILE.write_text(secrets.token_urlsafe(24))
    return TOKEN_FILE.read_text().strip()


def setup_llama() -> None:
    if (LLAMA_DIR / "llama-server.exe").exists():
        print("[=] llama.cpp already installed")
        return
    print("[+] Finding the latest llama.cpp CUDA 12 build...")
    rel = json.loads(fetch("https://api.github.com/repos/ggml-org/llama.cpp/releases/latest"))
    assets = {a["name"]: a["browser_download_url"] for a in rel["assets"]}
    main_zip = next((u for n, u in assets.items() if re.fullmatch(r"llama-.*-bin-win-cuda-12\.\d+-x64\.zip", n)), None)
    cudart = next((u for n, u in assets.items() if re.fullmatch(r"cudart-llama-bin-win-cuda-12\.\d+-x64\.zip", n)), None)
    if not main_zip:
        raise SystemExit("No CUDA 12 Windows asset found in the latest llama.cpp release; check the releases page.")
    for url in filter(None, [main_zip, cudart]):
        zpath = NODE_DIR / Path(url).name
        download(url, zpath)
        with zipfile.ZipFile(zpath) as zf:
            zf.extractall(LLAMA_DIR)
        zpath.unlink()
    print(f"[+] llama.cpp {rel.get('tag_name', '')} installed")


def setup_sdk() -> None:
    sdkmgr = SDK_DIR / "cmdline-tools" / "latest" / "bin" / "sdkmanager.bat"
    if not sdkmgr.exists():
        print("[+] Downloading Android command-line tools...")
        zpath = NODE_DIR / "cmdline-tools.zip"
        download(CMDLINE_TOOLS_URL, zpath)
        tmp = NODE_DIR / "_cmdtools"
        with zipfile.ZipFile(zpath) as zf:
            zf.extractall(tmp)
        (SDK_DIR / "cmdline-tools").mkdir(parents=True, exist_ok=True)
        (tmp / "cmdline-tools").replace(SDK_DIR / "cmdline-tools" / "latest")
        zpath.unlink()
    print("[+] Installing SDK platform 35 + build-tools 34 (needs JDK 17 on PATH)...")
    base = [str(sdkmgr), f"--sdk_root={SDK_DIR}"]
    subprocess.run(base + ["--licenses"], input="y\n" * 30, text=True, capture_output=True)
    res = subprocess.run(base + ["platforms;android-35", "build-tools;34.0.0"], capture_output=True, text=True)
    if res.returncode != 0:
        print("[!] sdkmanager failed (is JDK 17 installed and on PATH?):\n" + res.stdout[-500:] + res.stderr[-500:])


def setup_models(all_tiers: bool) -> None:
    models = load_models()
    gpus = detect_gpus()
    total = vram_gb(gpus)
    if not gpus:
        print("[!] nvidia-smi found no GPU; downloading only the smallest tier.")
        total = models["tiers"]["7b"]["min_vram_gb"]
    wanted = [(n, t) for n, t in models["tiers"].items() if all_tiers or total >= t["min_vram_gb"]]
    print(f"[+] {total:.1f} GB VRAM detected -> downloading tiers: {', '.join(n for n, _ in wanted)}")
    for _, tier in wanted:
        for f in tier["files"]:
            dest = MODELS_DIR / f["name"]
            if dest.exists():
                print(f"[=] {f['name']} already present")
                continue
            print(f"[+] Downloading {f['name']} ...")
            download(f["url"], dest)
    d = models["draft"]
    if not (MODELS_DIR / d["name"]).exists():
        print(f"[+] Downloading draft model {d['name']} ...")
        download(d["url"], MODELS_DIR / d["name"])


def cmd_setup(args) -> None:
    NODE_DIR.mkdir(parents=True, exist_ok=True)
    setup_llama()
    setup_sdk()
    setup_models(args.all_tiers)
    token = get_token()
    print("\n==========================================================")
    print(" PC node setup complete.")
    print(f" Build token (put in the phone's .env as BUILD_AGENT_TOKEN=):\n   {token}")
    print(" Next: pc_node_start.bat   (then set host/mac in the phone's mesh_config.json)")
    print("==========================================================")


def cmd_status(args) -> None:
    models, gpus = load_models(), detect_gpus()
    print("GPUs:", ", ".join(f"{n} ({m // 1024} GB)" for n, m in gpus) or "none detected")
    name, tier = choose_tier(models, vram_gb(gpus))
    print(f"Total VRAM: {vram_gb(gpus):.1f} GB -> tier: {name or 'none (run setup)'}")
    print(f"Token file: {TOKEN_FILE} ({'exists' if TOKEN_FILE.exists() else 'missing'})")


def cmd_start(args) -> None:
    server = LLAMA_DIR / "llama-server.exe"
    if not server.exists():
        raise SystemExit("llama-server.exe not found. Run pc_node_setup.bat first.")
    models, gpus = load_models(), detect_gpus()
    total = vram_gb(gpus)
    if args.tier:
        name, tier = args.tier, models["tiers"][args.tier]
    else:
        name, tier = choose_tier(models, total)
    if not tier:
        raise SystemExit("No downloaded model fits this PC's VRAM. Run pc_node_setup.bat.")
    print(f"[+] GPUs: {', '.join(f'{n} {m // 1024}GB' for n, m in gpus) or 'none'}  ->  total {total:.1f} GB")
    print(f"[+] Model tier: {name}  ({tier['files'][0]['name']}, ctx {tier['ctx']} x{tier['np']} slots)")
    ensure_firewall()
    env = dict(os.environ, BUILD_AGENT_TOKEN=get_token())
    agent = subprocess.Popen([sys.executable, str(HERE / "build_agent.py"), "--port", str(AGENT_PORT),
                              "--node-dir", str(NODE_DIR)], env=env)
    cmd = [str(server), "-m", str(MODELS_DIR / tier["files"][0]["name"]),
           "--host", "0.0.0.0", "--port", str(LLM_PORT), "-ngl", "99", "--no-mmap",
           "-c", str(tier["ctx"]), "-np", str(tier["np"]), "-t", str(max(2, (os.cpu_count() or 8) // 2)),
           "--cont-batching", "--cache-reuse", "256", "--flash-attn", "on", "--jinja"]
    draft = MODELS_DIR / models["draft"]["name"]
    if draft.exists():
        cmd += ["-md", str(draft), "-ngld", "99", "--draft-max", "8", "--draft-min", "2"]
    if len(gpus) > 1:
        cmd += ["--split-mode", "layer", "--tensor-split", ",".join(str(m) for _, m in gpus)]
    print("[+] Starting llama-server (Ctrl+C to stop)...")
    try:
        subprocess.call(cmd)
    finally:
        agent.terminate()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("setup")
    s.add_argument("--all-tiers", action="store_true", help="also download tiers bigger than current VRAM")
    s.set_defaults(fn=cmd_setup)
    st = sub.add_parser("start")
    st.add_argument("--tier", choices=["7b", "14b", "32b"], help="force a tier")
    st.set_defaults(fn=cmd_start)
    sub.add_parser("status").set_defaults(fn=cmd_status)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
