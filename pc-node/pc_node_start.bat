@echo off
REM Starts the llama-server (auto-picks the biggest model your VRAM allows) + the APK build agent.
REM Tip: Win+R, type shell:startup, put a shortcut to this file there so Wake-on-LAN brings the node fully up.
cd /d "%~dp0"
py -3 "%~dp0pc_node.py" start %*
pause
