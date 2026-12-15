# Quy Trình CaptureService (YOLO Detect + Quét 4 Vị Trí Ngắn Nhất ONVIF PTZ + MinIO)

Tài liệu này mô tả quy trình phối hợp giữa `mushroom_script` (điều khiển khung XY) và `CaptureService` (gRPC server trong `mushroom_AI`) với **YOLO detect nấm**, **lọc ROI + kích thước box**, **điều khiển camera Tapo C222 theo 4 vị trí cố định (`1..4`) không dùng timeout**, và **đẩy ảnh (có vẽ bounding box) lên MinIO**.

---

## 1. Tổng Quan Luồng Hoạt Động

Camera có **4 vị trí góc nghiêng dọc** từ thấp nhất lên cao nhất: **`1` (điểm reset), `2`, `3`, `4`**. **Không dùng cơ chế timeout** — tại mỗi điểm dừng (waypoint) trên khung XY:

1. **`mushroom_script`** di chuyển khung XY tới tọa độ tiếp theo, chờ khung dừng hẳn (`wait_until_idle`) và ổn định (`settle_seconds`).
2. **`mushroom_script`** gọi gRPC `CaptureAndUpload(scan_id, step_index, row, col, bucket, object_key)` sang `CaptureService` của `mushroom_AI`.
3. **Reset ở đầu phiên quét (`step_index == 1`):**
   - `CaptureService` đưa camera về **vị trí `1`** (điểm reset thấp nhất) trước khi quét.
   - Từ `step_index >= 2` trở đi: **giữ nguyên vị trí đang đứng** từ điểm trước để tối ưu tốc độ.
4. **Tính đường đi ngắn nhất thăm đủ cả 4 vị trí `{1, 2, 3, 4}`** từ vị trí hiện tại `pos`:
   - `pos = 1` → **`[1, 2, 3, 4]`** *(3 bước lên)*
   - `pos = 2` → **`[2, 1, 3, 4]`** *(xuống `1`, rồi lên `3, 4` — ngắn hơn đi lên trước)*
   - `pos = 3` → **`[3, 4, 2, 1]`** *(lên `4`, rồi xuống `2, 1` — ngắn hơn đi xuống trước)*
   - `pos = 4` → **`[4, 3, 2, 1]`** *(3 bước xuống)*
5. **Duyệt lần lượt từng vị trí trong danh sách:**
   - Nếu cần di chuyển sang vị trí mới: gửi lệnh ONVIF PTZ (`GotoPreset` hoặc `ContinuousMove`), chờ `CAPTURE_PTZ_SETTLE_SECONDS` (mặc định `0.55s`) để hình RTSP nét và cập nhật frame mới.
   - Lấy frame mới nhất và chạy **YOLO** (`YoloFrameDetector`), lọc theo `MODEL_CONF_THRESHOLD`, `CAPTURE_MIN_BOX_SIZE_PX`, và vùng `ROI`.
   - **Nếu phát hiện nấm (`detection_count > 0`):**
     - **Dừng ngay tại vị trí hiện tại** (giữ nguyên `current_pos` cho điểm sau).
     - Vẽ bounding box + nhãn + độ tin cậy (%) (và khung `ROI` nếu bật), đẩy lên **MinIO**.
     - Trả về `mushroom_script`: `success=True`, `mushroom_detected=True`, `detection_count=N`.
   - **Nếu đã đi hết đủ 4 vị trí mà vẫn không thấy nấm:**
     - Đẩy tấm ảnh cuối cùng (có khung `ROI` nếu bật) lên **MinIO**.
     - Trả về `mushroom_script`: `success=True`, `mushroom_detected=False`, `detection_count=0`.
6. **`mushroom_script`** nhận phản hồi và **đi tiếp ngay sang tọa độ tiếp theo** (chỉ retry khi có lỗi kỹ thuật như mất RTSP/MinIO/gRPC trả `success=False`).

---

## 2. Sơ Đồ Quy Trình

