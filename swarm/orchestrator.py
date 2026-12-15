#!/usr/bin/env python3
"""Role-based agent swarm (architect / coder / reviewer / re_analyst / general) + CLI menu.

Every action has the signature  action(text, log) -> None  so the CLI menu and the web UI share them.
"""
from __future__ import annotations

import json
import re
import shutil
import sys

import build_manager
import re_analyzer
import router
import tools
from common import (BLUEPRINT_FILE, TARGET_APK_DIR, TEMPLATE_DIR, WORKSPACE_DIR, load_env, log as _log, safe_join)

ROLE_PROMPTS = {
    "architect": (
        "You are a Senior Android Architect. Inspect the project with your tools, call ensure_android_permission "
        "for any permission the feature needs, then write a concise numbered plan: files to create or change, "
        "composables, state, and any extra Gradle dependency line. Use Kotlin + Jetpack Compose (Material 3), "
        "package 'com.local.starterapp', and only dependencies already in app/build.gradle.kts unless you list "
        "the exact new line."),
    "coder": (
        "You are an expert Kotlin and Jetpack Compose developer. First read every file you will edit with "
        "read_workspace_file. Then output code changes ONLY in this exact format (repeat per file):\n"
        "FILE: app/src/main/java/com/local/starterapp/MainActivity.kt\n"
        "<<<<<<< SEARCH\nexact existing lines to replace (leave EMPTY only when creating a new file)\n"
        "=======\nnew complete Kotlin/XML code\n>>>>>>> REPLACE\n"
        "Rules: include all imports, keep package 'com.local.starterapp', no explanations outside the blocks."),
    "reviewer": (
        "You are a meticulous Android code reviewer. Read the project with your tools and report compile errors, "
        "missing imports, manifest/permission mismatches and likely crashes as a short bullet list."),
    "re_analyst": (
        "You are an Android reverse-engineering educator. Answer ONLY from evidence you retrieve with "
        "search_code (target='decompiled') and read_decompiled_file; cite file paths. Say so if you find nothing."),
    "general": "You are a concise, helpful assistant for an on-device Android build studio.",
}

ROLE_TOOLS = {
    "architect": ["list_workspace_files", "read_workspace_file", "ensure_android_permission"],
    "coder": ["list_workspace_files", "read_workspace_file"],
    "reviewer": ["list_workspace_files", "read_workspace_file", "search_code"],
    "re_analyst": ["search_code", "read_decompiled_file"],
    "general": ["mesh_status"],
}

ALLOWED_SUFFIXES = {".kt", ".kts", ".xml", ".pro", ".properties", ".json"}
EDIT_RE = re.compile(r"FILE:[ \t]*(.+?)[ \t]*\n<{7} SEARCH\n(.*?)^={7}\n(.*?)^>{7} REPLACE",
                     re.DOTALL | re.MULTILINE)


def reset_workspace() -> None:
    shutil.rmtree(WORKSPACE_DIR, ignore_errors=True)
    shutil.copytree(TEMPLATE_DIR, WORKSPACE_DIR)


def ensure_workspace() -> None:
    if not WORKSPACE_DIR.exists():
        reset_workspace()


def run_agent(role: str, user_msg: str, log=_log, temperature: float = 0.2, max_turns: int = 6,
              system: str | None = None) -> str:
    specs = tools.openai_specs(ROLE_TOOLS.get(role, []))
    messages = [{"role": "system", "content": system or ROLE_PROMPTS[role]},
                {"role": "user", "content": user_msg}]
    for _ in range(max_turns):
        msg, node = router.chat(role, messages, specs or None, temperature, log)
        calls = msg.get("tool_calls") or []
        keep = {"role": "assistant", "content": msg.get("content") or ""}
        if calls:
            keep["tool_calls"] = calls
        messages.append(keep)
        if not calls:
            return keep["content"].strip()
        for call in calls:
            fn = call.get("function", {})
            raw = fn.get("arguments") or "{}"
            try:
                args = json.loads(raw) if isinstance(raw, str) else dict(raw)
            except (json.JSONDecodeError, TypeError):
                args = {}
            log(f"    [{role}@{node}] tool {fn.get('name')}({json.dumps(args)[:100]})")
            messages.append({"role": "tool", "tool_call_id": call.get("id", ""),
                             "content": tools.call(fn.get("name", ""), args)})
    messages.append({"role": "user", "content": "Stop calling tools. Give your final answer now."})
    msg, _ = router.chat(role, messages, None, temperature, log)
    return (msg.get("content") or "").strip()


def apply_edits(coder_output: str) -> list[str]:
    text = re.sub(r"^```[A-Za-z]*[ \t]*\n?", "", coder_output, flags=re.MULTILINE)  # drop markdown fences
    results = []
    for m in EDIT_RE.finditer(text):
        rel = m.group(1).strip().strip("`*'\" ")
        search, replace = m.group(2).removesuffix("\n"), m.group(3).removesuffix("\n")
        try:
            target = safe_join(WORKSPACE_DIR, rel)
        except ValueError:
            results.append(f"REJECTED (outside workspace): {rel}")
            continue
        if target.suffix not in ALLOWED_SUFFIXES or rel.startswith((".github", "gradle/")):
            results.append(f"REJECTED (file type not editable): {rel}")
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists() or not search.strip():
            target.write_text(replace + "\n")
            results.append(f"Created {rel}")
            continue
        content = target.read_text()
        if search in content:
            target.write_text(content.replace(search, replace, 1))
            results.append(f"Updated {rel}")
        else:
            results.append(f"FAILED exact match in {rel}")
    return results


