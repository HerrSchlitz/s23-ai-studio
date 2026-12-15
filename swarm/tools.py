"""Tool registry shared by the in-process agents (orchestrator) and the MCP stdio server.

Each tool is a plain Python function returning a string. Add a tool with @tool(...) and it
appears in both places automatically (agents only see the tools whitelisted per role).
"""
from __future__ import annotations

import inspect
import os
import re
import shutil
import subprocess

import build_manager
import re_analyzer
import router
from common import (APKTOOL_DIR, DECOMPILED_DIR, TARGET_APK_DIR, WORKSPACE_DIR, load_config, safe_join)

TOOLS: dict[str, dict] = {}
STR = {"type": "string"}
MAX_RESULT = 6000


def tool(name: str, description: str, props: dict | None = None, required: tuple | list = ()):
    def deco(fn):
        TOOLS[name] = {"fn": fn, "description": description,
                       "schema": {"type": "object", "properties": props or {}, "required": list(required)}}
        return fn
    return deco


def openai_specs(names: list[str] | None = None) -> list[dict]:
    return [{"type": "function", "function": {"name": n, "description": t["description"], "parameters": t["schema"]}}
            for n, t in TOOLS.items() if names is None or n in names]


def mcp_specs() -> list[dict]:
    return [{"name": n, "description": t["description"], "inputSchema": t["schema"]} for n, t in TOOLS.items()]


def call(name: str, args: dict | None) -> str:
    entry = TOOLS.get(name)
    if not entry:
        return f"Error: unknown tool '{name}'. Available: {', '.join(TOOLS)}"
    fn = entry["fn"]
    allowed = set(inspect.signature(fn).parameters)
    clean = {k: v for k, v in (args or {}).items() if k in allowed}
    try:
        return str(fn(**clean))[:MAX_RESULT]
    except TypeError as exc:
        return f"Error: bad arguments for {name}: {exc}"
    except Exception as exc:
        return f"Error: {exc}"


# ------------------------------------------------------------------ workspace / code
@tool("list_workspace_files", "List the files of the Android project in workspace/.")
def list_workspace_files() -> str:
    if not WORKSPACE_DIR.exists():
        return "Workspace not initialised yet (it is created on the first build)."
    skip = {".git", ".gradle", "build", ".kotlin", ".idea"}
    files = [p.relative_to(WORKSPACE_DIR).as_posix() for p in WORKSPACE_DIR.rglob("*")
             if p.is_file() and not any(part in skip for part in p.relative_to(WORKSPACE_DIR).parts)]
    return "\n".join(sorted(files))


@tool("read_workspace_file", "Read one file from the Android project (path relative to workspace/).",
      {"path": STR}, ["path"])
def read_workspace_file(path: str) -> str:
    target = safe_join(WORKSPACE_DIR, path)
    if not target.is_file():
        return f"File not found: {path}"
    return target.read_text(errors="ignore")


@tool("read_decompiled_file", "Read a file from the decompiled APK (path relative to .decompiled_tmp/, "
      "e.g. resources/AndroidManifest.xml or sources/com/foo/MainActivity.java).", {"path": STR}, ["path"])
def read_decompiled_file(path: str) -> str:
    target = safe_join(DECOMPILED_DIR, path)
    if not target.is_file():
        return f"File not found: {path}"
    return target.read_text(errors="ignore")


@tool("search_code", "Search with ripgrep/grep. target = workspace | decompiled | apktool.",
      {"query": STR, "target": {"type": "string", "enum": ["workspace", "decompiled", "apktool"]}}, ["query"])
def search_code(query: str, target: str = "workspace") -> str:
    base = {"workspace": WORKSPACE_DIR, "decompiled": DECOMPILED_DIR, "apktool": APKTOOL_DIR}.get(target)
    if base is None or not base.exists():
        return f"Target '{target}' is not available yet."
    if shutil.which("rg"):
        cmd = ["rg", "-n", "--max-count", "30", "-e", query, "--", str(base)]
    else:
        cmd = ["grep", "-rnI", "-m", "30", "-e", query, "--", str(base)]
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=60).stdout
    return out.replace(str(base) + os.sep, "")[:5000] or "No matches."


@tool("ensure_android_permission", "Add a <uses-permission> tag to the workspace AndroidManifest.xml if missing.",
      {"permission": STR}, ["permission"])
def ensure_android_permission(permission: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_.]+", permission or ""):
        return "Invalid permission name."
    manifest = WORKSPACE_DIR / "app" / "src" / "main" / "AndroidManifest.xml"
    if not manifest.exists():
        return "AndroidManifest.xml not found (workspace not initialised)."
    full = permission if permission.startswith("android.permission.") else f"android.permission.{permission.upper()}"
    text = manifest.read_text()
    if full in text:
        return f"{full} already present."
    tag = f'    <uses-permission android:name="{full}" />\n\n    <application'
    manifest.write_text(text.replace("    <application", tag, 1))
    return f"Added {full}."


