"""APK inspection: JADX decompile, apktool decode, and an LLM-written architecture blueprint.

Intended for APKs you own, open-source APKs (e.g. from F-Droid), and security-lab practice targets.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import router
from common import (APKTOOL_DIR, BLUEPRINT_FILE, DECOMPILED_DIR, TARGET_APK_DIR, TOOLS_DIR, log as _log)

SKIP_PREFIXES = ("androidx/", "android/", "kotlin/", "kotlinx/", "com/google/", "okhttp3/", "okio/")


def find_apk(name: str = "") -> Path | None:
    TARGET_APK_DIR.mkdir(exist_ok=True)
    if name:
        candidate = (TARGET_APK_DIR / Path(name).name)
        return candidate if candidate.is_file() else None
    apks = sorted(TARGET_APK_DIR.glob("*.apk"), key=lambda p: p.stat().st_mtime, reverse=True)
    return apks[0] if apks else None


def _marker(apk: Path) -> str:
    return f"{apk.name}:{apk.stat().st_size}:{int(apk.stat().st_mtime)}"


def decompile(apk: Path, log=_log) -> Path:
    marker_file = DECOMPILED_DIR / ".source"
    if marker_file.exists() and marker_file.read_text() == _marker(apk):
        log(f"[+] Reusing existing decompile of {apk.name}")
        return DECOMPILED_DIR
    jadx = TOOLS_DIR / "jadx" / "bin" / ("jadx.bat" if os.name == "nt" else "jadx")
    if not jadx.exists():
        raise RuntimeError("JADX is not installed. Run ./setup.sh first.")
    shutil.rmtree(DECOMPILED_DIR, ignore_errors=True)
    log(f"[+] Decompiling {apk.name} with JADX (heap capped at 1.5 GB)...")
    env = {**os.environ, "JAVA_OPTS": "-Xmx1536m"}
    subprocess.run([str(jadx), "--deobf", "-d", str(DECOMPILED_DIR), str(apk)],
                   env=env, capture_output=True, text=True, timeout=3600)  # JADX exits non-zero on partial errors
    if not DECOMPILED_DIR.exists():
        raise RuntimeError("JADX produced no output (the APK may be corrupt or too large for the heap cap).")
    marker_file.write_text(_marker(apk))
    return DECOMPILED_DIR


def apktool_decode(apk: Path, log=_log) -> Path:
    jar = TOOLS_DIR / "apktool.jar"
    if not jar.exists():
        raise RuntimeError("apktool.jar is missing. Run ./setup.sh first.")
    shutil.rmtree(APKTOOL_DIR, ignore_errors=True)
    log(f"[+] Decoding resources and smali of {apk.name} with apktool...")
    res = subprocess.run(["java", "-Xmx1024m", "-jar", str(jar), "d", "-f", "-o", str(APKTOOL_DIR), str(apk)],
                         capture_output=True, text=True, timeout=1800)
    if not APKTOOL_DIR.exists():
        raise RuntimeError(f"apktool failed: {(res.stdout + res.stderr)[-400:]}")
    return APKTOOL_DIR


def _summarize(out_dir: Path) -> tuple[str, str, str]:
    manifest = out_dir / "resources" / "AndroidManifest.xml"
    manifest_text = manifest.read_text(errors="ignore")[:6000] if manifest.exists() else "Manifest not found."
    sources = out_dir / "sources"
    app_files: list[Path] = []
    if sources.exists():
        for p in sources.rglob("*.java"):
            rel = p.relative_to(sources).as_posix()
            if not rel.startswith(SKIP_PREFIXES):
                app_files.append(p)
    file_list = "\n".join(p.relative_to(sources).as_posix() for p in app_files[:80]) or "(none found)"
    ranked = sorted(app_files, key=lambda p: ("MainActivity" not in p.name, p.stat().st_size))
    samples = [f"--- {p.relative_to(sources).as_posix()} ---\n{p.read_text(errors='ignore')[:3000]}"
               for p in ranked[:3]]
    return manifest_text, file_list, "\n\n".join(samples)


def analyze_apk(log=_log, apk_name: str = "") -> str | None:
    apk = find_apk(apk_name)
    if not apk:
        log(f"[!] No .apk found in {TARGET_APK_DIR}. Upload one in the web UI or copy it there first.")
        return None
    out_dir = decompile(apk, log)
    manifest_text, file_list, samples = _summarize(out_dir)
    log("[+] Writing the architecture blueprint with the local/mesh AI...")
    system = ("You are an Android reverse-engineering educator. From a decompiled AndroidManifest.xml, a class "
              "tree and key source samples, write a clear architectural specification (screens/UI, permissions, "
              "core features, data and network patterns) that a developer could use to build a clean-room "
              "Jetpack Compose equivalent for learning purposes.")
    user = (f"APK: {apk.name}\n\n=== AndroidManifest.xml ===\n{manifest_text}\n\n"
            f"=== App classes ===\n{file_list}\n\n=== Key class samples ===\n{samples}")
    msg, node = router.chat("re_analyst", [{"role": "system", "content": system},
                                           {"role": "user", "content": user}], None, 0.1, log)
    blueprint = (msg.get("content") or "").strip()
    BLUEPRINT_FILE.write_text(blueprint)
    log(f"[+] Blueprint written by {node} -> {BLUEPRINT_FILE.name}")
    return blueprint
