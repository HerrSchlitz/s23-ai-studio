# 🧠 S23 AI Studio 🧠

A phone-controlled AI app builder and APK reverse-engineering swarm built straight from my Galaxy S23 Ultra. Basically, my phone (running Termux) acts as the remote control, while my Windows PC (RTX 3060 ➔ 3060 + 3070 Ti) does all the heavy lifting over an encrypted NordVPN Meshnet tunnel.

* **LLM Routing:** `PC Heavy Node` ➔ `Cloud API Fallback` ➔ `Phone-Local Model`
* **Build Routing:** `PC Build Agent` ➔ `GitHub Actions CI` ➔ `On-Device Gradle`

![S23 AI Studio Screenshot](link-to-screenshot.png)

## 🌟 Project Background 🌟

Let's be real: I don't know all the fancy textbook jargon—I just know how to wire things together until they work. After getting sick of slow on-device Gradle builds cooking my phone and bloated cloud subscriptions, I wanted a setup where I could build, compile, and pull apart APKs straight from my S23 Ultra whether I'm lying in bed or miles away from home.

* **Self-Taught Hobby Build:** Put together on an S23 Ultra in Termux (with AI helping translate my ideas into actual syntax and debugging the messy bits). Like my other repos, I'm still learning as I go—so please be kind if you spot something clunky, and feel free to fork or open a PR! 😇
* **Scales With Your Rig:** Automatically detects single or multi-GPU VRAM (scaling from a 12 GB RTX 3060 running 14B models up to a 20 GB RTX 3060 + 3070 Ti setup running 32B models with proportional `--tensor-split`) without having to manually rewrite config files.
* **Keeps Private Stuff Local:** The `re_analyst` reverse-engineering agent is blocked from cloud fallbacks by default so decompiled APK code never leaves your own hardware.

---

## 📱 1. Phone Control Plane (Termux)

> **Important:** Grab Termux from **F-Droid** or **GitHub Releases**, *not* the Google Play Store (the Play Store version is ancient and will break stuff).

1. **Stop Android from killing Termux in the background:**
   * Go to `Termux` ➔ `App info` ➔ `Battery` ➔ set to **Unrestricted**.
2. **Clone and run setup:**
   ```bash
   git clone https://github.com && cd s23-ai-studio
   chmod +x setup.sh start.sh
   ./setup.sh
   ```
   *(Optional: `--no-llm` skips downloading the phone-local model; `--no-sdk` skips the on-device Android SDK.)*
3. **Add your local details:**
   * Edit `mesh_config.json` with your PC's Meshnet hostname (or `100.x.x.x` IP) and your PC's MAC address (if you want Wake-on-LAN).
   * Edit `.env` with your keys. *(Neither file ever gets overwritten or pushed to Git.)*
4. **One-time GitHub CLI login (for cloud APK builds & publishing):**
   ```bash
   gh auth login
   ```
5. **Fire it up:**
   * `./start.sh web` — Starts the web UI and spits out the local link.
   * `./start.sh` — Opens the terminal menu.
   * `./start.sh status` — Checks if all your nodes are alive.
6. **First APK install:** Tap allow on **Install unknown apps** for Termux when Android asks.

---

## 🖥️ 2. Windows PC Heavy Node

1. Install **NordVPN**, turn on **Meshnet**, and link your phone under the same account. *(Run NordVPN as Administrator once so Windows creates the firewall rule properly.)*
2. Run the setup script:
   ```bat
   pc-node\pc_node_setup.bat
   ```
   *(If it tells you Python was just installed, run it a second time.)*
   * This downloads `llama.cpp` (CUDA 12), the Android SDK, and whatever model tiers fit your VRAM, then prints out a **build token**.
3. Paste that token into your phone's `.env` file as `BUILD_AGENT_TOKEN=<your_token>`.
4. Start the PC node:
   ```bat
   pc-node\pc_node_start.bat
   ```
   * **Auto GPU Detection:** 12 GB VRAM ➔ 14B models; 20 GB (`3060 + 3070 Ti`) ➔ 32B models with proportional `--tensor-split`. Upgraded your GPU? Just re-run setup and start—no manual config edits needed.
   * **Custom / Abliterated Models:** Edit `pc-node/models.json` if you want to swap in custom or uncensored GGUFs.
5. **Optional Wake-on-LAN (turn your PC on from your phone):**
   * Enable WoL in your BIOS + Windows network adapter settings.
   * Drop your PC's MAC address into `mesh_config.json`.
   * Put a shortcut to `pc_node_start.bat` inside `shell:startup` and set NordVPN to start on login.

---

## ☁️ 3. Cloud & GitHub Actions Fallbacks

* **Cloud LLM:** Set `CLOUD_API_KEY` in `.env` (uses an OpenAI-compatible endpoint by default; tweak `base_url` / `model` for whatever provider you want). `re_analyst` stays locked off cloud routing by default so your reverse-engineered code stays strictly on your own machines.
* **GitHub Actions APK Builds:** Set `GITHUB_BUILD_REPO=you/s23-apk-builds` in `.env`—don't create it manually, it gets created as a **private** repo on first run.
  * ⚠️ **Heads up:** The workspace gets **force-pushed** to `GITHUB_BUILD_REPO`—use a dedicated build repo only!
  * `android-template/.github/workflows/build-apk.yml` compiles your APK using cached Gradle and drops the finished `.apk` straight into `/sdcard/Download/`.

---

## 🔌 4. Use as an MCP Server

If you want to hook the swarm's tools (`swarm/tools.py`) into another MCP-compatible client over `stdio` with zero extra dependencies:

```bash
python3 swarm/mcp_server.py
```

---

## ⚠️ Limits & Don't-Do-Dumb-Stuff Note

* **Wake-on-LAN is LAN-only:** WoL sends a local broadcast packet—it works when your phone is on your home Wi-Fi, not over mobile data through Meshnet.
* **Samsung Adreno OpenCL:** Mobile GPU acceleration in Termux can be flaky; `setup.sh` and `start.sh` automatically fall back to a CPU build if OpenCL plays up.
* **On-Device Gradle is a last resort:** Compiling full APKs on a phone is slow and fragile, which is why the PC node and GitHub Actions go first.
* **Keep it clean:** Only run the APK reverse-engineering tools on apps you own, open-source projects, or proper lab targets.

*Built on a Galaxy S23 Ultra in Termux. Maintained by HerrSchlitz.*
