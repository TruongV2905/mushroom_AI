#pragma once
// S014-TF REV 1.2.1, OV5640, ESP32-D0WDQ6, CH340X, 8 MB PSRAM.
// Not the AI-Thinker or WROVER camera pinout.
constexpr int PIN_PWDN=-1, PIN_RESET=5, PIN_XCLK=15, PIN_SDA=22, PIN_SCL=23;
constexpr int PIN_D0=2, PIN_D1=14, PIN_D2=35, PIN_D3=12, PIN_D4=27, PIN_D5=33, PIN_D6=34, PIN_D7=39;
constexpr int PIN_VSYNC=18, PIN_HREF=36, PIN_PCLK=26;
constexpr int PIN_WIFI_RESET_BTN=0; // Hold GIO0 button >= 5s at runtime to reset saved Wi-Fi (Tapo-style).
// Optional compile-time fallback; normally empty so onboarding uses Setup AP + NVS Preferences.
constexpr char WIFI_SSID[] = "";
constexpr char WIFI_PASS[] = "";
constexpr char AP_SSID[] = "ReishiCam-FINAL";
constexpr char AP_PASS[] = "ReishiCamSetup26"; // CHANGE this before use outside a private test setup.
constexpr char MDNS_HOST[] = "reishicam";      // Reachable on home LAN at http://reishicam.local
constexpr unsigned XCLK_HZ = 8000000;          // conservative default from supplied custom firmware
constexpr unsigned AF_TIMEOUT_MS = 3500;
constexpr unsigned SETTLE_MS = 250;
constexpr unsigned CAMERA_LOCK_MS = 25000;
constexpr unsigned PREVIEW_INTERVAL_MS = 35;   // cooperative delay, not a guaranteed FPS
constexpr unsigned WIFI_JOIN_TIMEOUT_MS = 30000;
constexpr unsigned WIFI_RETRY_MS = 30000;
constexpr unsigned AP_SHUTDOWN_GRACE_MS = 20000;     // Turn off Setup AP 20s after joining home Wi-Fi
constexpr unsigned WIFI_OFFLINE_FALLBACK_MS = 45000; // Re-enable Setup AP if home Wi-Fi stays offline 45s
constexpr unsigned WIFI_RESET_HOLD_MS = 5000;        // Hold GIO0 for 5s to clear Wi-Fi & re-enter AP setup
constexpr bool VERIFY_PREVIEW_JPEG = true; // downsampled decoder check; set false only after benchmarking
constexpr bool CAMERA_VFLIP = true;       // orientation from manufacturer's Arduino sample
constexpr bool CAMERA_HMIRROR = true;
