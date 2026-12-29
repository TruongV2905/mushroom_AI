"""Live camera preview with ROI overlay, YOLO detection & Preset 1..4 testing.

Chạy:
    cd d:\\CapStone\\src_code\\mushroom_AI
    .\\.venv\\Scripts\\python.exe scripts\\preview_roi.py

Phím tắt trên cửa sổ ảnh:
    1 / 2 / 3 / 4 : Nhảy camera sang Preset 1..4 (ONVIF)
    d             : Bật / tắt nhận diện YOLO trực tiếp
    r             : Nạp lại tọa độ ROI & ngưỡng lọc từ file .env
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

from app.ai.inference import MushroomDetector
from app.ai.postprocessing import RawDetection
from app.grpc.server.config import CaptureServiceSettings
from app.grpc.server.detector import RoiBox, filter_detections
from app.grpc.server.ptz import OnvifTiltController


def _load_settings() -> CaptureServiceSettings:
    return CaptureServiceSettings()


def _draw_box(
    frame,
    det: RawDetection,
    color: tuple[int, int, int],
    label: str,
    thickness: int = 2,
) -> None:
    h, w = frame.shape[:2]
    x1, y1, x2, y2 = [int(round(v)) for v in det.bbox_xyxy]
    cv2.rectangle(frame, (x1, y1), (x2, y2), color, thickness)
    font = cv2.FONT_HERSHEY_SIMPLEX
    scale = max(0.5, min(1.0, w / 1600.0))
    text_thick = max(1, int(round(1.8 * scale)))
    (tw, th), baseline = cv2.getTextSize(label, font, scale, text_thick)
    pad = int(5 * scale)
    bg_y1 = max(0, y1 - th - 2 * pad)
    bg_y2 = max(th + 2 * pad, y1)
    bg_x2 = min(w, x1 + tw + 2 * pad)
    cv2.rectangle(frame, (x1, bg_y1), (bg_x2, bg_y2), color, -1)
    cv2.putText(
        frame,
        label,
        (x1 + pad, bg_y2 - pad - baseline // 2),
        font,
        scale,
        (0, 0, 0),
        text_thick,
    )


def _draw_overlay(
    frame,
    roi: RoiBox,
    active_preset: str,
    detect_enabled: bool,
    detector_ready: bool,
    conf_threshold: float,
    kept: list[RawDetection],
    skipped: list[tuple[RawDetection, str]],
) -> None:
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

    # Skipped detections (orange) with rejection reason for easy calibration
    for det, reason in skipped:
        _draw_box(
            frame,
            det,
            color=(0, 140, 255),
            label=f"SKIP {det.label} {det.confidence * 100:.0f}% [{reason}]",
            thickness=2,
        )

    # Accepted detections (green)
    for det in kept:
        _draw_box(
            frame,
            det,
            color=(0, 220, 0),
            label=f"{det.label} {det.confidence * 100:.1f}%",
            thickness=3,
        )

    det_status = "ON" if (detect_enabled and detector_ready) else ("N/A" if not detector_ready else "OFF")
    info = (
        f"ROI X:[{roi.x_min:.2f}..{roi.x_max:.2f}] Y:[{roi.y_min:.2f}..{roi.y_max:.2f}] "
        f"| Detect:{det_status} (conf={conf_threshold:.2f}, ok={len(kept)}, skip={len(skipped)}) "
        f"| Preset:{active_preset} | [1-4]:Preset [d]:Detect [r]:Reload [q]:Quit"
    )
    cv2.rectangle(frame, (0, 0), (w, 34), (0, 0, 0), -1)
    cv2.putText(frame, info, (10, 23), cv2.FONT_HERSHEY_SIMPLEX, 0.52, (255, 255, 255), 1)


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

    detector = MushroomDetector(
        weights_path=cfg.model_weights_path,
        conf_threshold=cfg.model_conf_threshold,
        device=cfg.model_device,
    )
    detect_enabled = bool(cfg.capture_yolo_enabled and detector.is_configured)
    if detector.is_configured:
        print(f"[OK] Da tai model YOLO: {cfg.model_weights_path} (conf={cfg.model_conf_threshold})")
    else:
        print(f"[WARN] Khong tai duoc model YOLO: {cfg.model_weights_path}")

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
    win_name = "Mushroom AI - Live Camera + ROI + YOLO Detect"
    cv2.namedWindow(win_name, cv2.WINDOW_NORMAL)
    cv2.resizeWindow(win_name, 1280, 720)
    print(f"[OK] Dang xem camera: {source}")
    print("Phim tat: [1-4] nhay Preset | [d] bat/tat YOLO | [r] nap lai .env | [q] thoat")

    try:
        while True:
            ok, frame = cap.read()
            if not ok or frame is None:
                continue

            kept: list[RawDetection] = []
            skipped: list[tuple[RawDetection, str]] = []
            if detect_enabled and detector.is_configured:
                h, w = frame.shape[:2]
                raw_detections = detector.detect_raw(frame)
                kept, skipped = filter_detections(
                    raw_detections,
                    width=w,
                    height=h,
                    edge_margin_px=cfg.capture_edge_margin_px,
                    min_box_size_px=cfg.capture_min_box_size_px,
                    min_box_size_ratio=cfg.capture_min_box_size_ratio,
                    roi=roi,
                )

            _draw_overlay(
                frame,
                roi=roi,
                active_preset=active_preset,
                detect_enabled=detect_enabled,
                detector_ready=detector.is_configured,
                conf_threshold=detector.conf_threshold,
                kept=kept,
                skipped=skipped,
            )
            cv2.imshow(win_name, frame)

            key = cv2.waitKey(1) & 0xFF
            if key in (ord("q"), 27):
                break
            if key == ord("d"):
                detect_enabled = not detect_enabled
                print(f"[DETECT] {'ON' if detect_enabled else 'OFF'}")
            elif key == ord("r"):
                cfg = _load_settings()
                roi = cfg.resolved_roi
                detector.conf_threshold = cfg.model_conf_threshold
                print(
                    f"[RELOAD] ROI={roi} | conf={cfg.model_conf_threshold} "
                    f"| min_px={cfg.capture_min_box_size_px} "
                    f"| min_ratio={cfg.capture_min_box_size_ratio}"
                )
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
