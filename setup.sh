#!/usr/bin/env bash
# S23 AI Studio - Termux setup. Idempotent: safe to re-run, never overwrites mesh_config.json or .env.
#   ./setup.sh            full install
#   ./setup.sh --no-llm   skip llama.cpp + phone models (use PC/cloud only)
#   ./setup.sh --no-sdk   skip the Android SDK (use PC/GitHub builds only)
set -euo pipefail
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$REPO_DIR"

DO_LLM=1; DO_SDK=1
for a in "$@"; do
  case "$a" in --no-llm) DO_LLM=0 ;; --no-sdk) DO_SDK=0 ;; *) echo "Unknown option: $a"; exit 1 ;; esac
done

JADX_VERSION="${JADX_VERSION:-1.5.1}"
APKTOOL_VERSION="${APKTOOL_VERSION:-2.10.0}"
CMDLINE_TOOLS_URL="${CMDLINE_TOOLS_URL:-https://dl.google.com/android/repository/commandlinetools-linux-11076708_latest.zip}"
MODEL_7B_NAME="qwen2.5-coder-7b-instruct-q4_0.gguf"
MODEL_7B_URL="${MODEL_7B_URL:-https://huggingface.co/Qwen/Qwen2.5-Coder-7B-Instruct-GGUF/resolve/main/$MODEL_7B_NAME}"
MODEL_DRAFT_NAME="qwen2.5-coder-0.5b-instruct-q4_0.gguf"
MODEL_DRAFT_URL="${MODEL_DRAFT_URL:-https://huggingface.co/Qwen/Qwen2.5-Coder-0.5B-Instruct-GGUF/resolve/main/$MODEL_DRAFT_NAME}"
ANDROID_HOME="${ANDROID_HOME:-$HOME/android-sdk}"

step() { echo; echo "=== $* ==="; }
fetch() { # fetch URL DEST  (resumable)
  curl -fL --retry 3 -C - -o "$2" "$1" || { echo "Download failed: $1"; return 1; }
}

if [ -z "${PREFIX:-}" ] || [ ! -d "${PREFIX}/bin" ]; then
  echo "This script is for Termux on Android (F-Droid / GitHub build). \$PREFIX not found."; exit 1
fi

step "[1/7] Termux packages"
pkg update -y && pkg upgrade -y
pkg install -y git gh cmake ninja clang python openjdk-17 gradle aapt2 android-tools \
  wget unzip curl ripgrep opencl-headers ocl-icd
termux-setup-storage || true

step "[2/7] Config files (never overwritten)"
[ -f mesh_config.json ] || { cp mesh_config.example.json mesh_config.json; echo "created mesh_config.json - edit host / mac"; }
[ -f .env ] || { cp .env.example .env; chmod 600 .env; echo "created .env - add CLOUD_API_KEY / BUILD_AGENT_TOKEN"; }
mkdir -p tools target-apk models outputs

step "[3/7] JADX $JADX_VERSION + apktool $APKTOOL_VERSION"
if [ ! -x tools/jadx/bin/jadx ]; then
  fetch "https://github.com/skylot/jadx/releases/download/v${JADX_VERSION}/jadx-${JADX_VERSION}.zip" tools/jadx.zip
  rm -rf tools/jadx && unzip -q tools/jadx.zip -d tools/jadx && chmod +x tools/jadx/bin/jadx && rm tools/jadx.zip
fi
if [ ! -f tools/apktool.jar ]; then
  fetch "https://github.com/iBotPeaches/Apktool/releases/download/v${APKTOOL_VERSION}/apktool_${APKTOOL_VERSION}.jar" tools/apktool.jar
fi

