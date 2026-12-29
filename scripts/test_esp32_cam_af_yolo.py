"""ESP32-CAM (OV5640 Auto-Focus) + YOLO nhận diện nấm (USB-TypeC Serial hoặc WiFi HTTP).

Cách chạy (đọc trực tiếp qua cáp USB-TypeC - tự động dò cổng COM):
    cd d:\\CapStone\\src_code\\mushroom_AI
    .\\.venv\\Scripts\\python.exe scripts\\test_esp32_cam_af_yolo.py

Chỉ định rõ cổng COM (ví dụ COM5):
    .\\.venv\\Scripts\\python.exe scripts\\test_esp32_cam_af_yolo.py --port COM5

Hoặc nếu ESP32-CAM đang phát WiFi HTTP stream:
    .\\.venv\\Scripts\\python.exe scripts\\test_esp32_cam_af_yolo.py --url http://192.168.1.50

Phím tắt trên cửa sổ ảnh:
    f          : Kích hoạt Auto-Focus 1 lần (OV5640 VCM)
    c          : Bật Auto-Focus liên tục
    x          : Khóa / tạm dừng Auto-Focus
    d          : Bật / tắt nhận diện nấm YOLO
    s          : Lưu ảnh gốc + ảnh có bounding box vào logs/esp32_test/
    q hoặc ESC : Thoát
"""

from __future__ import annotations

import argparse
import struct
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.ai.inference import MushroomDetector
from app.ai.postprocessing import RawDetection
from app.grpc.server.config import CaptureServiceSettings
from app.grpc.server.detector import RoiBox, filter_detections

FRAME_HEADER = b"\xaa\x55\xa5\x5a"
MAX_JPEG_BYTES = 512 * 1024  # 512 KB sanity cap


# ---------------------------------------------------------------------------
# Nguồn 1: Đọc trực tiếp từ ESP32-CAM qua cáp USB-TypeC (Serial COM)
# ---------------------------------------------------------------------------
class Esp32SerialCamera:
    def __init__(self, port: str, baudrate: int = 921600, timeout: float = 2.0) -> None:
        try:
            import serial  # type: ignore[import-untyped]
        except ImportError as exc:
            raise SystemExit(
                "Chưa cài pyserial! Hãy chạy:\n"
                "  .\\.venv\\Scripts\\pip.exe install pyserial"
            ) from exc

        self._serial_mod = serial
        self.port = port
        self.baudrate = baudrate
        self.ser = serial.Serial(port=port, baudrate=baudrate, timeout=timeout)
        # Tránh reset cứng không cần thiết trên một số mạch CH340
        self.ser.dtr = False
        self.ser.rts = False
        time.sleep(0.5)
        self.ser.reset_input_buffer()
        self.buf = bytearray()
        self.last_status = "CONNECTED"
        self.send_command("STREAM1")

    def send_command(self, cmd: str) -> None:
        self.ser.write(f"{cmd.strip()}\n".encode("ascii"))
        self.ser.flush()

    def trigger_autofocus(self) -> None:
        self.last_status = "AF_TRIGGERED..."
        self.send_command("AF")

    def enable_continuous_af(self) -> None:
        self.last_status = "AFC_REQUESTED..."
        self.send_command("AFC")

    def pause_af(self) -> None:
        self.last_status = "AF_PAUSED"
        self.send_command("AFOFF")

    def _extract_status_lines(self, prefix: bytes) -> None:
        for line in prefix.splitlines():
            if b"STATUS:" in line:
                try:
                    text = line.decode("ascii", errors="ignore")
                    self.last_status = text.split("STATUS:", 1)[1].strip()
                except Exception:
                    pass

    def read_frame(self, timeout_sec: float = 3.0) -> np.ndarray | None:
        deadline = time.monotonic() + timeout_sec
        while time.monotonic() < deadline:
            waiting = self.ser.in_waiting
            chunk = self.ser.read(waiting if waiting > 0 else 64)
            if chunk:
                self.buf.extend(chunk)

            idx = self.buf.find(FRAME_HEADER)
            if idx == -1:
                if len(self.buf) > 4096:
                    self._extract_status_lines(bytes(self.buf[:-4]))
                    del self.buf[:-4]
                continue

            if idx > 0:
                self._extract_status_lines(bytes(self.buf[:idx]))
                del self.buf[:idx]

            if len(self.buf) < 8:
                continue

            jpeg_len = struct.unpack("<I", self.buf[4:8])[0]
            if jpeg_len == 0 or jpeg_len > MAX_JPEG_BYTES:
                # Sai sync -> bỏ header này đi tìm lại
                del self.buf[:4]
                continue

            total_needed = 8 + jpeg_len
            if len(self.buf) < total_needed:
                continue

            jpeg_bytes = bytes(self.buf[8:total_needed])
            del self.buf[:total_needed]

            arr = np.frombuffer(jpeg_bytes, dtype=np.uint8)
            frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
            if frame is not None:
                return frame
        return None

    def close(self) -> None:
        try:
            self.send_command("STREAM0")
        except Exception:
            pass
        if self.ser and self.ser.is_open:
            self.ser.close()