# --------------------------------------------------------------------- APK analysis
@tool("decompile_apk", "Decompile an APK from target-apk/ with JADX (newest APK if no name is given).",
      {"apk_name": STR})
def decompile_apk(apk_name: str = "") -> str:
    apk = re_analyzer.find_apk(apk_name)
    if not apk:
        return f"No APK found in {TARGET_APK_DIR.name}/."
    out = re_analyzer.decompile(apk, lambda m: None)
    return f"Decompiled {apk.name} into {out.name}/ (sources/ and resources/)."


@tool("apktool_decode", "Decode an APK's resources and smali with apktool into .apktool_tmp/.", {"apk_name": STR})
def apktool_decode(apk_name: str = "") -> str:
    apk = re_analyzer.find_apk(apk_name)
    if not apk:
        return f"No APK found in {TARGET_APK_DIR.name}/."
    out = re_analyzer.apktool_decode(apk, lambda m: None)
    return f"Decoded {apk.name} into {out.name}/."


# ------------------------------------------------------------------- mesh / builds
@tool("mesh_status", "Show which LLM nodes (PC over Meshnet, cloud API, phone) are currently reachable.")
def mesh_status() -> str:
    return router.format_status(router.status())


@tool("wake_pc", "Send Wake-on-LAN to a PC node and wait for it to answer (phone must be on the same LAN).",
      {"node_name": STR})
def wake_pc(node_name: str = "") -> str:
    cfg = load_config()
    nodes = [n for n in cfg.get("nodes", []) if n.get("mac") and (not node_name or n["name"] == node_name)]
    if not nodes:
        return "No node with a \"mac\" is configured in mesh_config.json."
    node = nodes[0]
    wait = float(cfg.get("wol", {}).get("wait_seconds", 90))
    lines: list[str] = []
    up = router.wake_node(node, None, wait, lines.append)
    return "\n".join(lines) + ("\nPC is online." if up else
                               "\nNo answer. Check BIOS/NIC Wake-on-LAN and that pc_node_start runs at login.")


@tool("build_apk", "Build the workspace into an APK (PC agent -> GitHub Actions -> local) and copy it to Downloads.",
      {"backend": {"type": "string", "enum": ["", "pc", "github", "local"]}})
def build_apk(backend: str = "") -> str:
    lines: list[str] = []
    result = build_manager.build_apk(lines.append, [backend] if backend else None)
    if result.ok:
        dest = build_manager.deliver_apk(result.apk)
        return f"Built with '{result.backend}'. APK: {dest}"
    return "\n".join(lines) + f"\nBUILD FAILED ({result.backend}):\n{result.log}"


@tool("install_apk", "Open Android's package installer for the last built APK.")
def install_apk() -> str:
    return build_manager.install_apk()


@tool("publish_workspace_to_github", "Create a GitHub repo (via gh) and push the workspace project to it.",
      {"repo_name": STR, "private": {"type": "boolean"}, "description": STR}, ["repo_name"])
def publish_workspace_to_github(repo_name: str, private: bool = True, description: str = "Built by S23 AI Studio") -> str:
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", repo_name or ""):
        return "Invalid repo name (letters, digits, - _ . only)."
    if not WORKSPACE_DIR.exists():
        return "Nothing to publish: workspace/ does not exist."
    if not (shutil.which("gh") and shutil.which("git")):
        return "git and gh are required (pkg install git gh) and `gh auth login` must be done once."

    def run(cmd):
        r = subprocess.run(cmd, cwd=WORKSPACE_DIR, capture_output=True, text=True, timeout=300)
        return r.returncode, f"$ {' '.join(cmd)}\n{(r.stdout + r.stderr).strip()}"

    out = []
    steps = [["git", "init", "-b", "main"] if not (WORKSPACE_DIR / ".git").exists() else ["git", "status", "--short"],
             ["git", "add", "-A"], ["git", "commit", "-m", "Initial commit from S23 AI Studio"],
             ["gh", "repo", "create", repo_name, "--private" if private else "--public", "--description", description]]
    for step in steps:
        code, text = run(step)
        out.append(text)
        if code != 0 and "nothing to commit" not in text and "already exists" not in text:
            return "\n".join(out)
    _, slug = run(["gh", "repo", "view", repo_name, "--json", "nameWithOwner", "-q", ".nameWithOwner"])
    slug = slug.splitlines()[-1].strip()
    run(["git", "remote", "remove", "publish"])
    run(["git", "remote", "add", "publish", f"https://github.com/{slug}.git"])
    run(["gh", "auth", "setup-git"])
    code, text = run(["git", "push", "-u", "publish", "HEAD:main"])
    out.append(text)
    return "\n".join(out) + (f"\nPublished: https://github.com/{slug}" if code == 0 else "")
