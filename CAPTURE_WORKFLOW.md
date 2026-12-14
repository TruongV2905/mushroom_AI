# Quy Trình CaptureService (YOLO Detect + Điều Khiển Camera ONVIF PTZ + MinIO)

Tài liệu này mô tả quy trình phối hợp giữa `mushroom_script` (điều khiển khung XY) và `CaptureService` (gRPC server trong `mushroom_AI`) khi tích hợp **YOLO detect nấm**, **điều khiển nghiêng camera lên/xuống qua ONVIF (Tapo C222)**, **timeout cấu hình được trong `.env`**, và **đẩy ảnh lên MinIO**.

---

## 1. Tổng Quan Luồng Hoạt Động

Tại mỗi điểm dừng (waypoint) trên khung XY:

1. **`mushroom_script`** di chuyển khung XY tới tọa độ tiếp theo, chờ khung dừng hẳn (`wait_until_idle`) và ổn định camera (`settle_seconds`).
2. **`mushroom_script`** gọi gRPC `CaptureAndUpload(scan_id, step_index, row, col, bucket, object_key)` sang `CaptureService` của `mushroom_AI`.
3. **`CaptureService`** bắt đầu bộ đếm thời gian với hạn mức `CAPTURE_DETECT_TIMEOUT_SECONDS` (mặc định **`4.0` giây**, chỉnh được trong `.env`):
   - **Bước 3.1:** Lấy frame mới nhất từ stream camera RTSP (`RtspOpenCVCamera`).
   - **Bước 3.2:** Chạy model **YOLO** (`YoloFrameDetector`, chỉ detect sự hiện diện của nấm, không chạy QR/DB) để đếm số nấm trong khung hình.
   - **Bước 3.3 – Nếu YOLO phát hiện có nấm (`detection_count > 0`, bỏ qua các box bị cắt ở mép khung hình nếu `CAPTURE_EDGE_MARGIN_PX > 0`):**
     - Dừng tìm ngay lập tức.
     - Nếu `CAPTURE_DRAW_BBOX=true`, vẽ bounding box + nhãn + độ tin cậy (%) lên ảnh.
     - Đẩy ảnh đã vẽ bounding box lên **MinIO**.
     - Trả kết quả về `mushroom_script`: `success=True`, `mushroom_detected=True`, `detection_count=N`, `timed_out=False`.
   - **Bước 3.4 – Nếu chưa thấy nấm và chưa hết timeout:**
     - Gửi lệnh **ONVIF PTZ (`ContinuousMove` + `Stop`)** nghiêng camera Tapo C222 cả lên lẫn xuống trong cùng 4s theo chu kỳ `("up", "up", "down", "down", "down", "down")` (chỉnh được qua `CAPTURE_PTZ_TILT_PATTERN`).
     - Chờ `CAPTURE_PTZ_SETTLE_SECONDS` (mặc định `0.30s`) để camera dừng rung và stream RTSP cập nhật frame mới.
     - Quay lại Bước 3.1.
   - **Bước 3.5 – Nếu hết timeout (mặc định `4s`) vẫn không phát hiện nấm:**
     - **Vẫn đẩy tấm ảnh cuối cùng** lên **MinIO**.
     - Trả kết quả về `mushroom_script`: `success=True`, `mushroom_detected=False`, `detection_count=0`, `timed_out=True`.
4. **`mushroom_script`** nhận phản hồi và **đi tiếp ngay sang đoạn (waypoint) tiếp theo** (không kích hoạt retry lặp lại 4s vì `success=True`; thông tin `mushroom_detected`, `detection_count`, `timed_out` được lưu lại trong manifest và log).
   - *Lưu ý:* Chỉ khi xảy ra lỗi kỹ thuật thực sự (mất kết nối RTSP, lỗi MinIO, lỗi mạng gRPC) thì `CaptureService` mới trả `success=False` để `mushroom_script` áp dụng cơ chế retry / `on_capture_error`.

---

## 2. Sơ Đồ Quy Trình

