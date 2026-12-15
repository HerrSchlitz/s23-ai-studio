"""APK build backends with automatic failover:  PC build agent -> GitHub Actions -> local Gradle.

Only *infrastructure* problems (PC offline, no gh login, ...) fall through to the next backend.
A genuine compile error is returned immediately so the Coder agent can fix it.
"""
from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path

from common import (APK_NAME, OUTPUT_DIR, PLACEHOLDER_HOSTS, WORKSPACE_DIR, apk_dest_dir,
                    http_json, http_request, load_config, log as _log)
from router import wake_node

EXCLUDE_DIRS = {".git", ".gradle", "build", ".idea", ".kotlin", "__pycache__"}
EXCLUDE_FILES = {"local.properties"}
DEBUG_APK_GLOB = "app/build/outputs/apk/debug/*.apk"


@dataclass
class BuildResult:
    ok: bool
    backend: str
    apk: Path | None = None
    log: str = ""
    infra: bool = False  # True = this backend was unavailable (not a code problem)


def zip_workspace() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in WORKSPACE_DIR.rglob("*"):
            rel = path.relative_to(WORKSPACE_DIR)
            if (not path.is_file() or path.name in EXCLUDE_FILES
                    or any(part in EXCLUDE_DIRS for part in rel.parts)):
                continue
            zf.write(path, rel.as_posix())
    return buf.getvalue()


def _find_debug_apk(root: Path) -> Path | None:
    found = sorted(root.glob(DEBUG_APK_GLOB))
    return found[0] if found else None


# ----------------------------------------------------------------------------- PC
def build_on_pc(cfg: dict, log=_log) -> BuildResult:
    bcfg = cfg.get("build", {})
    token = os.environ.get(bcfg.get("agent_token_env", "BUILD_AGENT_TOKEN"), "")
    nodes = sorted((n for n in cfg.get("nodes", [])
                    if n.get("enabled", True) and n.get("build_agent_port")
                    and n.get("host", "") not in PLACEHOLDER_HOSTS),
                   key=lambda n: n.get("priority", 99))
    if not nodes:
        return BuildResult(False, "pc", log="no PC node with build_agent_port configured", infra=True)
    if not token:
        return BuildResult(False, "pc", log="BUILD_AGENT_TOKEN is not set in .env", infra=True)

    wol = cfg.get("wol", {})
    notes = []
    for node in nodes:
        base = f"http://{node['host']}:{int(node['build_agent_port'])}"

        def healthy(base=base):
            return http_json("GET", f"{base}/health", timeout=2.0)[0] == 200

        if not healthy():
            if node.get("mac") and wol.get("auto_wake_for_builds", True):
                log(f"    PC node '{node['name']}' is offline - sending Wake-on-LAN...")
                if not wake_node(node, healthy, float(wol.get("wait_seconds", 90)), log):
                    notes.append(f"{node['name']}: did not wake")
                    continue
            else:
                notes.append(f"{node['name']}: offline")
                continue
        log(f"    Uploading workspace to build agent on '{node['name']}'...")
        status, raw, _ = http_request("POST", f"{base}/build", zip_workspace(),
                                      {"X-Build-Token": token, "Content-Type": "application/zip"}, timeout=1800)
        if status == 200:
            OUTPUT_DIR.mkdir(exist_ok=True)
            apk = OUTPUT_DIR / "pc-app-debug.apk"
            apk.write_bytes(raw)
            return BuildResult(True, "pc", apk=apk)
        if status == 422:
            try:
                text = json.loads(raw).get("log", "")
            except Exception:
                text = raw.decode("utf-8", "replace")
            return BuildResult(False, "pc", log=text[-3500:], infra=False)
        notes.append(f"{node['name']}: HTTP {status} {raw[:120].decode('utf-8', 'replace')}")
    return BuildResult(False, "pc", log="; ".join(notes), infra=True)


# ------------------------------------------------------------------------- GitHub
def _run(cmd: list[str], cwd: Path | None = None, timeout: int = 180) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)


