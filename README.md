# 🧠 S23 AI Studio 🧠

A phone-controlled **5-agent AI Android app builder & clean-room APK reverse-engineering swarm** built straight from my Galaxy S23 Ultra. Basically, my phone (running Termux) acts as the remote control, while my Windows PC (RTX 3060 ➔ 3060 + 3070 Ti) does all the heavy lifting over an encrypted NordVPN Meshnet tunnel.

note: when i was getting Google ai to help with a read.me (self taught so dont know the proper lingo) apparently there are a few cool features which I've been taking for granted 😅 hope you enjoy it and share the love around ❤️ always happy for input and assistance 😊 

* **Smart LLM Routing:** `PC Heavy Node` ➔ `Cloud API Fallback` ➔ `Phone-Local Model`
* **Smart Build Routing:** `PC Build Agent` ➔ `GitHub Actions CI` ➔ `On-Device Gradle`

> **Builder's Note:** Ja, das is correct—another slapped-together, *"mum's proud of me"* repo from **HerrSchlitz** :)  
> Full transparency: I'm still actively working on this one, and due to sheer laziness this exact run hasn't been field-tested yet. *(Feel free to reach out if you'd like to help condense my 2 PCs into one "boyfriend-sized" rig—not gonna lie to you all, the hardware I have is still far from a weapon, as much as I wish it was... I just haven't found the time to strip down the current rig and put its guts into the "new to me" build.)*  
>  
> The upcoming updates I haven't pushed yet are specifically so the **RTX 3060 rig** can buddy up with my **CPU-graphics-only bedroom mini-PC**. I encourage any and all to share their insights, tips, and improvements! 😉

---

## 🌟 Project Background & How It Works 🌟

Let's be real: I don't know all the fancy textbook jargon—I just know how to wire things together until they work. After getting sick of slow on-device Gradle builds cooking my phone and bloated cloud subscriptions, I wanted a setup where I could pull apart APKs, generate architecture blueprints, and build/compile brand-new Jetpack Compose apps straight from my S23 Ultra whether I'm lying in bed or miles away from home.

