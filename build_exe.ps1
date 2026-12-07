# Builds dist\LarpLauncher.exe (one file, no Python needed to run it). Run in PowerShell from this folder:
#   powershell -ExecutionPolicy Bypass -File .\build_exe.ps1
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip pyinstaller
.\.venv\Scripts\pyinstaller.exe --noconfirm --onefile --windowed --name LarpLauncher `
    --add-data "larplauncher\windows;larplauncher\windows" `
    --add-data "larplauncher\assets;larplauncher\assets" --icon larplauncher\assets\icon.ico `
    --collect-submodules larplauncher `
    LarpLauncher.py
Write-Host "`nBuilt: $PSScriptRoot\dist\LarpLauncher.exe"