def build_on_github(cfg: dict, log=_log) -> BuildResult:
    gcfg = cfg.get("build", {}).get("github", {})
    repo = gcfg.get("repo") or os.environ.get("GITHUB_BUILD_REPO", "")
    branch = gcfg.get("branch", "main")
    workflow = gcfg.get("workflow", "build-apk.yml")

    def infra(msg: str) -> BuildResult:
        return BuildResult(False, "github", log=msg, infra=True)

    if not (shutil.which("gh") and shutil.which("git")):
        return infra("git / gh not installed (pkg install git gh)")
    if not repo:
        return infra("set build.github.repo in mesh_config.json or GITHUB_BUILD_REPO in .env")
    if not WORKSPACE_DIR.exists():
        return infra("workspace/ does not exist")
    if _run(["gh", "auth", "status"]).returncode != 0:
        return infra("not logged in: run `gh auth login` once")

    try:
        if _run(["gh", "repo", "view", repo]).returncode != 0:
            if not gcfg.get("create_if_missing", True):
                return infra(f"GitHub repo {repo} does not exist")
            log(f"    Creating private build repo {repo}...")
            created = _run(["gh", "repo", "create", repo, "--private",
                            "--description", "APK builds from S23 AI Studio"])
            if created.returncode != 0:
                return infra(f"could not create {repo}: {created.stderr.strip()[:200]}")

        ws = WORKSPACE_DIR
        if not (ws / ".git").exists():
            _run(["git", "init", "-b", branch], ws)
        if not _run(["git", "config", "user.email"], ws).stdout.strip():
            _run(["git", "config", "user.email", "swarm@localhost"], ws)
            _run(["git", "config", "user.name", "S23 AI Swarm"], ws)
        remote = f"https://github.com/{repo}.git"
        if _run(["git", "remote", "get-url", "origin"], ws).returncode == 0:
            _run(["git", "remote", "set-url", "origin", remote], ws)
        else:
            _run(["git", "remote", "add", "origin", remote], ws)
        _run(["gh", "auth", "setup-git"], ws)

        (ws / ".build-stamp").write_text(str(time.time()))  # guarantees a new commit => a new run
        _run(["git", "add", "-A"], ws)
        commit = _run(["git", "commit", "-m", f"AI build {time.strftime('%Y-%m-%d %H:%M:%S')}"], ws)
        if commit.returncode != 0:
            return infra(f"git commit failed: {(commit.stdout + commit.stderr)[-200:]}")
        sha = _run(["git", "rev-parse", "HEAD"], ws).stdout.strip()
        log(f"    Pushing {sha[:8]} to {repo}@{branch} (dedicated build repo; history is overwritten)...")
        push = _run(["git", "push", "-f", "origin", f"HEAD:{branch}"], ws, timeout=300)
        if push.returncode != 0:
            return infra(f"git push failed: {push.stderr.strip()[-250:]}")

        run_id = None
        for _ in range(24):  # up to ~2 min for Actions to pick the push up
            listing = _run(["gh", "run", "list", "--repo", repo, "--workflow", workflow, "--commit", sha,
                            "--json", "databaseId,status,conclusion", "--limit", "1"])
            try:
                runs = json.loads(listing.stdout or "[]")
            except json.JSONDecodeError:
                runs = []
            if runs:
                run_id = runs[0]["databaseId"]
                break
            time.sleep(5)
        if run_id is None:
            return infra("no workflow run started - are GitHub Actions enabled for the repo?")

        log(f"    GitHub Actions run {run_id} started; waiting for the build...")
        deadline = time.time() + float(gcfg.get("poll_timeout_s", 1500))
        last = ""
        view = {}
        while time.time() < deadline:
            res = _run(["gh", "run", "view", str(run_id), "--repo", repo, "--json", "status,conclusion"])
            try:
                view = json.loads(res.stdout or "{}")
            except json.JSONDecodeError:
                view = {}
            if view.get("status") != last:
                last = view.get("status", "")
                log(f"    ... run status: {last or 'unknown'}")
            if view.get("status") == "completed":
                break
            time.sleep(10)
        else:
            return infra("timed out waiting for the GitHub Actions run")

        if view.get("conclusion") != "success":
            failed = _run(["gh", "run", "view", str(run_id), "--repo", repo, "--log-failed"], timeout=120)
            return BuildResult(False, "github", log=(failed.stdout + failed.stderr)[-3500:], infra=False)

        dl_dir = OUTPUT_DIR / "cloud"
        shutil.rmtree(dl_dir, ignore_errors=True)
        dl_dir.mkdir(parents=True, exist_ok=True)
        got = _run(["gh", "run", "download", str(run_id), "--repo", repo, "-n", "app-debug-apk", "-D", str(dl_dir)])
        apks = sorted(dl_dir.rglob("*.apk"))
        if got.returncode != 0 or not apks:
            return infra(f"artifact download failed: {got.stderr.strip()[-200:]}")
        return BuildResult(True, "github", apk=apks[0])
    except subprocess.TimeoutExpired as exc:
        return infra(f"command timed out: {exc.cmd}")