```mermaid
flowchart TD
    A["mushroom_script: Di chuyển khung XY đến tọa độ tiếp theo"] --> B["Gọi gRPC CaptureAndUpload(step_index, row, col)"]
    B --> C{"step_index == 1\nhoặc chưa init?"}
    C -- "Có" --> D["Reset camera về vị trí 1\n+ chờ CAPTURE_PTZ_SETTLE_SECONDS"]
    C -- "Không" --> E["Giữ nguyên current_pos từ bước trước"]
    D --> F["Tính đường đi ngắn nhất đủ 4 vị trí\n1:[1,2,3,4] | 2:[2,1,3,4] | 3:[3,4,2,1] | 4:[4,3,2,1]"]
    E --> F
    F --> G["Di chuyển tới vị trí tiếp theo (nếu khác current_pos)\n+ chờ settle"]
    G --> H["Lấy frame RTSP + chạy YOLO + lọc ROI/size"]
    H --> I{"Detect được nấm?\n(count > 0)"}
    I -- "Có" --> J["Dừng ngay tại current_pos\nVẽ bounding box + Upload MinIO"]
    J --> K["Trả gRPC: success=True,\nmushroom_detected=True"]
    I -- "Không" --> L{"Đã quét đủ\n4 vị trí chưa?"}
    L -- "Chưa" --> G
    L -- "Đủ 4 vị trí" --> M["Upload tấm ảnh cuối cùng lên MinIO"]
    M --> N["Trả gRPC: success=True,\nmushroom_detected=False"]
    K --> O["mushroom_script ghi manifest & chạy ngay sang tọa độ sau"]
    N --> O
```

---

## 3. Hai Chế Độ ONVIF PTZ (`CAPTURE_PTZ_MODE`)

| Chế độ | Giá trị `.env` | Cơ chế hoạt động | Khi nào nên dùng |
|---|---|---|---|
| **ONVIF Preset** *(Khuyên dùng)* | `CAPTURE_PTZ_MODE=preset` | Gọi ONVIF `GotoPreset` nhảy thẳng tới 4 góc đã lưu trên app Tapo (`1, 2, 3, 4`). Chính xác 100%, không trôi góc, nhảy thẳng `1 → 3` hoặc `4 → 2`. *(Tự fallback sang `continuous` nếu camera chưa có Preset.)* | **Mặc định** — chỉ cần mở app Tapo lưu 4 điểm *Mark Position* từ thấp đến cao. |
| **ContinuousMove** *(Dự phòng)* | `CAPTURE_PTZ_MODE=continuous` | Reset bằng cách cúi xuống `CAPTURE_PTZ_RESET_DOWN_DURATION_SECONDS` giây về vị trí `1`, sau đó đếm bước lên/xuống theo `CAPTURE_PTZ_MOVE_DURATION_SECONDS × |delta|`. | Dùng tạm khi chưa kịp cài 4 Preset trên app Tapo. |

### Kiểm tra nhanh danh sách Preset trên Tapo C222
```powershell
cd d:\CapStone\src_code\mushroom_AI
.\.venv\Scripts\python.exe -c "from app.grpc.server.config import get_capture_settings; from app.grpc.server.ptz import OnvifTiltController; cfg = get_capture_settings(); h, u, p = cfg.resolved_ptz_credentials; print(OnvifTiltController(h, cfg.capture_ptz_port, u, p).get_presets())"
```
*(Nếu cần chỉ định thứ tự token từ thấp đến cao khác với mặc định, điền vào `CAPTURE_PTZ_PRESET_TOKENS=1,2,3,4` trong `.env`.)*

---

## 4. Cấu Hình Trong `.env` (`mushroom_AI/.env`)

