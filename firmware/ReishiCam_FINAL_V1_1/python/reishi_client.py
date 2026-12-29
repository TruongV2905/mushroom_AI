"""ReishiCam client: Tapo-style Wi-Fi onboarding, capture, validation, and AI image gating.
Run --help for the CLI; import CameraClient and capture_with_retry for gantry/backend integration.
"""
from __future__ import annotations

import argparse
import getpass
import http.client
import io
import json
import math
import os
import re
import time
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

import numpy as np
from PIL import Image, ImageFile

# Do not accept truncated JPEG data silently.
ImageFile.LOAD_TRUNCATED_IMAGES = False
SIZES = {"5MP": (2560, 1920), "UXGA": (1600, 1200), "HD": (1280, 720)}
MAX_IMAGE_BYTES = 8 * 1024 * 1024
ROI_DEFAULT = (0.2, 0.2, 0.6, 0.6)


class CameraError(RuntimeError):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class QualityPolicy:
    min_sharpness: float = 80.0  # Starting value ONLY; calibrate on actual mushrooms.
    min_brightness: float = 25.0
    max_brightness: float = 230.0
    max_dark_fraction: float = 0.30
    max_bright_fraction: float = 0.25
    roi: tuple[float, float, float, float] = ROI_DEFAULT

    def __post_init__(self):
        thresholds = (self.min_sharpness, self.min_brightness, self.max_brightness,
                      self.max_dark_fraction, self.max_bright_fraction)
        if not all(math.isfinite(v) for v in thresholds):
            raise ValueError("non-finite quality thresholds")
        if (self.min_sharpness < 0 or not 0 <= self.min_brightness < self.max_brightness <= 255
                or not 0 <= self.max_dark_fraction <= 1 or not 0 <= self.max_bright_fraction <= 1):
            raise ValueError("invalid quality thresholds")
        validate_roi(self.roi)


@dataclass(frozen=True)
class ImageMetrics:
    width: int
    height: int
    sharpness: float
    brightness: float
    dark_fraction: float
    bright_fraction: float
    accepted: bool
    reasons: tuple[str, ...]


def validate_roi(roi):
    if len(roi) != 4:
        raise ValueError("ROI must be x,y,w,h")
    x, y, w, h = roi
    if not all(math.isfinite(v) for v in roi) or not (
            x >= 0 and y >= 0 and w > 0 and h > 0 and x+w <= 1.0000001 and y+h <= 1.0000001):
        raise ValueError("ROI must fit inside the image; use normalized coordinates")


