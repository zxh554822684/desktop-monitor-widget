@echo off
setlocal
cd /d "%~dp0"

set "ELECTRON_EXE=node_modules\electron\dist\electron.exe"

if not exist "%ELECTRON_EXE%" (
  echo [Desktop Monitor Widget] Installing dependencies, please wait...
  call npm install
)

if not exist "%ELECTRON_EXE%" (
  echo [Desktop Monitor Widget] Downloading Electron runtime from mirror...
  set "ELECTRON_MIRROR=https://npmmirror.com/mirrors/electron/"
  call node node_modules\electron\install.js
)

if not exist "%ELECTRON_EXE%" (
  echo.
  echo [Desktop Monitor Widget] Failed to install Electron runtime.
  echo Please run "npm install" in this folder manually, then run this script again.
  pause
  exit /b 1
)

start "" "%ELECTRON_EXE%" "%~dp0"
exit /b 0
