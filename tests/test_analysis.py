from datetime import UTC, datetime, timedelta
from io import BytesIO

import numpy as np
from fastapi.testclient import TestClient
from PIL import Image

from app.ai.inference import MushroomDetector
from app.ai.postprocessing import (
    GrowthSample,
    RawDetection,
    estimate_harvest,
    map_label_to_stage,
    measure_diameter_cm,
    measure_white_rim_ratio,
)
from app.ai.qr_locator import QRInfo, _build_qr_info, select_detection_relative_to_qr
from app.ai.visualizer import save_analysis_images_to_minio
from app.dependencies import get_detector, get_storage
from app.main import app
from app.schemas.enums import MushroomStage
from app.schemas.response import AnalysisResult, DetectionBox, ImageInfo


class FakeMinioStorage:
    """In-memory stub mirroring MinioStorage.upload_bytes for tests."""

    def __init__(self, public_url: str = "http://minio.test:9000", bucket: str = "test-bkt"):
        self.public_url = public_url
        self.bucket = bucket
        self.objects: dict[str, tuple[bytes, str]] = {}

    def upload_bytes(
        self,
        object_key: str,
        data: bytes,
        content_type: str = "image/jpeg",
        bucket: str | None = None,
    ) -> str:
        target = bucket or self.bucket
        self.objects[object_key] = (data, content_type)
        return f"{self.public_url}/{target}/{object_key}"


def _make_png_bytes(width: int = 320, height: int = 240) -> bytes:
    buf = BytesIO()
    Image.new("RGB", (width, height), color=(120, 70, 40)).save(buf, format="PNG")
    return buf.getvalue()


class FakeConfiguredDetector(MushroomDetector):
    """Deterministic detector for testing API wiring without loading YOLO weights."""

    def __init__(
        self,
        detections: list[RawDetection],
        fake_qr: QRInfo | None = None,
        direction: str = "below",
    ) -> None:
        super().__init__(weights_path="", qr_mushroom_direction=direction)
        self._detections = detections
        self._fake_qr = fake_qr
        self._model = object()
        self._model_version = "fake_yolo11s_v1"

    def detect_qr_from_bytes(self, image_bytes: bytes) -> QRInfo | None:
        return self._fake_qr

    def detect_raw(self, image_bgr: np.ndarray) -> list[RawDetection]:
        return self._detections


# ---------------------------------------------------------------------------
# Original placeholder & upload validation tests (must stay green)
# ---------------------------------------------------------------------------


def test_upload_returns_explicit_model_placeholder(client: TestClient) -> None:
    app.dependency_overrides[get_detector] = lambda: MushroomDetector(weights_path="")
    try:
        created = client.post(
            "/api/v1/mushrooms", json={"code": "LC-100", "name": "Bag 100"}
        ).json()
        image_bytes = BytesIO()
        Image.new("RGB", (32, 20)).save(image_bytes, format="PNG")
        result = client.post(
            f"/api/v1/mushrooms/{created['id']}/analyze-image",
            files={"file": ("sample.png", image_bytes.getvalue(), "image/png")},
        )
        assert result.status_code == 200, result.text
        assert result.json()["image"]["width"] == 32
        assert result.json()["analysis_status"] == "MODEL_NOT_CONFIGURED"
        assert result.json()["days_until_harvest"] is None
    finally:
        app.dependency_overrides.pop(get_detector, None)


def test_invalid_image(client: TestClient) -> None:
    created = client.post(
        "/api/v1/mushrooms", json={"code": "LC-101", "name": "Bag 101"}
    ).json()
    result = client.post(
        f"/api/v1/mushrooms/{created['id']}/analyze-image",
        files={"file": ("fake.png", b"not an image", "image/png")},
    )
    assert result.status_code == 422
    assert result.json()["error"]["code"] == "INVALID_IMAGE"


