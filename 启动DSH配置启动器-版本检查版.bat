@echo off
cd /d "%~dp0"
set "PYW=C:\Users\bi\AppData\Local\Programs\Python\Python312\pythonw.exe"
if exist "%PYW%" (
  start "" "%PYW%" "%~dp0dsh_web_launcher_versioncheck.py"
  exit /b 0
)
where pyw >nul 2>nul
if not errorlevel 1 (
  start "" pyw "%~dp0dsh_web_launcher_versioncheck.py"
  exit /b 0
)
echo Python not found. Please install Python 3 and add it to PATH.
pause
exit /b 1