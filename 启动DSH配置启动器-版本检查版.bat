@echo off
cd /d "%~dp0"
set "PYTHONHOME=%~dp0python"
set "PYTHONNOUSERSITE=1"
set "PYW=%~dp0python\pythonw.exe"
if exist "%PYW%" (
  start "" "%PYW%" "%~dp0dsh_web_launcher_versioncheck.py"
  exit /b 0
)
where pyw >nul 2>nul
if not errorlevel 1 (
  start "" pyw "%~dp0dsh_web_launcher_versioncheck.py"
  exit /b 0
)
echo Python not found. Please keep the "python" folder next to this launcher.
pause
exit /b 1
