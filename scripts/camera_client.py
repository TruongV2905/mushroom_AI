"""Live camera client for Mushroom AI (QR above mushroom + YOLO stage & harvest prediction).

Usage:
    # Auto-identify mushroom bag from QR tag using webcam 0 (press SPACE to analyze, Q to quit):
    python scripts/camera_client.py --source 0 --api-url http://127.0.0.1:8000

    # Auto-capture every 3 seconds when image is sharp and QR is visible:
    python scripts/camera_client.py --source 0 --auto-interval 3.0

    # Manual mushroom ID mode (works even without QR):
    python scripts/camera_client.py --source 0 --mushroom-id 1
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import cv2
import httpx
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.ai.qr_locator import detect_qr  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Live camera client for Mushroom AI")
    parser.add_argument(
        "--source",
        default="0",
        help="Camera index (e.g. '0') or RTSP/HTTP stream URL",
    )
    parser.add_argument(
        "--api-url",
        default="http://127.0.0.1:8000",
        help="Base URL of Mushroom AI FastAPI server",
    )
    parser.add_argument(
        "--mushroom-id",
        type=int,
        default=None,
        help="Optional mushroom ID; if omitted, uses /api/v1/mushrooms/analyze-by-qr",
    )
    parser.add_argument("--qr-size-cm", type=float, default=5.0, help="Printed QR width in cm")
    parser.add_argument(
        "--auto-interval",
        type=float,
        default=0.0,
        help="Auto-send interval in seconds (0 = manual capture with SPACE)",
    )
    parser.add_argument(
        "--min-sharpness",
        type=float,
        default=50.0,
        help="Minimum Laplacian variance required for auto-capture",
    )
    parser.add_argument("--api-key", default="", help="Optional X-API-Key header")
    return parser.parse_args()


def measure_sharpness(frame_bgr: np.ndarray) -> float:
    gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


def send_frame(
    client: httpx.Client,
    api_url: str,
    frame_bgr: np.ndarray,
    mushroom_id: int | None,
    api_key: str,
) -> tuple[int, dict]:
    ok, encoded = cv2.imencode(".jpg", frame_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
    if not ok:
        return 0, {"error": {"message": "Failed to JPEG-encode frame"}}
    endpoint = (
        f"{api_url.rstrip('/')}/api/v1/mushrooms/{mushroom_id}/analyze-image"
        if mushroom_id is not None
        else f"{api_url.rstrip('/')}/api/v1/mushrooms/analyze-by-qr"
    )
    headers = {"X-API-Key": api_key} if api_key else {}
    response = client.post(
        endpoint,
        headers=headers,
        files={"file": ("camera.jpg", encoded.tobytes(), "image/jpeg")},
        timeout=15.0,
    )
    try:
        payload = response.json()
    except ValueError:
        payload = {"raw": response.text}
    return response.status_code, payload


def draw_overlay(
    frame: np.ndarray,
    sharpness: float,
    min_sharpness: float,
    qr_info: object | None,
    last_result: dict | None,
    status_line: str,
) -> np.ndarray:
    canvas = frame.copy()

    # Draw QR quadrilateral & code
    if qr_info is not None:
        pts = np.array(qr_info.corners, dtype=np.int32).reshape((-1, 1, 2))
        qr_color = (0, 165, 255) if qr_info.is_tilted else (0, 255, 0)
        cv2.polylines(canvas, [pts], isClosed=True, color=qr_color, thickness=2)
        qx, qy = int(qr_info.center[0]), int(qr_info.center[1])
        cv2.putText(
            canvas,
            f"QR: {qr_info.code}",
            (max(10, qx - 40), max(25, qy - 15)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.6,
            qr_color,
            2,
        )
        if qr_info.tilt_warning:
            cv2.putText(
                canvas,
                "Tilt warning: hold camera straighter to QR",
                (12, 84),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.55,
                (0, 165, 255),
                2,
            )

    # Draw latest API detections
    if last_result and isinstance(last_result.get("detections"), list):
        for det in last_result["detections"]:
            x1, y1, x2, y2 = [int(v) for v in det["bbox_xyxy"]]
            is_target = bool(det.get("is_target"))
            color = (0, 230, 0) if is_target else (180, 180, 180)
            cv2.rectangle(canvas, (x1, y1), (x2, y2), color, 3 if is_target else 1)
            tag = f"{det['mapped_stage']} {det['confidence']:.0%}"
            cv2.putText(
                canvas,
                tag,
                (x1, max(20, y1 - 8)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.6,
                color,
                2,
            )

    # Top HUD bar
    sharp_color = (0, 220, 0) if sharpness >= min_sharpness else (0, 140, 255)
    cv2.putText(
        canvas,
        f"Sharpness: {sharpness:.0f} | SPACE: analyze | Q: quit",
        (12, 28),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.6,
        sharp_color,
        2,
    )
    cv2.putText(
        canvas,
        status_line,
        (12, 56),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.58,
        (255, 255, 255),
        2,
    )
    return canvas


def format_result_line(status_code: int, payload: dict) -> str:
    if status_code != 200:
        err = payload.get("error", {})
        return f"HTTP {status_code}: {err.get('code', 'ERROR')} - {err.get('message', payload)}"
    st = payload.get("analysis_status")
    if st != "COMPLETED":
        return f"Status: {st} ({payload.get('reason', '')})"
    stage = payload.get("stage")
    days = payload.get("days_until_harvest")
    diam = payload.get("diameter_cm")
    rim = payload.get("white_rim_ratio")
    parts = [f"Stage={stage}"]
    if diam is not None:
        parts.append(f"Diam={diam:.1f}cm")
    if rim is not None:
        parts.append(f"WhiteRim={rim * 100:.0f}%")
    if days is not None:
        parts.append(f"Harvest~{days}d")
    return " | ".join(parts)


def main() -> None:
    args = parse_args()
    source: int | str = int(args.source) if args.source.isdigit() else args.source
    cap = cv2.VideoCapture(source)
    if not cap.isOpened():
        raise RuntimeError(f"Could not open camera source: {args.source}")

    last_sent = 0.0
    last_result: dict | None = None
    status_line = "Ready. Align QR above mushroom and press SPACE."

    try:
        with httpx.Client() as client:
            while True:
                ok, frame = cap.read()
                if not ok:
                    print("[WARN] Failed to read frame from camera.")
                    break

                sharpness = measure_sharpness(frame)
                qr_info = detect_qr(frame, qr_size_cm=args.qr_size_cm)

                now = time.monotonic()
                should_auto = (
                    args.auto_interval > 0
                    and (now - last_sent) >= args.auto_interval
                    and sharpness >= args.min_sharpness
                    and (args.mushroom_id is not None or qr_info is not None)
                )

                key = cv2.waitKey(1) & 0xFF
                if key in (ord("q"), 27):
                    break

                if key == ord(" ") or should_auto:
                    last_sent = now
                    try:
                        code, payload = send_frame(
                            client,
                            args.api_url,
                            frame,
                            args.mushroom_id,
                            args.api_key,
                        )
                        last_result = payload if code == 200 else None
                        status_line = format_result_line(code, payload)
                        print(f"[RESULT] {status_line}")
                    except httpx.HTTPError as exc:
                        status_line = f"API connection error: {exc}"
                        print(f"[ERROR] {status_line}")

                display = draw_overlay(
                    frame,
                    sharpness=sharpness,
                    min_sharpness=args.min_sharpness,
                    qr_info=qr_info,
                    last_result=last_result,
                    status_line=status_line,
                )
                cv2.imshow("Mushroom AI Camera", display)
    finally:
        cap.release()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