def test_unsupported_upload_content_type(client: TestClient) -> None:
    created = client.post(
        "/api/v1/mushrooms", json={"code": "LC-102", "name": "Bag 102"}
    ).json()
    response = client.post(
        f"/api/v1/mushrooms/{created['id']}/analyze-image",
        files={"file": ("fake.txt", b"not an image", "text/plain")},
    )
    assert response.status_code == 415
    assert response.json()["error"]["code"] == "UNSUPPORTED_MEDIA_TYPE"


# ---------------------------------------------------------------------------
# Unit tests: QR spatial locator, tilt check, white-rim HSV & harvest estimator
# ---------------------------------------------------------------------------


def test_qr_geometry_and_below_selection() -> None:
    square = np.array([[100, 40], [150, 40], [150, 90], [100, 90]], dtype=float)
    qr = _build_qr_info("LC-001", square, qr_size_cm=5.0)
    assert qr is not None
    assert qr.code == "LC-001"
    assert qr.is_tilted is False
    assert abs(qr.cm_per_pixel - 0.1) < 1e-6  # 5 cm / 50 px

    # Detections: 0 = neighbor bag on the right, 1 = target directly below QR, 2 = lower shelf
    candidates = [
        ((260.0, 120.0, 340.0, 180.0), 0.95),
        ((80.0, 120.0, 170.0, 185.0), 0.88),
        ((85.0, 420.0, 165.0, 480.0), 0.99),
    ]
    chosen = select_detection_relative_to_qr(candidates, qr, direction="below")
    assert chosen == 1


def test_qr_tilt_warning_triggers_on_skewed_quad() -> None:
    skewed = np.array([[100, 40], [180, 45], [160, 80], [110, 75]], dtype=float)
    qr = _build_qr_info("LC-TILT", skewed, qr_size_cm=5.0)
    assert qr is not None
    assert qr.is_tilted is True
    assert qr.tilt_warning is not None


def test_white_rim_ratio_distinguishes_thick_vs_thin_rim() -> None:
    # Brown cap with no white rim
    cap_no_rim = np.full((100, 100, 3), (40, 80, 140), dtype=np.uint8)
    ratio_none = measure_white_rim_ratio(cap_no_rim, (0, 0, 100, 100))
    assert ratio_none is not None and ratio_none < 0.05

    # Brown cap with thick white rim border
    cap_with_rim = cap_no_rim.copy()
    cap_with_rim[:20, :] = (240, 240, 240)
    cap_with_rim[-20:, :] = (240, 240, 240)
    ratio_thick = measure_white_rim_ratio(cap_with_rim, (0, 0, 100, 100))
    assert ratio_thick is not None and ratio_thick > 0.30


def test_harvest_estimator_uses_visual_and_growth_trend() -> None:
    assert map_label_to_stage("primordium") == MushroomStage.PRIMORDIUM
    assert map_label_to_stage("ganoderma") == MushroomStage.MATURING
    assert measure_diameter_cm((10.0, 20.0, 90.0, 80.0), 0.1) == 8.0

    # Level 1: thicker white rim estimates more days left than thin white rim in MATURING
    early = estimate_harvest(MushroomStage.MATURING, white_rim_ratio=0.35)
    late = estimate_harvest(MushroomStage.MATURING, white_rim_ratio=0.04)
    assert early.estimation_method == "STAGE_AND_VISUAL"
    assert early.days_until_harvest is not None and late.days_until_harvest is not None
    assert early.days_until_harvest > late.days_until_harvest

    # Level 2: growth trend from multi-day history (4cm -> 7cm over 6 days => 0.5 cm/day)
    now = datetime(2026, 11, 25, tzinfo=UTC)
    history = [GrowthSample(recorded_at=now - timedelta(days=6), diameter_cm=4.0)]
    trend = estimate_harvest(
        MushroomStage.MATURING,
        diameter_cm=7.0,
        history=history,
        target_diameter_cm=11.0,
        now=now,
    )
    assert trend.estimation_method == "GROWTH_TREND"
    assert trend.growth_rate_cm_per_day == 0.5
    assert trend.days_until_harvest == 8  # (11 - 7) / 0.5 = 8 days


