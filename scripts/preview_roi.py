"""Live camera preview with ROI overlay + Preset 1..4 testing for calibration.

Chạy:
    cd d:\CapStone\src_code\mushroom_AI
    .\.venv\Scripts\python.exe scripts\preview_roi.py

Phím tắt trên cửa sổ ảnh:
    1 / 2 / 3 / 4 : Nhảy camera sang Preset 1..4 (ONVIF)
    r             : Nạp lại tọa độ ROI từ file .env
    q hoặc ESC    : Thoát
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import cv2

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.grpc.server.config import CaptureServiceSettings
from app.grpc.server.detector import RoiBox
from app.grpc.server.ptz import OnvifTiltController


def _load_settings() -> CaptureServiceSettings:
    return CaptureServiceSettings()


def _draw_roi_overlay(frame, roi: RoiBox, active_preset: str) -> None:
    h, w = frame.shape[:2]
    rx1, ry1, rx2, ry2 = roi.to_pixel_rect(w, h)
    cx = (rx1 + rx2) // 2
    cy = (ry1 + ry2) // 2

    # Cyan ROI rectangle
    cv2.rectangle(frame, (rx1, ry1), (rx2, ry2), (255, 220, 0), 2)
    # Crosshair at ROI center
    cv2.line(frame, (cx - 20, cy), (cx + 20, cy), (0, 255, 255), 1)
    cv2.line(frame, (cx, cy - 20), (cx, cy + 20), (0, 255, 255), 1)
    cv2.circle(frame, (cx, cy), 4, (0, 255, 255), -1)

    info = (
        f"ROI X:[{roi.x_min:.2f}..{roi.x_max:.2f}] Y:[{roi.y_min:.2f}..{roi.y_max:.2f}] "
        f"| Preset: {active_preset} | [1-4]:Preset  [r]:Reload .env  [q]:Quit"
    )
    cv2.rectangle(frame, (0, 0), (w, 34), (0, 0, 0), -1)
    cv2.putText(frame, info, (10, 23), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 1)


def main() -> None:
    cfg = _load_settings()
    source = cfg.resolved_camera_source
    if source.lower().startswith("rtsp://") and cfg.capture_rtsp_transport:
        os.environ.setdefault(
            "OPENCV_FFMPEG_CAPTURE_OPTIONS",
            f"rtsp_transport;{cfg.capture_rtsp_transport}",
        )

    parsed_source: int | str = int(source) if source.isdigit() else source
    cap = cv2.VideoCapture(parsed_source)
    if not cap.isOpened():
        raise RuntimeError(f"Khong mo duoc camera: {source}")
    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

    host, user, pwd = cfg.resolved_ptz_credentials
    ptz = (
        OnvifTiltController(
            host=host,
            port=cfg.capture_ptz_port,
            username=user,
            password=pwd,
            mode="preset",
            preset_tokens=cfg.resolved_preset_tokens,
        )
        if (cfg.capture_ptz_enabled and host)
        else None
    )

    roi = cfg.resolved_roi
    active_preset = "-"
    win_name = "Mushroom AI - Live Camera + ROI Calibration"
    cv2.namedWindow(win_name, cv2.WINDOW_NORMAL)
    cv2.resizeWindow(win_name, 1280, 720)
    print(f"[OK] Dang xem camera: {source}")
    print("Phim tat: [1-4] nhay Preset | [r] nap lai ROI tu .env | [q] thoat")

    try:
        while True:
            ok, frame = cap.read()
            if not ok or frame is None:
                continue

            _draw_roi_overlay(frame, roi, active_preset)
            cv2.imshow(win_name, frame)

            key = cv2.waitKey(1) & 0xFF
            if key in (ord("q"), 27):
                break
            if key == ord("r"):
                cfg = _load_settings()
                roi = cfg.resolved_roi
                print(f"[RELOAD] ROI = {roi}")
            elif key in (ord("1"), ord("2"), ord("3"), ord("4")):
                pos = int(chr(key))
                active_preset = str(pos)
                if ptz is not None:
                    ptz.move_to_position(pos)
                    print(f"[PTZ] Chuyen sang Preset {pos}")
    finally:
        cap.release()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