| Biến môi trường | Mặc định | Ý nghĩa |
|---|---|---|
| `CAPTURE_GRPC_HOST` / `PORT` | `0.0.0.0` / `50051` | Địa chỉ & cổng gRPC server |
| `CAPTURE_LOG_FILE` | `logs/capture_service.log` | File log xoay vòng của `CaptureService` |
| `CAPTURE_CAMERA_SOURCE` | `rtsp://...` | Link RTSP Tapo C222 (hoặc `"0"` cho webcam USB) |
| `CAPTURE_YOLO_ENABLED` | `true` | Bật/tắt bước kiểm tra YOLO trong `CaptureService` |
| `MODEL_WEIGHTS_PATH` | `model_weights/reishi_4stages_v3_best.pt` | Đường dẫn file weights YOLO |
| `MODEL_CONF_THRESHOLD` | `0.55` | Ngưỡng confidence tối thiểu |
| `CAPTURE_EDGE_MARGIN_PX` | `0` | Bỏ qua box chạm mép ảnh trong khoảng `N` px (`0` = tắt) |
| `CAPTURE_MIN_BOX_SIZE_PX` | `50` | Bỏ qua box quá nhỏ (lọc lỗ sắt/ốc vít dưới `50×50 px`) |
| `CAPTURE_ROI_X_MIN` / `MAX` | `0.20` / `0.80` | Vùng mục tiêu ngang (bỏ cột kế bên) |
| `CAPTURE_ROI_Y_MIN` / `MAX` | `0.05` / `0.68` | Vùng mục tiêu dọc (bỏ nấm tầng dưới) |
| `CAPTURE_DRAW_BBOX` / `ROI` | `true` / `true` | Vẽ bounding box xanh lá & khung `ROI` xanh dương lên ảnh MinIO |
| `CAPTURE_PTZ_ENABLED` | `true` | Bật/tắt điều khiển PTZ qua ONVIF |
| `CAPTURE_PTZ_MODE` | `preset` | `"preset"` (ONVIF `GotoPreset`) hoặc `"continuous"` (đếm bước `ContinuousMove`) |
| `CAPTURE_PTZ_POSITIONS` | `4` | Số vị trí góc camera (`1..4`) |
| `CAPTURE_PTZ_PRESET_TOKENS` | *(trống)* | Danh sách token Preset từ thấp→cao (để trống sẽ tự lấy qua `GetPresets`) |
| `CAPTURE_PTZ_PORT` | `2020` | Cổng ONVIF mặc định của Tapo C222 |
| `CAPTURE_PTZ_TILT_SPEED` | `0.8` | Tốc độ nghiêng cho chế độ `continuous` |
| `CAPTURE_PTZ_MOVE_DURATION_SECONDS` | `0.35` | Thời gian 1 bước cho chế độ `continuous` |
| `CAPTURE_PTZ_RESET_DOWN_DURATION_SECONDS` | `1.6` | Thời gian cúi hết về vị trí `1` khi reset ở chế độ `continuous` |
| `CAPTURE_PTZ_SETTLE_SECONDS` | `0.55` | Thời gian chờ khung hình RTSP ổn định sau khi xoay |
| `MINIO_ENDPOINT` / `BUCKET` | `localhost:9000` / `mushroom-images` | Địa chỉ & bucket MinIO |

---

## 5. Cấu Trúc Code Liên Quan

- **gRPC Proto:** `proto/capture.proto` (cả `mushroom_AI` và `mushroom_script`).
- **ONVIF PTZ (Preset + ContinuousMove):** `app/grpc/server/ptz.py` (`CameraTiltController`, `OnvifTiltController`).
- **YOLO Detector + ROI + vẽ BBox:** `app/grpc/server/detector.py` (`YoloFrameDetector`, `RoiBox`, `filter_detections`, `draw_detections_on_bgr`).
- **Thuật toán 4 vị trí đường ngắn nhất:** `app/grpc/server/service.py` (`build_shortest_visit_order`, `CaptureServiceServicer._capture_with_yolo_and_positions`).
- **Khởi chạy server & cấu hình:** `app/grpc/server/server.py`, `app/grpc/server/config.py`.
- **Phía `mushroom_script`:** `app/grpc/client/capture_client.py`, `app/grpc/generated/`, `app/models/scan.py`, `app/schemas/scan.py`, `app/services/scan_service.py`.

---

## 6. Cách Chạy & Kiểm Tra

### Chạy toàn bộ bằng Docker (tại `d:\CapStone\src_code\`)
```powershell
docker compose up -d --build
```

### Hoặc chạy Hybrid trực tiếp bằng PowerShell
1. **Terminal 1 (`mushroom_AI` — MinIO + PostgreSQL + gRPC `CaptureService`):**
   ```powershell
   cd d:\CapStone\src_code\mushroom_AI
   docker compose up -d minio db
   .\.venv\Scripts\python.exe -m app.grpc.server
   ```
2. **Terminal 2 (`mushroom_script` — FastAPI API `:8001`):**
   ```powershell
   cd d:\CapStone\src_code\mushroom_script
   d:\CapStone\src_code\mushroom_AI\.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8001
   ```
3. **Gọi API chạy kịch bản (hoặc gắn vào Cron Job):**
   ```powershell
   Invoke-RestMethod -Method Post -Uri "http://localhost:8001/api/v1/scans/start" -ContentType "application/json" -Body "{}"
   ```
4. **Chạy kiểm thử tự động:**
   ```powershell
   cd d:\CapStone\src_code\mushroom_AI
   .\.venv\Scripts\python.exe -m pytest tests/test_capture_service.py -v
   ```
