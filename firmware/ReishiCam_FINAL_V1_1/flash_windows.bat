@echo off
cd /d "%~dp0"
where pio >nul 2>&1
if errorlevel 1 (
    echo PlatformIO CLI not found. Open the PlatformIO terminal in VS Code.
    exit /b 1
)
echo This builds and uploads the FINAL source to the connected ESP32.
echo Confirm the correct S014-TF board and close Serial Monitor first.
if "%~1"=="" (
    pio run -t upload
) else (
    pio run -t upload --upload-port "%~1"
)
if errorlevel 1 exit /b 1
echo Upload succeeded. Open serial monitor at 115200 baud.
