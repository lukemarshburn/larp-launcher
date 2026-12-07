@echo off
rem Larp Launcher - opens the window. Needs Python 3.10+ from python.org (with "tcl/tk" ticked, the default).
cd /d "%~dp0"
where pyw >nul 2>nul && (start "" pyw -3 -m larplauncher gui & exit /b)
where pythonw >nul 2>nul && (start "" pythonw -m larplauncher gui & exit /b)
echo Python was not found. Install it from https://www.python.org/downloads/ (tick "Add python.exe to PATH"),
echo or build the .exe with build_exe.ps1.
pause