# ---------------------------------------------------------------------------
# Nguồn 2: Đọc từ ESP32-CAM WiFi HTTP Stream (tuỳ chọn nếu dùng --url)
# ---------------------------------------------------------------------------
class Esp32HttpCamera:
    """Đọc MJPEG trực tiếp không qua FFmpeg để giảm độ trễ về 0ms, tự fallback /capture nếu :81 bận."""

    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.use_capture_poll = False
        self._lock = threading.Lock()
        self._latest_frame: np.ndarray | None = None
        self._frame_seq = 0
        self._last_read_seq = 0
        self._stop_event = threading.Event()
        self._stream_url = (
            self.base_url
            if self.base_url.endswith("/stream")
            else f"{self.base_url}:81/stream"
            if ":" not in self.base_url.split("//", 1)[-1]
            else f"{self.base_url}/stream"
        )
        self.last_status = f"Connecting {self._stream_url}"
        self._reader_thread = threading.Thread(target=self._reader_loop, daemon=True)
        self._reader_thread.start()

    def _publish(self, frame: np.ndarray) -> None:
        with self._lock:
            self._latest_frame = frame
            self._frame_seq += 1

    def _read_mjpeg_direct(self) -> None:
        import urllib.request

        with urllib.request.urlopen(self._stream_url, timeout=2.5) as resp:
            self.last_status = f"STREAM {self._stream_url}"
            buf = bytearray()
            while not self._stop_event.is_set():
                chunk = resp.read(4096)
                if not chunk:
                    break
                buf.extend(chunk)
                while True:
                    soi = buf.find(b"\xff\xd8")
                    if soi == -1:
                        if len(buf) > 4096:
                            del buf[:-2]
                        break
                    eoi = buf.find(b"\xff\xd9", soi + 2)
                    if eoi == -1:
                        if soi > 0:
                            del buf[:soi]
                        break
                    jpg = bytes(buf[soi : eoi + 2])
                    del buf[: eoi + 2]
                    img = cv2.imdecode(np.frombuffer(jpg, dtype=np.uint8), cv2.IMREAD_COLOR)
                    if img is not None:
                        self._publish(img)

    def _poll_capture_once(self) -> bool:
        import urllib.request

        try:
            with urllib.request.urlopen(f"{self.base_url}/capture", timeout=2.5) as resp:
                data = resp.read()
            img = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
            if img is not None:
                self._publish(img)
                return True
        except Exception:
            pass
        return False

    def _reader_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self._read_mjpeg_direct()
            except Exception:
                self.last_status = "HTTP /capture (đóng tab web để mượt nhất)"
                for _ in range(10):
                    if self._stop_event.is_set():
                        return
                    self._poll_capture_once()
                    time.sleep(0.02)

    def _call_endpoint(self, path: str) -> None:
        import urllib.request

        url = f"{self.base_url}{path}"
        try:
            with urllib.request.urlopen(url, timeout=12.0) as resp:
                body = resp.read().decode("utf-8", errors="ignore").strip()
                self.last_status = body or f"HTTP {resp.status}: {path}"
        except Exception as exc:
            self.last_status = f"ERR {path}: {exc}"

    def trigger_autofocus(self) -> None:
        self._call_endpoint("/af")

    def enable_continuous_af(self) -> None:
        self._call_endpoint("/af_continuous")

    def pause_af(self) -> None:
        self._call_endpoint("/af_off")

    def read_frame(self) -> np.ndarray | None:
        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline:
            with self._lock:
                if self._latest_frame is not None and self._frame_seq != self._last_read_seq:
                    self._last_read_seq = self._frame_seq
                    return self._latest_frame
            time.sleep(0.005)
        return None

    def close(self) -> None:
        self._stop_event.set()
        if self._reader_thread is not None:
            self._reader_thread.join(timeout=1.0)