if [ "$DO_SDK" = 1 ]; then
  step "[4/7] Android SDK 35 (Java tools; aapt2 comes from the Termux package)"
  mkdir -p "$ANDROID_HOME/cmdline-tools"
  if [ ! -x "$ANDROID_HOME/cmdline-tools/latest/bin/sdkmanager" ]; then
    fetch "$CMDLINE_TOOLS_URL" "$ANDROID_HOME/cmdline-tools.zip"
    (cd "$ANDROID_HOME/cmdline-tools" && rm -rf latest cmdline-tools && unzip -q ../cmdline-tools.zip \
      && mv cmdline-tools latest) && rm "$ANDROID_HOME/cmdline-tools.zip"
  fi
  SDKM="$ANDROID_HOME/cmdline-tools/latest/bin/sdkmanager"
  yes | "$SDKM" --sdk_root="$ANDROID_HOME" --licenses >/dev/null 2>&1 || true
  "$SDKM" --sdk_root="$ANDROID_HOME" "platforms;android-35" "build-tools;34.0.0"
  grep -q "ANDROID_HOME" ~/.bashrc 2>/dev/null || echo "export ANDROID_HOME=\"$ANDROID_HOME\"" >> ~/.bashrc

  step "[5/7] Gradle 8.9 wrapper (generated in an empty dir: Termux's newest Gradle is too new for AGP 8.7)"
  if [ ! -f android-template/gradlew ]; then
    TMPW="$(mktemp -d)"
    (cd "$TMPW" && gradle wrapper --gradle-version 8.9 --no-daemon)
    cp "$TMPW/gradlew" "$TMPW/gradlew.bat" android-template/
    mkdir -p android-template/gradle && cp -r "$TMPW/gradle/wrapper" android-template/gradle/
    chmod +x android-template/gradlew; rm -rf "$TMPW"
  else echo "wrapper already present"; fi
else
  echo "(skipping Android SDK + wrapper: --no-sdk)"
fi

if [ "$DO_LLM" = 1 ]; then
  step "[6/7] llama.cpp (tries Adreno OpenCL first, then plain CPU)"
  [ -d llama.cpp ] || git clone --depth 1 https://github.com/ggml-org/llama.cpp.git
  COMMON=(-G Ninja -DCMAKE_BUILD_TYPE=Release -DLLAMA_CURL=OFF -DLLAMA_BUILD_TESTS=OFF)
  if [ ! -x llama.cpp/build-opencl/bin/llama-server ]; then
    if cmake -S llama.cpp -B llama.cpp/build-opencl "${COMMON[@]}" -DGGML_OPENCL=ON \
         -DGGML_OPENCL_EMBED_KERNELS=ON -DGGML_OPENCL_USE_ADRENO_KERNELS=ON \
       && cmake --build llama.cpp/build-opencl --target llama-server -j 4; then
      echo "OpenCL build OK"
    else
      echo "OpenCL build failed - continuing with CPU only"; rm -rf llama.cpp/build-opencl
    fi
  fi
  if [ ! -x llama.cpp/build-cpu/bin/llama-server ]; then
    cmake -S llama.cpp -B llama.cpp/build-cpu "${COMMON[@]}" && cmake --build llama.cpp/build-cpu --target llama-server -j 4
  fi

  step "[7/7] Phone models (7B Q4_0 + 0.5B draft, ~4.8 GB)"
  [ -f "models/$MODEL_7B_NAME" ] || fetch "$MODEL_7B_URL" "models/$MODEL_7B_NAME"
  [ -f "models/$MODEL_DRAFT_NAME" ] || fetch "$MODEL_DRAFT_URL" "models/$MODEL_DRAFT_NAME"
else
  echo "(skipping llama.cpp + models: --no-llm)"
fi

echo
echo "=========================================================="
echo " Setup complete."
echo "  1. Edit mesh_config.json  (PC Meshnet host, MAC for Wake-on-LAN)"
echo "  2. Edit .env              (CLOUD_API_KEY, BUILD_AGENT_TOKEN, GITHUB_BUILD_REPO)"
echo "  3. gh auth login          (once, for GitHub Actions builds)"
echo "  4. ./start.sh web         (mobile web UI)   or   ./start.sh   (menu)"
echo "=========================================================="