def inspect_image(data: bytes, policy: QualityPolicy, expected: tuple[int, int] | None = None) -> ImageMetrics:
    """Decode the whole JPEG, then evaluate only the chosen (normalized) region."""
    if not 4 <= len(data) <= MAX_IMAGE_BYTES or data[:2] != b"\xff\xd8" or data[-2:] != b"\xff\xd9":
        raise CameraError("INVALID_JPEG_MARKERS")
    try:
        with Image.open(io.BytesIO(data)) as img:
            if img.format != "JPEG":
                raise CameraError("NOT_JPEG")
            width, height = img.size
            if width * height > 6_000_000:
                raise CameraError("IMAGE_TOO_LARGE")
            if expected is not None and img.size != expected:
                raise CameraError(f"WRONG_DIMENSIONS: actual={img.size} expected={expected}")
            img.load()  # full decode, not just jpeg header
            x, y, w, h = policy.roi
            box = (round(x*width), round(y*height), round((x+w)*width), round((y+h)*height))
            region = img.crop(box).convert("L")
            if min(region.size) < 16:
                raise CameraError("ROI_TOO_SMALL")
            # Consistent scoring scale for large ROIs: longest side = 640 px.
            # Never upscale a small ROI; calibrate each size/ROI combination.
            region.thumbnail((640, 640), Image.Resampling.LANCZOS)
            pixels = np.asarray(region, dtype=np.float32)
    except CameraError:
        raise
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise CameraError(f"JPEG_DECODE_FAILED: {exc}") from exc
    c = pixels[1:-1,1:-1]
    lap = pixels[:-2,1:-1] + pixels[2:,1:-1] + pixels[1:-1,:-2] + pixels[1:-1,2:] - 4*c
    sharpness = float(lap.var())
    brightness = float(pixels.mean())
    dark = float((pixels <= 8).mean())
    bright = float((pixels >= 247).mean())
    reasons = []
    if sharpness < policy.min_sharpness: reasons.append("BLUR_OR_LOW_TEXTURE")
    if brightness < policy.min_brightness: reasons.append("DARK")
    if brightness > policy.max_brightness: reasons.append("TOO_BRIGHT")
    if dark > policy.max_dark_fraction: reasons.append("SHADOW_CLIPPING")
    if bright > policy.max_bright_fraction: reasons.append("HIGHLIGHT_CLIPPING")
    return ImageMetrics(width, height, round(sharpness, 3), round(brightness, 3),
                        round(dark, 5), round(bright, 5), not reasons, tuple(reasons))


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class CameraClient:
    def __init__(self, base_url: str = "http://192.168.4.1", timeout: float = 90):
        parts = urlsplit(base_url)
        if parts.scheme != "http" or not parts.hostname or parts.path not in ("", "/") or parts.query or parts.fragment or parts.username or parts.password:
            raise ValueError("base_url must be a trusted local HTTP address, e.g. http://192.168.4.1")
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout must be positive")
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        # Local device calls must not be routed via an environment HTTP proxy or redirected.
        self.opener = build_opener(ProxyHandler({}), _NoRedirect())

    def _request(self, path, method="GET", limit=4096, body: bytes | None = None,
                 headers: dict[str, str] | None = None):
        req_headers = {"Cache-Control": "no-cache"}
        if headers:
            req_headers.update(headers)
        req = Request(self.base_url + path, data=body, method=method, headers=req_headers)
        try:
            with self.opener.open(req, timeout=self.timeout) as r:
                length = r.headers.get("Content-Length")
                data = r.read(limit + 1)
                if len(data) > limit:
                    raise CameraError("RESPONSE_TOO_LARGE")
                if length and int(length) != len(data):
                    raise CameraError("INCOMPLETE_RESPONSE")
                return data, r.headers
        except HTTPError as exc:
            try:
                msg = exc.read(2048).decode("utf-8", "replace")
            finally:
                exc.close()
            raise CameraError(f"HTTP {exc.code}: {msg}", exc.code) from exc
        except CameraError:
            raise
        except (URLError, OSError, TimeoutError, ValueError, http.client.HTTPException) as exc:
            raise CameraError(f"CONNECTION_ERROR: {exc}") from exc

    def status(self):
        data, _ = self._request("/status")
        return json.loads(data.decode("utf-8"))

    def wifi_status(self) -> dict:
        data, _ = self._request("/wifi")
        return json.loads(data.decode("utf-8"))

    def wifi_scan(self) -> list[dict]:
        data, _ = self._request("/wifi/scan", limit=8192)
        payload = json.loads(data.decode("utf-8"))
        return list(payload.get("networks", []))

    def wifi_setup(
        self,
        ssid: str,
        password: str = "",
        *,
        wait: bool = True,
        poll_timeout: float = 35.0,
        poll_interval: float = 1.5,
    ) -> dict:
        """Provision home 2.4 GHz Wi-Fi credentials onto ReishiCam (like Tapo app setup)."""
        ssid_bytes = ssid.strip().encode("utf-8")
        pass_bytes = password.encode("utf-8")
        if not 1 <= len(ssid_bytes) <= 32 or b"\x00" in ssid_bytes:
            raise ValueError("SSID must be 1..32 UTF-8 bytes without NUL")
        if (pass_bytes and len(pass_bytes) < 8) or len(pass_bytes) > 64 or b"\x00" in pass_bytes:
            raise ValueError("Password must be empty (open network) or 8..64 UTF-8 bytes")

        payload = bytes([len(ssid_bytes)]) + ssid_bytes + pass_bytes
        self._request(
            "/wifi",
            method="POST",
            body=payload,
            headers={"X-Reishi-Setup": "1", "Content-Type": "application/octet-stream"},
        )
        if not wait:
            return self.wifi_status()

        deadline = time.monotonic() + max(1.0, poll_timeout)
        last_state: dict = {}
        while time.monotonic() < deadline:
            time.sleep(max(0.05, poll_interval))
            last_state = self.wifi_status()
            state_name = last_state.get("state")
            if state_name == "joined" and last_state.get("ip"):
                return last_state
            if state_name in ("failed", "storage"):
                raise CameraError(f"WIFI_SETUP_{state_name.upper()}: {last_state}")
        raise CameraError(f"WIFI_SETUP_TIMEOUT: {last_state}")

    def wifi_reset(self) -> dict:
        """Clear saved Wi-Fi on ReishiCam and re-enable Setup AP (ReishiCam-FINAL)."""
        data, _ = self._request("/wifi/reset", method="POST", headers={"X-Reishi-Setup": "1"})
        return json.loads(data.decode("utf-8"))

    def command(self, path, **query):
        suffix = "?" + urlencode(query) if query else ""
        data, _ = self._request(path + suffix, "POST")
        return data.decode("utf-8", "replace")

    def shot(self, size="5MP", quality=10, focus=True):
        if size not in SIZES or not 8 <= quality <= 30:
            raise ValueError("invalid size or quality")
        data, headers = self._request("/shot?" + urlencode({
            "size": size, "quality": quality, "focus": int(bool(focus))
        }), "POST", MAX_IMAGE_BYTES)
        if headers.get_content_type() != "image/jpeg":
            raise CameraError("EXPECTED_IMAGE_JPEG")
        expected = SIZES[size]
        if (headers.get("X-Image-Width"), headers.get("X-Image-Height")) != tuple(map(str, expected)):
            raise CameraError("UNEXPECTED_RESPONSE_DIMENSIONS")
        if headers.get("X-JPEG-Quality") != str(quality):
            raise CameraError("UNEXPECTED_RESPONSE_QUALITY")
        af_state = headers.get("X-AF-State", "UNKNOWN")
        if focus and af_state != "FOCUS_REPORTED_LOCKED":
            raise CameraError("AF_NOT_CONFIRMED")
        return data, af_state