def test_save_analysis_images_uploads_original_and_annotated_to_minio() -> None:
    raw = _make_png_bytes(320, 240)
    result = AnalysisResult(
        mushroom_id=7,
        image=ImageInfo(width=320, height=240, format="PNG"),
        analysis_status="COMPLETED",
        stage=MushroomStage.HARVEST_READY,
        confidence=0.91,
        white_rim_ratio=0.03,
        harvest_ready=True,
        days_until_harvest=0,
        detections=[
            DetectionBox(
                label="harvest_ready",
                mapped_stage=MushroomStage.HARVEST_READY,
                confidence=0.91,
                bbox_xyxy=(40.0, 50.0, 220.0, 200.0),
                is_target=True,
            )
        ],
    )
    fake_storage = FakeMinioStorage()
    orig_url, ann_url = save_analysis_images_to_minio(raw, result, storage=fake_storage)
    assert orig_url is not None and "/analyses/mushroom_7/" in orig_url
    assert ann_url is not None and ann_url.endswith("_annotated.jpg")
    assert len(fake_storage.objects) == 2
    assert any(k.endswith("_original.png") for k in fake_storage.objects)
    assert any(k.endswith("_annotated.jpg") for k in fake_storage.objects)


# ---------------------------------------------------------------------------
# End-to-end API tests with mocked configured detector
# ---------------------------------------------------------------------------


def test_configured_detector_updates_stage_and_saves_history(client: TestClient) -> None:
    created = client.post(
        "/api/v1/mushrooms", json={"code": "LC-200", "name": "Bag 200"}
    ).json()
    qr = _build_qr_info(
        "LC-200",
        np.array([[135, 20], [185, 20], [185, 70], [135, 70]], dtype=float),
        qr_size_cm=5.0,
    )
    fake_detector = FakeConfiguredDetector(
        detections=[
            RawDetection(label="maturing", confidence=0.91, bbox_xyxy=(110, 100, 200, 175)),
            RawDetection(label="primordium", confidence=0.96, bbox_xyxy=(270, 110, 310, 150)),
        ],
        fake_qr=qr,
        direction="below",
    )
    fake_storage = FakeMinioStorage()
    app.dependency_overrides[get_detector] = lambda: fake_detector
    app.dependency_overrides[get_storage] = lambda: fake_storage
    try:
        resp = client.post(
            "/api/v1/mushrooms/analyze-by-qr",
            files={"file": ("cam.png", _make_png_bytes(), "image/png")},
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["analysis_status"] == "COMPLETED"
        assert body["mushroom_id"] == created["id"]
        assert body["qr_code"] == "LC-200"
        assert body["stage"] == "MATURING"
        assert body["diameter_cm"] == 9.0  # 90px * (5cm / 50px)
        assert body["days_until_harvest"] is not None
        assert body["original_image_url"].startswith("http://minio.test:9000/test-bkt/analyses/")
        assert body["annotated_image_url"].endswith("_annotated.jpg")

        # Verify mushroom stage updated and history record saved
        bag = client.get(f"/api/v1/mushrooms/{created['id']}").json()
        assert bag["stage"] == "MATURING"
        assert bag["fruiting_started_at"] is not None

        hist = client.get(f"/api/v1/mushrooms/{created['id']}/analyses").json()
        assert hist["total"] == 1
        assert hist["items"][0]["qr_code"] == "LC-200"
        assert hist["items"][0]["diameter_cm"] == 9.0
    finally:
        app.dependency_overrides.pop(get_detector, None)
        app.dependency_overrides.pop(get_storage, None)


def test_analyze_by_qr_returns_422_when_no_qr_present(client: TestClient) -> None:
    fake_detector = FakeConfiguredDetector(detections=[], fake_qr=None)
    app.dependency_overrides[get_detector] = lambda: fake_detector
    try:
        resp = client.post(
            "/api/v1/mushrooms/analyze-by-qr",
            files={"file": ("no_qr.png", _make_png_bytes(), "image/png")},
        )
        assert resp.status_code == 422
        assert resp.json()["error"]["code"] == "QR_NOT_DETECTED"
    finally:
        app.dependency_overrides.pop(get_detector, None)
