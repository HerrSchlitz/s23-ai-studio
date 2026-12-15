# S23 AI Studio

Phone-controlled AI app builder + APK reverse-engineering swarm.
**Galaxy S23 Ultra (Termux)** is the control plane; your **Windows PC (RTX 3060 → 3060 + 3070 Ti)** is the heavy node, reached over **NordVPN Meshnet**.
LLM routing: `PC node → Cloud API → phone-local model`. Build routing: `PC build agent → GitHub Actions → on-device Gradle`.

## 1. Phone (Termux from F-Droid/GitHub, not Google Play)
1. Termux → App info → Battery → **Unrestricted**.
2. `git clone <your repo> && cd <repo> && chmod +x setup.sh start.sh && ./setup.sh`
   (`--no-llm` skips the phone model, `--no-sdk` skips the on-device Android SDK.)
3. Edit `mesh_config.json` (PC Meshnet hostname or its 100.x IP, PC MAC) and `.env` (keys). Neither file is ever overwritten or committed.
4. `gh auth login` once (needed for GitHub Actions builds + publishing).
5. `./start.sh web` → open the printed link. Or `./start.sh` for the terminal menu, `./start.sh status` for node health.
6. First APK install: allow **Install unknown apps** for Termux when Android asks.

## 2. Windows PC node
1. Install NordVPN, enable **Meshnet**, link the phone. Run as Administrator once so the firewall rule can be created.
2. `pc-node\pc_node_setup.bat` (run twice if it says Python was just installed). It downloads llama.cpp (CUDA 12), the Android SDK, and every model tier your VRAM allows, then prints a **build token**.
3. Put that token in the phone's `.env` as `BUILD_AGENT_TOKEN=`.
4. `pc-node\pc_node_start.bat`. GPUs are auto-detected; 12 GB → 14B, 20 GB (3060 + 3070 Ti) → 32B with a proportional `--tensor-split`. After adding the 3070 Ti just re-run setup (downloads the 32B) and start: no config edits. Edit `pc-node/models.json` to swap in other GGUFs (e.g. abliterated builds).
5. For Wake-on-LAN: enable it in BIOS + the NIC's driver settings, put the MAC in `mesh_config.json`, and put a shortcut to `pc_node_start.bat` in `shell:startup` (plus start NordVPN at login).

## 3. Cloud fallbacks
- **Cloud LLM:** set `CLOUD_API_KEY` in `.env`. Default node uses an OpenAI-compatible endpoint; change `base_url` / `model` for any provider. `re_analyst` is excluded by default so decompiled code stays on your hardware.
- **GitHub Actions builds:** create nothing by hand: set `GITHUB_BUILD_REPO=you/s23-apk-builds` in `.env`; the repo is created private on first use. The workspace is force-pushed to it (dedicated repo only!), `android-template/.github/workflows/build-apk.yml` builds with a cached Gradle, and the APK is downloaded to `/sdcard/Download/`.

## 4. Limits worth knowing
- **Wake-on-LAN** is a LAN broadcast: it works when the phone is on your home Wi-Fi, not from mobile data over Meshnet.
- Adreno OpenCL on Samsung is the least certain part; `setup.sh` and `start.sh` automatically fall back to a CPU build. The PC and cloud paths are the reliable ones.
- On-device Gradle is a last resort (slow, fragile); that's why PC/GitHub come first.
- Use the RE tooling on APKs you own, open-source apps, or lab targets.

## 5. Use as an MCP server
`python3 swarm/mcp_server.py` speaks MCP over stdio (zero dependencies) and exposes all tools in `swarm/tools.py`.