def build_app(task: str, log=_log) -> bool:
    ensure_workspace()
    log("\n[1/3] ARCHITECT: planning...")
    plan = run_agent("architect", f"Goal:\n{task}", log, 0.1)
    log(plan)
    feedback = ""
    for attempt in range(1, 4):
        log(f"\n[2/3] CODER (attempt {attempt}/3): writing Kotlin...")
        output = run_agent("coder", f"Plan:\n{plan}\n\nGoal:\n{task}\n{feedback}", log, 0.2)
        results = apply_edits(output)
        log("Edits: " + ("; ".join(results) if results else "none parsed"))
        if not any(r.startswith(("Created", "Updated")) for r in results):
            feedback = ("\nYour last answer contained no applicable FILE/SEARCH/REPLACE blocks "
                        f"({'; '.join(results) or 'none found'}). Re-read the file and use the exact format.")
            continue
        log("\n[3/3] VERIFIER: building APK...")
        result = build_manager.build_apk(log)
        if result.ok:
            dest = build_manager.deliver_apk(result.apk)
            log(f"\nSUCCESS ({result.backend} build). APK: {dest}")
            log("Tap 'Install APK' (or open Files > Downloads) to install it.")
            return True
        if result.infra:
            log("\n[!] No build backend is available right now:\n" + result.log)
            return False
        log(f"Build failed on '{result.backend}'. Sending compiler errors back to the Coder...")
        feedback = f"\nThe build failed with this output. Read the failing files and fix every error:\n{result.log}"
    log("\n[!] Build still failing after 3 attempts. Inspect workspace/ or try a simpler prompt.")
    return False


# ----------------------------------------------------------------------------- actions
def act_analyze(text: str, log=_log) -> None:
    blueprint = re_analyzer.analyze_apk(log, text.strip())
    if blueprint:
        log("\n=== ARCHITECTURE BLUEPRINT ===\n" + blueprint)


def act_ask(text: str, log=_log) -> None:
    if not text.strip():
        log("Type a question about the decompiled APK first.")
    elif not (re_analyzer.DECOMPILED_DIR).exists():
        log("Analyze an APK first (it creates the decompiled sources).")
    else:
        log("\n" + run_agent("re_analyst", text, log, 0.1))


def act_build(text: str, log=_log) -> None:
    if not text.strip():
        log("Describe the app you want first.")
        return
    try:
        build_app(text, log)
    except router.NoEndpointError as exc:
        log(f"[!] {exc}")


def act_build_blueprint(text: str, log=_log) -> None:
    if not BLUEPRINT_FILE.exists():
        log("Analyze an APK first to create a blueprint.")
        return
    act_build("Build a clean-room Jetpack Compose app implementing this specification:\n\n"
              + BLUEPRINT_FILE.read_text(), log)


def act_review(text: str, log=_log) -> None:
    ensure_workspace()
    log("\n" + run_agent("reviewer", text or "Review the whole project for build and runtime problems.", log, 0.1))


def act_status(text: str, log=_log) -> None:
    log(router.format_status(router.status()))


def act_wake(text: str, log=_log) -> None:
    log(tools.call("wake_pc", {"node_name": text.strip()}))


def act_install(text: str, log=_log) -> None:
    log(build_manager.install_apk())


def act_publish(text: str, log=_log) -> None:
    log(tools.call("publish_workspace_to_github", {"repo_name": text.strip()}))


def act_reset(text: str, log=_log) -> None:
    reset_workspace()
    log("Workspace reset to the clean template.")


ACTIONS = {"analyze": act_analyze, "ask": act_ask, "build": act_build, "blueprint_build": act_build_blueprint,
           "review": act_review, "status": act_status, "wake": act_wake, "install": act_install,
           "publish": act_publish, "reset": act_reset}

MENU = [
    ("1", "Analyze an APK from target-apk/", "analyze", None),
    ("2", "Ask a question about the decompiled APK", "ask", "Question"),
    ("3", "Build a new Android app", "build", "Describe the app"),
    ("4", "Build an app from the last APK blueprint", "blueprint_build", None),
    ("5", "Review the current workspace code", "review", None),
    ("6", "Mesh / node status", "status", None),
    ("7", "Wake the PC (Wake-on-LAN)", "wake", None),
    ("8", "Install the last built APK", "install", None),
    ("9", "Publish workspace to GitHub", "publish", "New repo name"),
    ("10", "Reset workspace to clean template", "reset", None),
]


def main() -> None:
    load_env()
    TARGET_APK_DIR.mkdir(exist_ok=True)
    while True:
        print("\n==================================================")
        print("   S23 AI Studio  (PC mesh -> cloud -> phone)")
        print("==================================================")
        for key, label, _, _ in MENU:
            print(f"{key:>2}. {label}")
        print(" 0. Exit")
        choice = input("\nSelect: ").strip()
        if choice == "0":
            return
        entry = next((m for m in MENU if m[0] == choice), None)
        if not entry:
            continue
        _, _, action, prompt = entry
        text = input(f"{prompt}:\n> ") if prompt else ""
        try:
            ACTIONS[action](text, _log)
        except (router.NoEndpointError, RuntimeError, ValueError) as exc:
            print(f"\n[!] {exc}")
        except KeyboardInterrupt:
            print("\n(cancelled)")


if __name__ == "__main__":
    sys.exit(main())