def auto_detect_esp32_port() -> str | None:
    try:
        import serial.tools.list_ports as list_ports  # type: ignore[import-untyped]
    except ImportError:
        return None

    ports = list(list_ports.comports())
    if not ports:
        return None

    keywords = ("CH340", "CH341", "CP210", "USB-SERIAL", "UART", "ESP32", "JTAG")
    for p in ports:
        desc = f"{p.description} {p.manufacturer or ''}".upper()
        if any(k in desc for k in keywords):
            return p.device
    return ports[0].device


def compute_sharpness(frame_bgr: np.ndarray) -> float:
    """Tính độ nét ảnh bằng phương sai Laplacian (số càng cao ảnh càng nét)."""
    gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


def draw_box(
    frame: np.ndarray,
    det: RawDetection,
    color: tuple[int, int, int],
    label: str,
    thickness: int = 2,
) -> None:
    h, w = frame.shape[:2]
    x1, y1, x2, y2 = [int(round(v)) for v in det.bbox_xyxy]
    cv2.rectangle(frame, (x1, y1), (x2, y2), color, thickness)
    font = cv2.FONT_HERSHEY_SIMPLEX
    scale = max(0.5, min(0.9, w / 1200.0))
    text_thick = max(1, int(round(1.8 * scale)))
    (tw, th), baseline = cv2.getTextSize(label, font, scale, text_thick)
    pad = int(4 * scale)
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


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Test ESP32-CAM OV5640 Auto-Focus + nhận diện nấm YOLO"
    )
    parser.add_argument(
        "--port",
        type=str,
        default="",
        help="Cổng COM USB-TypeC (vd: COM5). Để trống sẽ tự động dò.",
    )
    parser.add_argument(
        "--baud",
        type=int,
        default=921600,
        help="Baudrate Serial (mặc định 921600, phải khớp firmware USB).",
    )
    parser.add_argument(
        "--url",
        type=str,
        default="",
        help="Dùng HTTP stream WiFi thay cho USB Serial (vd: http://192.168.1.50).",
    )
    parser.add_argument(
        "--weights",
        type=str,
        default="",
        help="Đường dẫn file weights YOLO (.pt). Mặc định lấy từ .env.",
    )
    parser.add_argument(
        "--conf",
        type=float,
        default=0.0,
        help="Ngưỡng confidence YOLO (mặc định lấy từ .env).",
    )
    parser.add_argument(
        "--auto-af-threshold",
        type=float,
        default=0.0,
        help="Nếu > 0: tự động gọi AF khi độ nét (Laplacian) tụt dưới ngưỡng này.",
    )
    args = parser.parse_args()

    cfg = CaptureServiceSettings()
    weights_path = args.weights or cfg.model_weights_path
    conf_threshold = args.conf if args.conf > 0 else cfg.model_conf_threshold

    print(f"[INFO] Đang nạp model YOLO: {weights_path} (conf={conf_threshold:.2f})")
    detector = MushroomDetector(
        weights_path=weights_path,
        conf_threshold=conf_threshold,
        device=cfg.model_device,
    )
    if not detector.is_configured:
        print("[WARN] Không nạp được model YOLO! Kiểm tra lại đường dẫn weights.")

    roi = RoiBox(
        x_min=cfg.capture_roi_x_min,
        x_max=cfg.capture_roi_x_max,
        y_min=cfg.capture_roi_y_min,
        y_max=cfg.capture_roi_y_max,
    )

    if args.url:
        print(f"[INFO] Kết nối ESP32-CAM qua HTTP: {args.url}")
        cam: Esp32SerialCamera | Esp32HttpCamera = Esp32HttpCamera(args.url)
    else:
        port = args.port or auto_detect_esp32_port()
        if not port:
            raise SystemExit(
                "[ERROR] Không tìm thấy cổng COM nào!\n"
                "  1. Kiểm tra cáp USB-TypeC có truyền dữ liệu không (không phải cáp chỉ sạc).\n"
                "  2. Cài driver CH340/CP2102 trên Windows Device Manager.\n"
                "  3. Hoặc truyền rõ: --port COM5"
            )
        print(f"[INFO] Kết nối ESP32-CAM qua USB-TypeC Serial: {port} @ {args.baud} baud")
        cam = Esp32SerialCamera(port=port, baudrate=args.baud)

    win_name = "ESP32-CAM OV5640 Auto-Focus + Mushroom YOLO"
    cv2.namedWindow(win_name, cv2.WINDOW_NORMAL)
    cv2.resizeWindow(win_name, 800, 600)

    save_dir = PROJECT_ROOT / "logs" / "esp32_test"
    detect_enabled = True
    last_af_auto_time = 0.0
    prev_ts = time.monotonic()
    fps = 0.0

    # Chạy YOLO trên luồng nền riêng để cửa sổ hiển thị chạy tối đa FPS camera không bị khựng/giật!
    yolo_lock = threading.Lock()
    yolo_stop = threading.Event()
    yolo_pending_frame: list[np.ndarray | None] = [None]
    yolo_results: tuple[list[RawDetection], list[tuple[RawDetection, str]]] = ([], [])

    def _yolo_worker() -> None:
        nonlocal yolo_results
        while not yolo_stop.is_set():
            with yolo_lock:
                frm = yolo_pending_frame[0]
                yolo_pending_frame[0] = None
            if frm is None or not detect_enabled or not detector.is_configured:
                time.sleep(0.01)
                continue
            fh, fw = frm.shape[:2]
            raw_dets = detector.detect_raw(frm)
            k, sk = filter_detections(
                raw_dets,
                width=fw,
                height=fh,
                edge_margin_px=cfg.capture_edge_margin_px,
                min_box_size_px=cfg.capture_min_box_size_px,
                min_box_size_ratio=cfg.capture_min_box_size_ratio,
                roi=roi,
            )
            with yolo_lock:
                yolo_results = (k, sk)

    yolo_thread = threading.Thread(target=_yolo_worker, daemon=True)
    yolo_thread.start()

    print("[INFO] Phím tắt: [f] Auto-Focus | [c] AF liên tục | [x] Khóa AF | [d] YOLO | [s] Lưu ảnh | [q] Thoát")

    try:
        while True:
            frame = cam.read_frame()
            if frame is None:
                print("[WARN] Chưa nhận được frame từ ESP32-CAM... (kiểm tra kết nối WiFi/COM)")
                key = cv2.waitKey(50) & 0xFF
                if key in (ord("q"), 27):
                    break
                continue

            now = time.monotonic()
            dt = max(1e-6, now - prev_ts)
            fps = 0.8 * fps + 0.2 * (1.0 / dt)
            prev_ts = now

            sharpness = compute_sharpness(frame)

            # Tùy chọn: tự động kích hoạt Auto-Focus khi ảnh bị mờ quá ngưỡng
            if (
                args.auto_af_threshold > 0
                and sharpness < args.auto_af_threshold
                and (now - last_af_auto_time) > 3.0
            ):
                cam.trigger_autofocus()
                last_af_auto_time = now

            h, w = frame.shape[:2]

            if detect_enabled and detector.is_configured:
                with yolo_lock:
                    yolo_pending_frame[0] = frame
                    kept, skipped = yolo_results
            else:
                kept, skipped = [], []

            # Phóng to khung hiển thị (nếu ảnh < 640px) để chữ trên thanh trạng thái sắc nét dễ đọc
            disp_scale = 2 if w < 640 else 1
            display = (
                cv2.resize(frame, (w * disp_scale, h * disp_scale), interpolation=cv2.INTER_LINEAR)
                if disp_scale > 1
                else frame.copy()
            )
            dh, dw = display.shape[:2]

            # Vẽ khung ROI
            rx1, ry1, rx2, ry2 = roi.to_pixel_rect(dw, dh)
            cv2.rectangle(display, (rx1, ry1), (rx2, ry2), (255, 220, 0), 1)

            def _scaled_det(d: RawDetection) -> RawDetection:
                if disp_scale == 1:
                    return d
                x1, y1, x2, y2 = d.bbox_xyxy
                return RawDetection(
                    label=d.label,
                    confidence=d.confidence,
                    bbox_xyxy=(x1 * disp_scale, y1 * disp_scale, x2 * disp_scale, y2 * disp_scale),
                )

            for det, reason in skipped:
                draw_box(
                    display,
                    _scaled_det(det),
                    color=(0, 140, 255),
                    label=f"SKIP {det.label} {det.confidence * 100:.0f}% [{reason}]",
                    thickness=1,
                )

            for det in kept:
                draw_box(
                    display,
                    _scaled_det(det),
                    color=(0, 220, 0),
                    label=f"{det.label} {det.confidence * 100:.1f}%",
                    thickness=2,
                )

            # Thanh trạng thái trên cùng
            status_bar = (
                f"FPS:{fps:.1f} | Sharp:{sharpness:.0f} | AF:{cam.last_status} "
                f"| YOLO:{'ON' if detect_enabled else 'OFF'} (ok={len(kept)}, skip={len(skipped)})"
            )
            help_bar = "[f]:AF  [c]:AF-Cont  [x]:Lock-AF  [d]:YOLO  [s]:Save  [q]:Quit"
            cv2.rectangle(display, (0, 0), (dw, 52), (0, 0, 0), -1)
            cv2.putText(
                display, status_bar, (8, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 255), 1
            )
            cv2.putText(
                display, help_bar, (8, 42), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (220, 220, 220), 1
            )

            cv2.imshow(win_name, display)
            key = cv2.waitKey(1) & 0xFF

            if key in (ord("q"), 27):
                break
            elif key == ord("f"):
                print("[CMD] Gửi lệnh Auto-Focus 1 lần (AF)...")
                cam.trigger_autofocus()
            elif key == ord("c"):
                print("[CMD] Bật Auto-Focus liên tục (AFC)...")
                cam.enable_continuous_af()
            elif key == ord("x"):
                print("[CMD] Khóa/tạm dừng Auto-Focus (AFOFF)...")
                cam.pause_af()
            elif key == ord("d"):
                detect_enabled = not detect_enabled
                print(f"[CMD] YOLO detect: {'ON' if detect_enabled else 'OFF'}")
            elif key == ord("s"):
                save_dir.mkdir(parents=True, exist_ok=True)
                stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                raw_path = save_dir / f"esp32_{stamp}_raw.jpg"
                ann_path = save_dir / f"esp32_{stamp}_yolo.jpg"
                cv2.imwrite(str(raw_path), frame)
                cv2.imwrite(str(ann_path), display)
                print(f"[SAVE] Đã lưu: {raw_path.name} và {ann_path.name}")
    finally:
        yolo_stop.set()
        cam.close()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