```mermaid
flowchart TD
    A["mushroom_script: Di chuyển khung XY đến điểm dừng"] --> B["Gọi gRPC CaptureAndUpload sang mushroom_AI"]
    B --> C["CaptureService: Bắt đầu đếm timeout (mặc định 4s)"]
    C --> D["Lấy frame mới nhất từ Camera (RTSP/OpenCV)"]
    D --> E["Chạy YOLO detect nấm (chỉ kiểm tra có nấm)"]
    E --> F{"Phát hiện nấm?\n(count > 0)"}
    F -- "Có" --> G["Upload ảnh detect được lên MinIO"]
    G --> H["Trả gRPC: success=True,\nmushroom_detected=True, timed_out=False"]
    F -- "Không" --> I{"Hết timeout?\n(CAPTURE_DETECT_TIMEOUT_SECONDS)"}
    I -- "Chưa" --> J["Điều khiển ONVIF PTZ nghiêng camera (lên/xuống)"]
    J --> K["Chờ ổn định frame (CAPTURE_PTZ_SETTLE_SECONDS)"]
    K --> D
    I -- "Hết timeout" --> L["Upload tấm ảnh cuối cùng lên MinIO"]
    L --> M["Trả gRPC: success=True,\nmushroom_detected=False, timed_out=True"]
    H --> N["mushroom_script ghi manifest & chạy ngay sang đoạn tiếp theo"]
    M --> N
```

---

## 3. Cấu Hình Trong `.env` (`mushroom_AI/.env`)

| Biến môi trường | Mặc định | Ý nghĩa |
|---|---|---|
| `CAPTURE_GRPC_HOST` | `0.0.0.0` | Địa chỉ bind gRPC server |
| `CAPTURE_GRPC_PORT` | `50051` | Cổng gRPC server |
| `CAPTURE_CAMERA_SOURCE` | `rtsp://...` | Link RTSP Tapo C222 (hoặc `"0"` nếu dùng webcam USB) |
| `CAPTURE_YOLO_ENABLED` | `true` | Bật/tắt bước kiểm tra YOLO trong `CaptureService` |
| `MODEL_WEIGHTS_PATH` | `model_weights/reishi_4stages_v3_best.pt` | Đường dẫn file weights YOLO |
| `MODEL_CONF_THRESHOLD` | `0.55` | Ngưỡng confidence tối thiểu để tính là phát hiện nấm |
| `MODEL_DEVICE` | `auto` | Thiết bị chạy YOLO (`auto`, `cpu`, `0`, ...) |
| `CAPTURE_EDGE_MARGIN_PX` | `15` | Bỏ qua box bị cắt sát mép ảnh trong khoảng `N` pixel (`0` = tắt) |
| `CAPTURE_MIN_BOX_SIZE_PX` | `50` | Bỏ qua box quá nhỏ (lọc lỗ sắt/ốc vít dưới `50×50 px`) |
| `CAPTURE_ROI_X_MIN` / `MAX` | `0.20` / `0.80` | Vùng mục tiêu theo chiều ngang (bỏ nấm cột kế bên) |
| `CAPTURE_ROI_Y_MIN` / `MAX` | `0.05` / `0.68` | Vùng mục tiêu theo chiều dọc (bỏ nấm tầng dưới) |
| `CAPTURE_DRAW_BBOX` | `true` | Vẽ bounding box + label + confidence lên ảnh đẩy MinIO khi detect được |
| `CAPTURE_DRAW_ROI` | `true` | Vẽ khung xanh `ROI` lên ảnh MinIO để dễ căn chỉnh vùng quét trong `.env` |
| `CAPTURE_DETECT_TIMEOUT_SECONDS` | `4.0` | **Thời gian tối đa (giây)** tìm nấm trước khi upload ảnh cuối và trả kết quả |
| `CAPTURE_DETECT_POLL_INTERVAL_SECONDS` | `0.15` | Khoảng nghỉ giữa các lần check YOLO nếu PTZ tắt |
| `CAPTURE_PTZ_ENABLED` | `true` | Bật/tắt điều khiển nghiêng camera lên/xuống qua ONVIF |
| `CAPTURE_PTZ_HOST` | *(trống)* | IP camera ONVIF (để trống sẽ **tự lấy từ `CAPTURE_CAMERA_SOURCE`**) |
| `CAPTURE_PTZ_PORT` | `2020` | Cổng ONVIF mặc định của Tapo C222 |
| `CAPTURE_PTZ_USERNAME` | *(trống)* | Tài khoản ONVIF (để trống sẽ **tự lấy từ `CAPTURE_CAMERA_SOURCE`**) |
| `CAPTURE_PTZ_PASSWORD` | *(trống)* | Mật khẩu ONVIF (để trống sẽ **tự lấy từ `CAPTURE_CAMERA_SOURCE`**) |
| `CAPTURE_PTZ_PROFILE_TOKEN` | *(trống)* | ONVIF profile token (để trống sẽ tự gọi `GetProfiles`, fallback `profile_1`) |
| `CAPTURE_PTZ_TILT_SPEED` | `0.8` | Tốc độ nghiêng dọc (`0.05` – `1.0`) |
| `CAPTURE_PTZ_MOVE_DURATION_SECONDS` | `0.35` | Thời gian mỗi lần nhích motor lên/xuống (giây) |
| `CAPTURE_PTZ_SETTLE_SECONDS` | `0.30` | Thời gian chờ khung hình ổn định sau khi nghiêng (giây) |
| `CAPTURE_PTZ_TILT_PATTERN` | `up,up,down,down,down,down` | Thứ tự hướng nghiêng (quét lên 2 nấc + xuống 4 nấc trong cùng 4s) |
| `MINIO_ENDPOINT` | `localhost:9000` | Địa chỉ MinIO server |
| `MINIO_BUCKET` | `mushroom-images` | Bucket lưu ảnh trên MinIO |

