@echo off
rem One-time setup on a new Windows PC. Double-click it, or run it from this folder.
rem   setup_laptop.bat            Python packages + firmware tools (arduino-cli, core, libraries)
rem   setup_laptop.bat noarduino  Python packages only (enough for the gateway and dashboard)
cd /d "%~dp0"

echo === 1. Python
where python >nul 2>nul
if errorlevel 1 (
  echo Python not found. Installing Python 3.12 with winget...
  winget install -e --id Python.Python.3.12 --accept-source-agreements --accept-package-agreements
  echo.
  echo Python installed. Close this window and run setup_laptop.bat again.
  pause
  exit /b 1
)
python --version

echo.
echo === 2. Python packages
python -m pip install -r requirements.txt
if errorlevel 1 ( echo pip install failed. & pause & exit /b 1 )

echo.
echo === 3. Check the alert logic
python -m pytest backend -q

if /i "%1"=="noarduino" goto done

echo.
echo === 4. arduino-cli (to flash the firmware from this PC)
set "CLI=C:\Program Files\Arduino CLI\arduino-cli.exe"
if not exist "%CLI%" winget install -e --id ArduinoSA.CLI --accept-source-agreements --accept-package-agreements
if not exist "%CLI%" ( echo arduino-cli install failed. & pause & exit /b 1 )
"%CLI%" config init >nul 2>nul
"%CLI%" config add board_manager.additional_urls https://files.seeedstudio.com/arduino/package_seeeduino_boards_index.json
"%CLI%" core update-index
"%CLI%" core install Seeeduino:nrf52@1.1.13
"%CLI%" lib install "SparkFun MAX3010x Pulse and Proximity Sensor Library@1.1.2" "SparkFun BMI270 Arduino Library@1.0.3" "Adafruit TMP117@1.0.5"
echo.
echo Test compile of the main firmware:
"%CLI%" compile --fqbn Seeeduino:nrf52:xiaonRF52840 firmware\wristband

:done
echo.
echo === Setup finished. Next: see HANDOFF.md
pause
