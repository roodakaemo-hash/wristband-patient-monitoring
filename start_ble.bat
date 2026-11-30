@echo off
rem Double-click to run the wristband over Bluetooth (battery, no USB cable).
rem Starts the backend and the BLE gateway, then opens the dashboard.
cd /d "%~dp0"
call start.bat ble