---

## 4. Cấu Trúc Code Liên Quan

- **gRPC Proto:** `proto/capture.proto` (cả `mushroom_AI` và `mushroom_script`) — bổ sung các trường `mushroom_detected`, `detection_count`, `timed_out` trong `CaptureResponse`.
- **Điều khiển PTZ ONVIF:** `app/grpc/server/ptz.py` — tách interface trừu tượng `CameraTiltController` và hiện thực `OnvifTiltController` (pure-Python SOAP WS-Security cho Tapo C222, không cần cài thêm thư viện ngoài; sau này dễ thay bằng ESP32/servo).
- **YOLO Detector rút gọn:** `app/grpc/server/detector.py` — `YoloFrameDetector` tái sử dụng `MushroomDetector.detect_raw` để chỉ kiểm tra có nấm.
- **Vòng lặp Capture + YOLO + Tilt + Timeout:** `app/grpc/server/service.py` (`CaptureServiceServicer._capture_with_yolo_and_tilt`).
- **Khởi chạy server:** `app/grpc/server/server.py` và `app/grpc/server/config.py`.
- **Phía `mushroom_script`:** `app/grpc/client/capture_client.py`, `app/grpc/generated/`, `app/models/scan.py`, `app/schemas/scan.py`, `app/services/scan_service.py`.

---

## 5. Cách Chạy & Kiểm Tra (Mô Hình Hybrid Chuẩn)

1. **Khởi động toàn bộ hệ thống bằng 1 lệnh (tại `d:\CapStone\src_code\`):**
   ```powershell
   .\start_hybrid.ps1
   ```
   Lệnh này tự bật Docker `minio` + `db` và mở 3 service API/gRPC (`:50051`, `:8000`, `:8001`). Log của `CaptureService` được in ra terminal **và tự lưu vào `mushroom_AI/logs/capture_service.log`**.
2. **Kiểm tra sức khỏe toàn bộ stack:**
   ```powershell
   .\check_hybrid.ps1
   ```
3. **Kích hoạt kịch bản quét qua API (hoặc gắn vào Cron Job sau này):**
   ```powershell
   Invoke-RestMethod -Method Post -Uri "http://localhost:8001/api/v1/scans/start" -ContentType "application/json" -Body "{}"
   ```
   Hoặc mở Swagger UI tại `http://localhost:8001/docs`.
4. **Dừng toàn bộ hệ thống:**
   ```powershell
   .\stop_hybrid.ps1              # Dừng các service Python
   .\stop_hybrid.ps1 -StopDocker  # Dừng cả MinIO + PostgreSQL trên Docker
   ```
5. **Chạy kiểm thử tự động:**
   ```powershell
   pytest tests/test_capture_service.py -v
   ```
6. **Lưu ý khi dùng Tapo C222 thật:**
   - Đảm bảo đã bật **Camera Account** trong app Tapo (dùng chung username/password với link RTSP trong `CAPTURE_CAMERA_SOURCE`).
   - Tapo C222 mở ONVIF ở cổng **`2020`** theo mặc định; nếu muốn chỉnh thời gian chờ tìm nấm, chỉ cần sửa `CAPTURE_DETECT_TIMEOUT_SECONDS` trong `.env` và khởi động lại `CaptureService`.