* **5-Agent Swarm (`swarm/orchestrator.py`):**
  1. **`architect`** — Inspects your project, auto-injects needed permissions into `AndroidManifest.xml`, and maps out a Jetpack Compose (Material 3) plan.
  2. **`coder`** — Writes surgical `SEARCH/REPLACE` Kotlin & XML edits (sandboxed so it can't mess with `.github/` or `gradle/`).
  3. **`reviewer`** — Audits the workspace for missing imports, permission mismatches, and likely crashes.
  4. **`re_analyst`** — Decompiles APKs locally via JADX + Apktool and generates clean-room architecture blueprints. **Locked off cloud routing by default** so decompiled source never leaves your hardware.
  5. **`general`** — Handles quick mesh checks and studio Q&A.
* **Self-Healing 3-Attempt Compiler Loop:** When building an app, if Gradle throws compiler errors, the swarm automatically feeds the error log back to the `coder` agent (up to 3 attempts) to fix its own bugs before dropping the finished `.apk` into `/sdcard/Download/`.
* **Role-Aware Failover Router (`swarm/router.py`):** Pings nodes in parallel, supports reasoning models (`reasoning_content`), and automatically fails over mid-request if your PC goes to sleep.
* **Auto-Wake & Smart Build Failover (`swarm/build_manager.py`):** Automatically sends a Wake-on-LAN packet if your PC is asleep when you hit Build, separates infrastructure outages from real compile errors, and overrides Termux's ARM64 `aapt2` binary so on-device Gradle builds don't choke.
* **Clean-Room Blueprint-to-App Pipeline:** Upload or drop an APK into `target-apk/`, extract an architecture blueprint locally, and generate a brand-new Jetpack Compose app implementing that spec.
* **Self-Taught Hobby Build:** Put together on an S23 Ultra in Termux (with AI helping translate my ideas into actual syntax and debugging the messy bits). Like my other repos, I'm still learning as I go—so please be kind if you spot something clunky, and feel free to fork or open a PR! 😇

---

## 📱 1. Phone Control Plane (Termux)

> **Important:** Grab Termux from **F-Droid** or **GitHub Releases**, *not* the Google Play Store (the Play Store build is ancient and breaks stuff).

1. **Stop Android from killing Termux in the background:**
   * Go to `Termux` ➔ `App info` ➔ `Battery` ➔ set to **Unrestricted**.
2. **Clone and run setup (idempotent—safe to re-run anytime):**
   ```bash
   git clone https://github.com/HerrSchlitz/s23-ai-studio.git && cd s23-ai-studio
   chmod +x setup.sh start.sh
   ./setup.sh
   ```
   * **What `setup.sh` installs:** Termux build tools (`clang`, `cmake`, `ninja`, `openjdk-17`, `gradle`, `aapt2`, `ripgrep`), **JADX 1.5.1** + **Apktool 2.10.0**, **Android SDK 35** + a **Gradle 8.9** wrapper (compatible with AGP 8.7), `llama.cpp` (Adreno OpenCL first, automatic CPU fallback), and **Qwen2.5-Coder-7B-Instruct (`Q4_0`) + 0.5B draft model** (~4.8 GB) for speculative decoding on your phone.
   * **Optional flags:** `--no-llm` skips `llama.cpp` and phone models; `--no-sdk` skips the on-device Android SDK and Gradle wrapper.
3. **Add your local details:**
   * Edit `mesh_config.json` with your PC's Meshnet hostname (or `100.x.x.x` IP) and your PC's MAC address (if using Wake-on-LAN).
   * Edit `.env` with your keys. *(Neither file is ever overwritten or committed to Git.)*
4. **One-time GitHub CLI login (for cloud APK builds & one-click repo publishing):**
   ```bash
   gh auth login
   ```
5. **Fire it up:**
   * `./start.sh web` — Launches the dark/light-mode mobile web UI (`http://127.0.0.1:7860`, secured against DNS-rebinding and CSRF with a per-launch token; supports `.apk` uploads up to 500 MB and `--lan` to bind `0.0.0.0`).
   * `./start.sh` — Opens the 10-option interactive terminal menu (Analyze APK, Ask RE question, Build new app, Build from blueprint, Review code, Mesh status, Wake PC, Install APK, Publish to GitHub, Reset workspace).
   * `./start.sh status` — Checks reachability across all LLM nodes (`swarm/router.py`).
   * **Optional flags:** By default, `start.sh` only boots the phone's local LLM on port `8080` if your PC/cloud nodes aren't reachable. Pass `--local-llm` to force the phone model on, or `--no-local-llm` to never start it.
6. **First APK install:** Tap allow on **Install unknown apps** for Termux when Android asks.

---

## 🖥️ 2. Windows PC Heavy Node

1. Install **NordVPN**, turn on **Meshnet**, and link your phone under the same account. *(Run NordVPN/terminal as Administrator once so `pc_node.py` can add the `S23-AI-Studio-Meshnet` Windows Firewall rule locking ports **`8080`** & **`8090`** strictly to Meshnet's `100.64.0.0/10` range.)*
2. Run the setup script (installs Python 3.12, OpenJDK 17, Git, and GitHub CLI via `winget`, then sets up `C:\ai-node`):
   ```bat
   pc-node\pc_node_setup.bat
   ```
   *(If it says Python was just installed, close the window, open a new one, and run it a second time.)*
   * Downloads `llama.cpp` (CUDA 12), Android SDK 35 + build-tools 34, and every model tier your VRAM allows (or pass `--all-tiers` to `pc_node.py setup`), then prints your `agent_token.txt` **build token**.
3. Paste that token into your phone's `.env` file as `BUILD_AGENT_TOKEN=<your_token>`.
4. Start the PC node (runs the APK build agent on port `8090` + `llama-server` on port `8080` with `--flash-attn on`, `--cont-batching`, `--cache-reuse 256`, and speculative draft decoding):
   ```bat
   pc-node\pc_node_start.bat
   ```
   * **Auto GPU Detection (`nvidia-smi`):** 7B / 14B (12 GB VRAM) / 32B (20 GB across `3060 + 3070 Ti` with automatic layer `--tensor-split`). Upgraded your GPU? Just re-run setup and start—zero manual config edits needed. *(Or run `python pc_node.py status` to check detected GPUs and active tier.)*
   * **Custom / Abliterated Models:** Edit `pc-node/models.json` to swap in custom or uncensored GGUFs.
5. **Optional Wake-on-LAN (turn your PC on from your phone):**
   * Enable WoL in your BIOS + Windows network adapter settings.
   * Drop your PC's MAC address into `mesh_config.json`.
   * Put a shortcut to `pc_node_start.bat` inside `shell:startup` and set NordVPN to start at login.

---

## ☁️ 3. Cloud & GitHub Actions Fallbacks

* **Cloud LLM:** Set `CLOUD_API_KEY` in `.env` (uses an OpenAI-compatible endpoint by default; tweak `base_url` / `model` for any provider). `re_analyst` stays blocked from cloud routing by default so reverse-engineered code never leaves your machines.
* **GitHub Actions APK Builds:** Set `GITHUB_BUILD_REPO=you/s23-apk-builds` in `.env`—don't create it manually, it gets created as a **private** repo on first run.
  * ⚠️ **Heads up:** The workspace gets **force-pushed** to `GITHUB_BUILD_REPO`—use a dedicated build repo only!
  * `android-template/.github/workflows/build-apk.yml` compiles your APK using cached Gradle and drops the finished `.apk` straight into `/sdcard/Download/`.

---

## 🔌 4. Use as an MCP Server

Expose all 12 swarm tools (`swarm/tools.py`) to any MCP-compatible client over `stdio` with zero external dependencies:

```bash
python3 swarm/mcp_server.py
```

---

## ⚠️ Limits & Don't-Do-Dumb-Stuff Note

* **Wake-on-LAN is LAN-only:** WoL sends a local broadcast packet—it works when your phone is on your home Wi-Fi, not over mobile data through Meshnet.
* **Samsung Adreno OpenCL:** Mobile GPU acceleration in Termux (`LD_LIBRARY_PATH=/vendor/lib64`) can be flaky; `setup.sh` and `start.sh` automatically fall back to a CPU build if OpenCL plays up.
* **On-Device Gradle is a last resort:** Compiling full APKs on a phone is slow and fragile, which is why the PC node and GitHub Actions go first.
* **Keep it clean:** Only run the APK reverse-engineering tools on apps you own, open-source projects, or proper lab targets.

---

## 📜 License (Free & Open-Source Forever)

Released under the **GNU Affero General Public License v3.0 (AGPL-3.0)** — Copyright © 2026 **HerrSchlitz**.  