# -------------------------------------------------------------------------- local
def build_local(cfg: dict, log=_log) -> BuildResult:
    gradlew = WORKSPACE_DIR / ("gradlew.bat" if os.name == "nt" else "gradlew")
    runner = str(gradlew) if gradlew.exists() else shutil.which("gradle")
    if not runner:
        return BuildResult(False, "local", log="no gradlew in workspace and no gradle on PATH", infra=True)
    cmd = [runner, "assembleDebug", "--no-daemon", "-Dorg.gradle.jvmargs=-Xmx2048m"]
    aapt2 = Path(os.environ.get("PREFIX", "/data/data/com.termux/files/usr")) / "bin" / "aapt2"
    if aapt2.exists():  # Termux: Maven's x86 aapt2 cannot run on ARM
        cmd.append(f"-Pandroid.aapt2FromMavenOverride={aapt2}")
    env = {**os.environ, "ANDROID_HOME": os.environ.get("ANDROID_HOME", str(Path.home() / "android-sdk"))}
    log("    Running Gradle on this device (slow; keep Termux unrestricted in battery settings)...")
    try:
        res = subprocess.run(cmd, cwd=WORKSPACE_DIR, env=env, capture_output=True, text=True, timeout=3600)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return BuildResult(False, "local", log=f"could not run Gradle: {exc}", infra=True)
    apk = _find_debug_apk(WORKSPACE_DIR)
    if res.returncode == 0 and apk:
        return BuildResult(True, "local", apk=apk)
    return BuildResult(False, "local", log=(res.stdout + "\n" + res.stderr).strip()[-3500:], infra=False)


BACKENDS = {"pc": build_on_pc, "github": build_on_github, "local": build_local}


def build_apk(log=_log, order: list[str] | None = None) -> BuildResult:
    cfg = load_config()
    order = order or cfg.get("build", {}).get("order", ["pc", "github", "local"])
    notes = []
    for name in order:
        fn = BACKENDS.get(name)
        if fn is None:
            continue
        log(f"[build] trying backend: {name}")
        result = fn(cfg, log)
        if result.ok or not result.infra:
            return result
        notes.append(f"{name}: {result.log}")
        log(f"[build] {name} unavailable -> {result.log[:200]}")
    return BuildResult(False, "none", log="No build backend available:\n  " + "\n  ".join(notes), infra=True)


def deliver_apk(apk: Path) -> Path:
    dest = apk_dest_dir() / APK_NAME
    shutil.copy2(apk, dest)
    return dest


def install_apk(path: Path | None = None) -> str:
    """Open Android's package installer (needs 'Install unknown apps' allowed for Termux once)."""
    path = path or (apk_dest_dir() / APK_NAME)
    if not path.exists():
        return f"{path} does not exist yet - build an app first."
    opener = shutil.which("termux-open")
    if not opener:
        return f"termux-open not found. Install manually from: {path}"
    subprocess.run([opener, "--view", "--content-type", "application/vnd.android.package-archive", str(path)],
                   capture_output=True, timeout=30)
    return f"Opened the Android installer for {path}"
