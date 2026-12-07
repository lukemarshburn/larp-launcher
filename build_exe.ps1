# Builds dist\LarpXboxSync.exe (one file, no Python needed to run it). Run in PowerShell from this folder:
#   powershell -ExecutionPolicy Bypass -File .\build_exe.ps1
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip pyinstaller
.\.venv\Scripts\pyinstaller.exe --noconfirm --onefile --windowed --name LarpXboxSync `
    --add-data "larpsync\windows;larpsync\windows" `
    --collect-submodules larpsync `
    LarpXboxSync.py
Write-Host "`nBuilt: $PSScriptRoot\dist\LarpXboxSync.exe"
