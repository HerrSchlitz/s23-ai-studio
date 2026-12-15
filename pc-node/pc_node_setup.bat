@echo off
REM One-time setup for the Windows PC node. Safe to re-run (skips what is already installed).
cd /d "%~dp0"
echo === Installing prerequisites with winget (Python, JDK 17, Git, GitHub CLI) ===
winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
winget install -e --id Microsoft.OpenJDK.17 --accept-package-agreements --accept-source-agreements
winget install -e --id Git.Git --accept-package-agreements --accept-source-agreements
winget install -e --id GitHub.cli --accept-package-agreements --accept-source-agreements
where py >nul 2>&1
if errorlevel 1 (
  echo.
  echo Python was just installed. Close this window, open a NEW one and run pc_node_setup.bat again.
  pause
  exit /b 1
)
py -3 "%~dp0pc_node.py" setup
pause
