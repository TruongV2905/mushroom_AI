# Việc Cần Làm Tiếp Theo (Mushroom AI)

Tài liệu tổng hợp các bước tiếp theo dựa trên kết quả train `reishi_4stages_v2` và định hướng hạ tầng **FastAPI + MinIO + Queue**.

---

## 1. Dùng ngay Model v2 cho Backend API

Model v2 (`model_weights/reishi_4stages_v2_best.pt`) vượt trội rõ rệt so với v1 khi đánh giá trên cùng tập test v2 (61 ảnh, 68 box):

- **mAP50:** `0.5594` (v1) → **`0.7002`** (v2)
- **mAP50-95:** `0.4233` (v1) → **`0.5262`** (v2)
- **fruiting mAP50:** `0.3094` → **`0.6285`**
- **maturing mAP50:** `0.5460` → **`0.7939`**
- **harvest_ready mAP50:** `0.9916` → **`0.9650`**
- **primordium mAP50:** `0.3907` → **`0.4136`** (điểm yếu cần bổ sung ở mục 2–3)

**Việc cần làm:**
- [ ] Mở file `.env` ở root và trỏ model sang bản v2 (tham khảo `.env.example`):
  ```env
  MODEL_WEIGHTS_PATH=model_weights/reishi_4stages_v2_best.pt
  ```
- [ ] Khởi động lại FastAPI server và test thử endpoint `POST /api/v1/mushrooms/analyze-by-qr` hoặc `scripts/camera_client.py`.

---

## 2. Dọn & Chuẩn Hóa Nhãn Trên Roboflow (Trước Khi Xuất v3)

### 2.1. Sửa lỗi nhãn sót
- [ ] Tìm ảnh `IMG_5923` trên Roboflow và đổi nhãn box bị gán mặc định `object` thành `fruiting` (để bản v3 chỉ còn đúng 4 class: `fruiting`, `harvest_ready`, `maturing`, `primordium`).

### 2.2. Thống nhất quy tắc phân chia 4 giai đoạn
Lọc lần lượt theo từng class `primordium`, `fruiting`, `maturing` trên Roboflow để rà lại các ảnh giáp ranh theo đúng tiêu chí cố định:

| Stage | Tiêu chí nhận diện thống nhất |
|---|---|
| `primordium` | Mới nhú thành **nụ/chồi trắng** ở cổ bịch, **chưa vươn thân nâu** và **chưa xòe tán**. Thống nhất khoanh từng nụ tách rời (tránh lúc gộp, lúc tách). |
| `fruiting` | Đã **vươn thân rõ** (gốc chuyển vàng/nâu) hoặc **mới bắt đầu hé tán nhỏ**, phần đầu/viền trắng còn **rất dày, chiếm tỷ lệ lớn**. |
| `maturing` | **Tán đã xòe rộng rõ rệt** hình quạt/thận, mặt trên nâu đỏ đậm, **viền trắng chỉ còn là 1 đường viền mỏng** ở mép tán. |
| `harvest_ready` | **Hết viền trắng ở mép tán**, toàn bộ tai nấm chuyển màu nâu/nâu sậm (hoặc có lớp bào tử nâu). |

### 2.3. Khoanh đủ mọi cây nấm rõ ràng trong khung hình
- [ ] Với các ảnh chụp dính 2–3 bịch cạnh nhau, **khoanh box cả các cây nấm nhìn rõ ở bịch bên trái/phải** (nếu không khoanh, YOLO sẽ học nhầm cây nấm bên cạnh là `background` và bị tụt điểm Precision).
- *(Lưu ý: Khi chạy thật, `app/ai/qr_locator.py` vẫn tự lọc để chỉ chọn đúng cây nấm thuộc bịch có mã QR.)*

---

## 3. Chụp Bổ Sung Ảnh Cho Bộ Dataset v3

Không cần chụp dàn đều tất cả các giai đoạn nữa (`harvest_ready` đã có 607 box train và đạt `mAP50 = 0.965`). Chỉ tập trung chụp thêm 2 nhóm đang yếu:

- [ ] **Ưu tiên 1 — Chụp thêm `primordium` (+80 đến 120 ảnh gốc trước augment):**
  - Tập test v2 đang bỏ sót `4/10` mẫu `primordium` (`mAP50-95 = 0.2095`).
  - Khi chụp nhớ **chiếu đủ sáng vào cổ bịch nhựa và chụp cận hơn chút** để nụ trắng nhỏ không bị chìm trong vùng tối.
- [ ] **Ưu tiên 2 — Chụp thêm `fruiting` giai đoạn non (+50 đến 80 ảnh gốc):**
  - Tập trung chụp lúc nấm **đang vươn thân trụ lên và mới bắt đầu hé tán nhỏ** (khúc chuyển tiếp giữa `primordium` và `maturing`).
- [ ] **Mẹo khi export v3 trên Roboflow:**
  - Có thể chỉ bật **Auto-Orient + Resize 640x640 (Fit black edges)**, không cần nhân 3x augmentation tĩnh trên Roboflow vì `training/train_detect.py` đã có sẵn augmentation động khi train.

---

## 4. Train & Đánh Giá Lại Khi Có `reishi_4stages_v3`

Giải nén dataset v3 vào `datasets/reishi_4stages_v3/` rồi chạy lần lượt:

```powershell
# 1. Train bản v3 trên GPU
.\.venv\Scripts\python.exe training/train_detect.py --data datasets/reishi_4stages_v3/data.yaml --model yolo11s.pt --epochs 80 --patience 20 --batch 16 --workers 0 --name reishi_4stages_v3

# 2. Đánh giá v3 trên tập test của v3
.\.venv\Scripts\python.exe training/evaluate_detect.py --weights model_weights/reishi_4stages_v3_best.pt --data datasets/reishi_4stages_v3/data.yaml --split test --workers 0 --name eval_reishi_4stages_v3_test
```

- [ ] So sánh `runs/detect/eval_reishi_4stages_v3_test/metrics_summary.json` với bản v2 (`mAP50 = 0.7002`, `primordium mAP50 = 0.4136`).
- [ ] Nếu v3 tốt hơn, cập nhật lại `MODEL_WEIGHTS_PATH` trong `.env`.

---

## 5. Hạ Tầng Backend: MinIO (Docker) + Queue + Chuẩn Hóa API

### 5.1. Chuẩn hóa Envelope `APIResponse` / `PageResponse` (nếu áp dụng cho toàn bộ router)
Các schema theo chuẩn Spring Boot đã được tạo sẵn trong:
- `app/schemas/request/` (`PageRequest`, `MushroomCreate`, `MushroomUpdate`)
- `app/schemas/response/` (`APIResponse`, `ErrorDetails`, `Metadata`, `PageResponse`)
- `app/schemas/enums/` (`MushroomStage`, `SortDirection`)

- [ ] Áp dụng `APIResponse` và `PageResponse` vào `app/routers/mushrooms.py`, `app/routers/analysis.py` và `app/core/exceptions.py` (nếu muốn đồng bộ format trả về cho toàn bộ API), sau đó cập nhật lại `tests/`.

### 5.2. Chốt thiết kế MinIO + Queue (đang dang dở từ `/brainstorm`)
Cần chốt 3 quyết định trước khi chạy `/plan` → `/cook`:
- [ ] **Vị trí Queue:**
  - *Hướng 1:* Camera gửi ảnh → API đẩy vào Queue → Worker chạy AI Detect + upload MinIO bất đồng bộ (API trả `202 Accepted` + `job_id`, client poll kết quả).
  - *Hướng 2:* API chạy AI Detect và trả stage ngay cho camera, chỉ đẩy việc upload ảnh gốc + ảnh annotated lên MinIO vào Queue.
- [ ] **Công nghệ Queue:**
  - Dùng **Redis + Worker container** (chịu tải tốt, có retry) hay tận dụng **PostgreSQL / BackgroundTasks** (gọn nhẹ hơn, ít container).
- [ ] **Cách xem ảnh từ MinIO:**
  - Lưu **object key** (vd: `analyses/{mushroom_id}/{uuid}.jpg`) trong DB thay vì lưu Presigned URL dài (vì cột `original_image_url` / `annotated_image_url` đang giới hạn `String(255)`), rồi chọn trả **Presigned URL** (bucket private) hoặc **Public URL** (mở bucket read-only).