def update_env_camera_source(env_path: Path, stream_url: str, camera_url: str) -> None:
    """Persist paired ReishiCam LAN URLs into a .env file for CaptureService / YOLO backend."""
    text = env_path.read_text(encoding="utf-8") if env_path.exists() else ""
    updates = {
        "CAPTURE_CAMERA_SOURCE": stream_url,
        "REISHICAM_URL": camera_url,
    }
    for key, val in updates.items():
        pattern = re.compile(rf"^{re.escape(key)}=.*$", re.MULTILINE)
        line = f"{key}={val}"
        if pattern.search(text):
            text = pattern.sub(line, text)
        else:
            if text and not text.endswith("\n"):
                text += "\n"
            text += line + "\n"
    _atomic_write(env_path, text.encode("utf-8"))


@dataclass
class CaptureOutcome:
    accepted: bool
    path: Path | None
    metrics: ImageMetrics | None
    attempts: list[dict]


def _atomic_write(path: Path, payload: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name+"."+uuid.uuid4().hex+".tmp")
    try:
        tmp.write_bytes(payload)
        os.replace(tmp,path)
    finally:
        if tmp.exists(): tmp.unlink()


def capture_with_retry(client: CameraClient, output: Path | str, *,
                       policy: QualityPolicy, size="5MP", quality=10, retries=3,
                       focus=True, distance_cm: float | None = None,
                       mushroom_id: str | None = None, settle_s=0.5) -> CaptureOutcome:
    """Call only after the XY controller reports the gantry has stopped.
    Returns accepted=False instead of passing poor/failed images into AI.
    focus=False is a diagnostic option, not the normal AI capture path.
    """
    if not 1 <= retries <= 10 or not math.isfinite(settle_s) or settle_s < 0:
        raise ValueError("invalid retry/settle values")
    if size not in SIZES or not 8 <= quality <= 30:
        raise ValueError("invalid size/quality")
    if distance_cm is not None and (not math.isfinite(distance_cm) or distance_cm <= 0):
        raise ValueError("invalid distance")
    output = Path(output)
    timestamp=datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    stem=f"reishi_{timestamp}_{uuid.uuid4().hex[:8]}"
    attempts=[]
    best=None
    accepted=False
    for attempt in range(1,retries+1):
        time.sleep(settle_s)
        try:
            raw, af_state=client.shot(size=size, quality=quality, focus=focus)
            metrics=inspect_image(raw,policy,SIZES[size])
            entry={"attempt":attempt,"af":af_state,**asdict(metrics)}
            attempts.append(entry)
            # Rank rejected examples for diagnostic review only.
            score=(len(metrics.reasons)*-1,metrics.sharpness)
            if best is None or score > best[0] or metrics.accepted:
                best=(score,raw,metrics,af_state)
            if metrics.accepted:
                accepted=True
                break
        except CameraError as exc:
            attempts.append({"attempt":attempt,"error":str(exc)})
            if (((exc.status==503 and "CAMERA_BUSY" not in str(exc)) or (exc.status==422 and "AF_NOT_READY" in str(exc)))
                    and attempt<retries and not any("recover" in a or "recover_error" in a for a in attempts)):
                try: attempts[-1]["recover"]=client.command("/recover")
                except CameraError as rec: attempts[-1]["recover_error"]=str(rec)
    # Never classify a focus-disabled diagnostic as accepted AI data.
    accepted = accepted and focus
    path=None
    metrics=None
    if best is not None:
        _,data,metrics,af_state=best
        category="accepted" if accepted else "rejected"
        path=output/category/(stem+".jpg")
        _atomic_write(path,data)
    log={"accepted":accepted,"file":str(path) if path else None,"size":size,"jpeg_quality":quality,
         "distance_cm":distance_cm,"mushroom_id":mushroom_id,"focus_requested":focus,
         "policy":asdict(policy),"attempts":attempts}
    _atomic_write(output/"logs"/(stem+".json"),json.dumps(log,indent=2,ensure_ascii=False).encode("utf-8"))
    return CaptureOutcome(accepted,path,metrics,attempts)


