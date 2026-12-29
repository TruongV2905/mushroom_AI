@echo off
cd /d "%~dp0"
where pio >nul 2>&1
if errorlevel 1 (
    echo PlatformIO CLI not found. Open this folder in VS Code PlatformIO, or install it with: py -m pip install platformio
    echo Then run: py -m platformio run
    exit /b 1
)
pio run
if errorlevel 1 exit /b 1
echo New binary: .pio\build\esp32cam\firmware.bin
