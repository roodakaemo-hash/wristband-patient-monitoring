@echo off
rem Starts the backend and the gateway, then opens the dashboard.
rem Usage: start.bat          (wristband on USB cable)
rem        start.bat ble      (wristband over Bluetooth; or double-click start_ble.bat)
cd /d "%~dp0"

echo Closing any old wristband backend / gateway that is still running...
rem Old copies keep port 8000 (so the old dashboard stays) or hold the Bluetooth link / COM port.
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'python.exe' -and $_.CommandLine -match 'backend.app\.py|gateway.gateway\.py|read_serial\.py' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"
timeout /t 2 /nobreak >nul

echo Starting the backend...
start "Wristband backend" cmd /k python -u backend\app.py

echo Waiting for the backend to be ready...
powershell -NoProfile -Command "$ok=$false; for ($i=0; $i -lt 40 -and -not $ok; $i++) { try { Invoke-WebRequest -UseBasicParsing http://127.0.0.1:8000/api/state -TimeoutSec 1 | Out-Null; $ok=$true } catch { Start-Sleep -Milliseconds 500 } }; if (-not $ok) { Write-Host 'Backend did not start. Check the backend window for an error.' }"

if /i "%1"=="ble" (
  start "Wristband gateway (BLE)" cmd /k python -u gateway\gateway.py
) else (
  start "Wristband gateway (USB)" cmd /k python -u gateway\gateway.py --serial
)

rem The random number makes the browser load the newest dashboard instead of an old cached copy.
start "" "http://127.0.0.1:8000/?v=%RANDOM%%RANDOM%"