def parse_roi(text: str):
    try:
        roi=tuple(map(float,text.split(",")))
        validate_roi(roi)
        return roi
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def add_policy_args(parser):
    parser.add_argument("--roi", type=parse_roi, default=ROI_DEFAULT, help="normalized x,y,w,h")
    parser.add_argument("--min-sharpness",type=float,default=80,help="calibrate on real images")
    parser.add_argument("--min-brightness",type=float,default=25)
    parser.add_argument("--max-brightness",type=float,default=230)
    parser.add_argument("--max-dark-fraction",type=float,default=0.30)
    parser.add_argument("--max-bright-fraction",type=float,default=0.25)


def _interactive_wifi_setup(client: CameraClient, ssid: str | None, password: str | None) -> tuple[str, str]:
    chosen_ssid = (ssid or "").strip()
    is_open = False
    if not chosen_ssid:
        print("Đang quét mạng Wi-Fi 2.4 GHz từ camera...")
        nets = client.wifi_scan()
        if nets:
            for idx, net in enumerate(nets, 1):
                lock = "Mở" if net.get("open") else "Bảo mật"
                print(f"  {idx}. {net['ssid']} ({net['rssi']} dBm, {lock})")
            choice = input("Chọn số thứ tự Wi-Fi (hoặc gõ trực tiếp tên Wi-Fi): ").strip()
            if choice.isdigit() and 1 <= int(choice) <= len(nets):
                picked = nets[int(choice) - 1]
                chosen_ssid = picked["ssid"]
                is_open = bool(picked.get("open"))
            else:
                chosen_ssid = choice
        else:
            chosen_ssid = input("Nhập tên Wi-Fi 2.4 GHz: ").strip()

    chosen_pass = password if password is not None else ("" if is_open else getpass.getpass(f"Nhập mật khẩu cho '{chosen_ssid}': "))
    return chosen_ssid, chosen_pass


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="action", required=True)

    probe = sub.add_parser("status", help="Xem trạng thái camera & AF")
    probe.add_argument("--url", default="http://192.168.4.1")

    wstatus = sub.add_parser("wifi-status", help="Xem trạng thái kết nối Wi-Fi & IP LAN của camera")
    wstatus.add_argument("--url", default="http://192.168.4.1")

    wscan = sub.add_parser("wifi-scan", help="Quét danh sách Wi-Fi 2.4 GHz quanh camera")
    wscan.add_argument("--url", default="http://192.168.4.1")

    wsetup = sub.add_parser("wifi-setup", help="Cấu hình Wi-Fi nhà cho camera (giống Tapo C222)")
    wsetup.add_argument("--url", default="http://192.168.4.1")
    wsetup.add_argument("--ssid", default=None, help="Tên Wi-Fi 2.4 GHz (bỏ trống sẽ quét và cho chọn)")
    wsetup.add_argument("--password", default=None, help="Mật khẩu Wi-Fi (bỏ trống sẽ hỏi an toàn)")
    wsetup.add_argument("--timeout", type=float, default=35.0, help="Thời gian chờ camera nối Wi-Fi (giây)")
    wsetup.add_argument("--save-env", type=Path, default=None, help="Tự động lưu URL stream/camera vào file .env")

    wreset = sub.add_parser("wifi-reset", help="Xóa Wi-Fi đã lưu và bật lại AP ReishiCam-FINAL")
    wreset.add_argument("--url", default="http://reishicam.local")

    capture = sub.add_parser("capture", help="Chụp ảnh 5MP AF có kiểm định độ nét")
    capture.add_argument("--url", default="http://reishicam.local")
    capture.add_argument("--output", type=Path, default=Path("captures"))
    capture.add_argument("--size", choices=SIZES, default="5MP")
    capture.add_argument("--quality", type=int, default=10)
    capture.add_argument("--retries", type=int, default=3)
    capture.add_argument("--distance", type=float, default=None, help="distance label in cm")
    capture.add_argument("--mushroom-id")
    capture.add_argument("--settle", type=float, default=0.5)
    capture.add_argument("--no-focus", action="store_true", help="diagnostics only; never accepted for AI")
    add_policy_args(capture)

    inspect = sub.add_parser("inspect", help="Kiểm tra chất lượng ảnh JPEG có sẵn")
    inspect.add_argument("image", type=Path)
    add_policy_args(inspect)

    args = p.parse_args()
    try:
        if args.action == "status":
            print(json.dumps(CameraClient(args.url).status(), indent=2, ensure_ascii=False))
            return 0
        if args.action == "wifi-status":
            print(json.dumps(CameraClient(args.url).wifi_status(), indent=2, ensure_ascii=False))
            return 0
        if args.action == "wifi-scan":
            print(json.dumps(CameraClient(args.url).wifi_scan(), indent=2, ensure_ascii=False))
            return 0
        if args.action == "wifi-setup":
            client = CameraClient(args.url)
            ssid, pwd = _interactive_wifi_setup(client, args.ssid, args.password)
            print(f"Đang gửi cấu hình Wi-Fi '{ssid}' cho camera...")
            res = client.wifi_setup(ssid, pwd, wait=True, poll_timeout=args.timeout)
            ip = res["ip"]
            host = res.get("hostname", "reishicam.local")
            lan_url = res.get("lan_url") or f"http://{ip}"
            stream_url = res.get("stream_url") or f"http://{ip}:81/stream"
            if args.save_env is not None:
                update_env_camera_source(args.save_env, stream_url=stream_url, camera_url=lan_url)
                print(f"Đã lưu cấu hình camera vào: {args.save_env}")
            print(json.dumps({
                "paired": True,
                "ssid": res.get("connected_ssid") or ssid,
                "ip": ip,
                "lan_url": lan_url,
                "mdns_url": f"http://{host}",
                "stream_url": stream_url,
                "next_step": "Chuyển máy tính về lại Wi-Fi nhà để giao tiếp trực tiếp với camera.",
            }, indent=2, ensure_ascii=False))
            return 0
        if args.action == "wifi-reset":
            print(json.dumps(CameraClient(args.url).wifi_reset(), indent=2, ensure_ascii=False))
            return 0

        policy = QualityPolicy(args.min_sharpness, args.min_brightness, args.max_brightness,
                               args.max_dark_fraction, args.max_bright_fraction, args.roi)
        if args.action == "inspect":
            metrics = inspect_image(args.image.read_bytes(), policy)
            print(json.dumps(asdict(metrics), indent=2))
            return 0 if metrics.accepted else 2
        result = capture_with_retry(CameraClient(args.url), args.output, policy=policy, size=args.size,
                                    quality=args.quality, retries=args.retries,
                                    focus=not args.no_focus, distance_cm=args.distance,
                                    mushroom_id=args.mushroom_id, settle_s=args.settle)
        print(json.dumps(asdict(result), indent=2, default=str))
        return 0 if result.accepted else 2
    except (CameraError, ValueError, OSError) as exc:
        print(f"ERROR: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
