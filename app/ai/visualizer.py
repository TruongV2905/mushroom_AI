"""Render detection overlays onto images and persist original/annotated copies."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import cv2
import numpy as np

from app.ai.inference import decode_image_bgr
from app.ai.qr_locator import QRInfo
from app.schemas.response import AnalysisResult


def render_annotated_image(
    image_bgr: np.ndarray,
    result: AnalysisResult,
    qr_info: QRInfo | None = None,
) -> np.ndarray:
    """Draw bounding boxes, stage labels, QR polygon, and harvest summary on a copy of image."""
    canvas = image_bgr.copy()
    h, w = canvas.shape[:2]
    scale = max(0.6, min(2.2, w / 900.0))
    thickness = max(2, int(round(3 * scale)))
    font = cv2.FONT_HERSHEY_SIMPLEX

    # Draw QR quadrilateral if detected
    if qr_info is not None and qr_info.corners:
        pts = np.array(qr_info.corners, dtype=np.int32).reshape((-1, 1, 2))
        qr_color = (0, 165, 255) if qr_info.is_tilted else (255, 220, 0)
        cv2.polylines(canvas, [pts], isClosed=True, color=qr_color, thickness=thickness)
        qx, qy = int(qr_info.center[0]), int(qr_info.center[1])
        cv2.putText(
            canvas,
            f"QR: {qr_info.code}",
            (max(10, qx - int(60 * scale)), max(int(30 * scale), qy - int(20 * scale))),
            font,
            0.7 * scale,
            qr_color,
            max(2, int(round(2 * scale))),
        )

    # Draw YOLO detections
    for det in result.detections:
        x1, y1, x2, y2 = [int(round(v)) for v in det.bbox_xyxy]
        color = (0, 220, 0) if det.is_target else (0, 180, 255)
        box_thick = thickness + 1 if det.is_target else max(1, thickness - 1)
        cv2.rectangle(canvas, (x1, y1), (x2, y2), color, box_thick)

        label = f"{det.mapped_stage.value} {det.confidence * 100:.1f}%"
        if det.is_target and result.days_until_harvest is not None:
            label += f" | Harvest: {result.days_until_harvest}d"

        font_scale = 0.65 * scale
        text_thick = max(1, int(round(2 * scale)))
        (tw, th), baseline = cv2.getTextSize(label, font, font_scale, text_thick)
        pad = int(6 * scale)
        bg_y1 = max(0, y1 - th - 2 * pad)
        bg_y2 = max(th + 2 * pad, y1)
        bg_x2 = min(w, x1 + tw + 2 * pad)
        cv2.rectangle(canvas, (x1, bg_y1), (bg_x2, bg_y2), color, -1)
        cv2.putText(
            canvas,
            label,
            (x1 + pad, bg_y2 - pad - baseline // 2),
            font,
            font_scale,
            (0, 0, 0),
            text_thick,
        )

    # Draw compact top HUD summary bar
    hud_parts = [f"Status: {result.analysis_status}"]
    if result.stage is not None:
        hud_parts.append(f"Stage: {result.stage.value}")
    if result.white_rim_ratio is not None:
        hud_parts.append(f"Rim: {result.white_rim_ratio * 100:.1f}%")
    if result.diameter_cm is not None:
        hud_parts.append(f"Diam: {result.diameter_cm:.1f}cm")
    if result.days_until_harvest is not None:
        hud_parts.append(f"Harvest: {result.days_until_harvest}d")
    hud_text = " | ".join(hud_parts)

    hud_scale = 0.6 * scale
    hud_thick = max(1, int(round(2 * scale)))
    (hw, hh), _ = cv2.getTextSize(hud_text, font, hud_scale, hud_thick)
    hud_pad = int(10 * scale)
    cv2.rectangle(canvas, (0, 0), (min(w, hw + 2 * hud_pad), hh + 2 * hud_pad), (20, 20, 20), -1)
    cv2.putText(
        canvas,
        hud_text,
        (hud_pad, hh + hud_pad),
        font,
        hud_scale,
        (255, 255, 255),
        hud_thick,
    )
    return canvas


def save_analysis_images(
    image_bytes: bytes,
    result: AnalysisResult,
    uploads_dir: str | Path,
    qr_info: QRInfo | None = None,
) -> tuple[str | None, str | None]:
    """Save original and annotated detection images under `uploads_dir/analyses/`.

    Returns:
        Tuple of URL paths: (original_image_url, annotated_image_url).
    """
    base_dir = Path(uploads_dir)
    sub_dir = Path("analyses") / f"mushroom_{result.mushroom_id}"
    target_dir = base_dir / sub_dir
    target_dir.mkdir(parents=True, exist_ok=True)

    stamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    uid = uuid4().hex[:6]
    ext = ".png" if result.image.format == "PNG" else ".jpg"
    orig_name = f"{stamp}_{uid}_original{ext}"
    ann_name = f"{stamp}_{uid}_annotated.jpg"

    orig_path = target_dir / orig_name
    orig_path.write_bytes(image_bytes)
    original_url = f"/uploads/{sub_dir.as_posix()}/{orig_name}"

    image_bgr = decode_image_bgr(image_bytes)
    if image_bgr is None:
        return original_url, None

    annotated = render_annotated_image(image_bgr, result, qr_info=qr_info)
    ann_path = target_dir / ann_name
    ok, encoded = cv2.imencode(".jpg", annotated, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
    if not ok:
        return original_url, None
    ann_path.write_bytes(encoded.tobytes())
    annotated_url = f"/uploads/{sub_dir.as_posix()}/{ann_name}"
    return original_url, annotated_url
