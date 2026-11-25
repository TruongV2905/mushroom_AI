"""QR code detection, directional mushroom matching (below/left/right/above), scale & tilt check."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

import cv2
import numpy as np

MAX_TILT_DISTORTION = 0.25
QRDirection = Literal["below", "left", "right", "above"]


@dataclass(frozen=True)
class QRInfo:
    code: str
    corners: tuple[tuple[float, float], ...]
    center: tuple[float, float]
    pixel_size: float
    cm_per_pixel: float
    left_unit_vector: tuple[float, float]
    down_unit_vector: tuple[float, float]
    perspective_distortion: float
    is_tilted: bool
    tilt_warning: str | None


def _normalize(dx: float, dy: float, fallback: tuple[float, float]) -> tuple[float, float]:
    norm = math.hypot(dx, dy)
    if norm <= 1e-6:
        return fallback
    return (dx / norm, dy / norm)


def _build_qr_info(
    code: str,
    pts: np.ndarray,
    qr_size_cm: float,
    depth_scale_factor: float = 1.0,
) -> QRInfo | None:
    quad = pts.reshape(-1, 2).astype(float)
    if quad.shape != (4, 2):
        return None
    # OpenCV QRCodeDetector orders corners clockwise: [TL, TR, BR, BL]
    tl, tr, br, bl = quad[0], quad[1], quad[2], quad[3]
    top_edge = float(np.linalg.norm(tr - tl))
    right_edge = float(np.linalg.norm(br - tr))
    bottom_edge = float(np.linalg.norm(bl - br))
    left_edge = float(np.linalg.norm(tl - bl))
    edges = [top_edge, right_edge, bottom_edge, left_edge]

    min_edge = min(edges)
    max_edge = max(edges)
    # Horizontal width is more stable under slight vertical pitch tilt (camera looking downward).
    horiz_edge = (top_edge + bottom_edge) / 2.0
    mean_edge = sum(edges) / 4.0
    if mean_edge <= 1.0 or max_edge <= 1.0 or horiz_edge <= 1.0:
        return None

    distortion = (max_edge - min_edge) / max_edge
    is_tilted = distortion > MAX_TILT_DISTORTION
    tilt_warning = (
        "Camera angle is too tilted relative to QR code; hold camera straighter for accurate size."
        if is_tilted
        else None
    )

    left_vec = (tl - tr) + (bl - br)
    down_vec = (bl - tl) + (br - tr)
    left_unit = _normalize(float(left_vec[0]), float(left_vec[1]), (-1.0, 0.0))
    down_unit = _normalize(float(down_vec[0]), float(down_vec[1]), (0.0, 1.0))

    center = (float(quad[:, 0].mean()), float(quad[:, 1].mean()))
    corners = tuple((round(float(x), 2), round(float(y), 2)) for x, y in quad)

    # Use horizontal QR edge for width scale + optional depth factor when cap protrudes in front.
    cm_per_pixel = (qr_size_cm / horiz_edge) * depth_scale_factor

    return QRInfo(
        code=code.strip(),
        corners=corners,
        center=center,
        pixel_size=round(mean_edge, 2),
        cm_per_pixel=cm_per_pixel,
        left_unit_vector=left_unit,
        down_unit_vector=down_unit,
        perspective_distortion=round(distortion, 4),
        is_tilted=is_tilted,
        tilt_warning=tilt_warning,
    )


def detect_qr(
    image_bgr: np.ndarray,
    qr_size_cm: float = 5.0,
    depth_scale_factor: float = 1.0,
) -> QRInfo | None:
    """Detect and decode a QR code from a BGR image, with CLAHE contrast fallback."""
    if image_bgr is None or image_bgr.size == 0:
        return None
    detector = cv2.QRCodeDetector()

    candidates = [image_bgr]
    gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    candidates.append(clahe.apply(gray))

    for candidate in candidates:
        text, points, _ = detector.detectAndDecode(candidate)
        if text and points is not None:
            info = _build_qr_info(
                text,
                points,
                qr_size_cm=qr_size_cm,
                depth_scale_factor=depth_scale_factor,
            )
            if info is not None and info.code:
                return info
    return None


def _direction_axes(
    qr_info: QRInfo, direction: QRDirection
) -> tuple[tuple[float, float], tuple[float, float]]:
    """Return (primary_axis, lateral_axis) in QR local coordinates."""
    lx, ly = qr_info.left_unit_vector
    dx, dy = qr_info.down_unit_vector
    if direction == "below":
        return (dx, dy), (lx, ly)
    if direction == "above":
        return (-dx, -dy), (lx, ly)
    if direction == "right":
        return (-lx, -ly), (dx, dy)
    # "left"
    return (lx, ly), (dx, dy)


def select_detection_relative_to_qr(
    bboxes_and_conf: list[tuple[tuple[float, float, float, float], float]],
    qr_info: QRInfo,
    direction: QRDirection = "below",
    max_primary_qr_units: float = 5.0,
    max_lateral_qr_units: float = 2.0,
) -> int | None:
    """Select the target mushroom positioned along `direction` relative to the QR code.

    Designed for dense mushroom racks:
    - With `direction="below"`, selects the mushroom directly beneath the QR on the same bag
      while rejecting neighboring bags to the left/right (`max_lateral_qr_units`) and bags
      on lower shelf tiers (`max_primary_qr_units`).
    """
    qx, qy = qr_info.center
    (px, py), (sx, sy) = _direction_axes(qr_info, direction)
    qr_px = qr_info.pixel_size

    best_idx: int | None = None
    best_score: float = float("inf")

    for idx, (bbox, conf) in enumerate(bboxes_and_conf):
        x1, y1, x2, y2 = bbox
        cx = (x1 + x2) / 2.0
        cy = (y1 + y2) / 2.0
        bw = max(1.0, x2 - x1)
        bh = max(1.0, y2 - y1)

        vx = cx - qx
        vy = cy - qy
        primary_proj = vx * px + vy * py
        lateral_offset = abs(vx * sx + vy * sy)

        # Bound search region to avoid adjacent bags and lower shelf tiers.
        max_primary = max(max_primary_qr_units * qr_px, 2.5 * max(bw, bh))
        max_lateral = max(max_lateral_qr_units * qr_px, 0.75 * max(bw, bh))
        if primary_proj <= 0.2 * qr_px or primary_proj > max_primary:
            continue
        if lateral_offset > max_lateral:
            continue

        # Prefer centered & closest mushroom to the QR; break ties with confidence.
        score = (primary_proj + 1.2 * lateral_offset) / max(qr_px, 1.0) - 0.5 * conf
        if score < best_score:
            best_score = score
            best_idx = idx

    return best_idx
