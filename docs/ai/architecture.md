# Mushroom AI — Architecture

Tài liệu mô tả kiến trúc hiện tại của dự án `mushroom_AI` gồm FastAPI Backend, AI Pipeline (YOLO + QR calibration), và dịch vụ chụp ảnh gRPC (`app/grpc/`).

## 1. Tổng quan thành phần

```mermaid
flowchart LR
    Client["Client / Frontend / Robot"] -->|HTTP REST| API["FastAPI API (app/)"]
    Client -->|gRPC :50051| GRPC["CaptureService (app/grpc/server)"]
    API --> DB[("PostgreSQL (:5432)")]
    API --> MinIO[("MinIO (:9000)")]
    API --> AI["AI Pipeline (app/ai/)"]
    GRPC --> Camera["Camera RTSP / OpenCV"]
    GRPC --> MinIO
    API -.->|"client/ (dự kiến)"| GRPC
```

## 2. Cấu trúc thư mục

```text
mushroom_AI/
├── app/
│   ├── main.py                 # FastAPI entry point, middleware, mount /uploads
│   ├── dependencies.py         # Dependency Injection cho service / detector
│   ├── core/                   # Config, API key demo, exceptions, logging
│   ├── db/                     # SQLAlchemy engine, Base, Session
│   ├── models/                 # ORM entities (Mushroom, AnalysisRecord)
│   ├── schemas/                # Pydantic DTOs (request / response / enums)
│   ├── repositories/           # Truy vấn DB qua SQLAlchemy
│   ├── services/               # Nghiệp vụ & transaction boundary
│   ├── routers/                # REST API endpoints (/api/v1/...)
│   ├── ai/                     # Preprocessing, QR locator, YOLO inference, visualizer
│   ├── grpc/                   # Toàn bộ thành phần gRPC của dự án
│   │   ├── __init__.py
│   │   ├── generated/          # Mã sinh tự động từ proto/capture.proto (dùng chung cho client & server)
│   │   │   ├── capture_pb2.py
│   │   │   └── capture_pb2_grpc.py
│   │   ├── client/             # gRPC client wrapper (dùng khi backend gọi CaptureService)
│   │   │   ├── __init__.py
│   │   │   └── capture_client.py
│   │   └── server/             # Standalone CaptureService gRPC server
│   │       ├── __init__.py
│   │       ├── __main__.py     # Entry point: python -m app.grpc.server
│   │       ├── config.py       # Cấu hình camera RTSP & MinIO (env / .env)
│   │       ├── camera.py       # RtspOpenCVCamera & DryRunCaptureCamera
│   │       ├── storage.py      # MinioObjectStorage & InMemoryObjectStorage
│   │       ├── service.py      # CaptureServiceServicer (CaptureAndUpload, HealthCheck)
│   │       ├── server.py       # Khởi tạo gRPC server & signal shutdown
│   │       ├── Dockerfile      # Image riêng nhẹ cho capture-service
│   │       └── requirements.txt
│   └── utils/                  # Tiện ích phân trang, helper chung
├── proto/
│   └── capture.proto           # Contract gRPC (mushroom.capture.v1.CaptureService)
├── alembic/                    # Database migrations
├── training/                   # Script train & evaluate YOLO
├── model_weights/              # Weights & metadata model
├── tests/                      # Unit/integration tests (pytest)
├── docs/                       # Quy tắc coding & tài liệu kiến trúc
└── docker-compose.yml          # api + capture-service + minio + postgres
```

## 3. Phân lớp & nguyên tắc phụ thuộc

### 3.1. FastAPI Backend (`app/`)
- **Luồng chuẩn:** `routers/` → `services/` → `repositories/` → `db/` + `models/`.
- `routers/` chỉ nhận/trả HTTP DTO (`schemas/`), gọi `services/` qua `Depends`; không chứa SQL query.
- `services/` xử lý nghiệp vụ và commit transaction.
- `ai/` độc lập với HTTP/ORM; được gọi từ `AnalysisService`.

### 3.2. gRPC Layer (`app/grpc/`)
Tách thành 3 thư mục theo đúng chuẩn gRPC Python:
- **`app/grpc/generated/`**: mã nguồn **sinh tự động** từ `proto/capture.proto` bằng `grpc_tools.protoc` (`ruff` exclude thư mục này, **không sửa tay**). Gồm:
  - `capture_pb2.py`: định nghĩa message (`CaptureRequest`, `CaptureResponse`, `HealthCheckRequest`, `HealthCheckResponse`).
  - `capture_pb2_grpc.py`: sinh cả **client stub** (`CaptureServiceStub`) và **server interface** (`CaptureServiceServicer`, `add_CaptureServiceServicer_to_server`).
  - Vì dùng chung cho cả `client/` và `server/` nên đặt tách ở `generated/` để không nhân đôi code.
- **`app/grpc/client/`**: code **gọi** gRPC (`CaptureServiceClient` bọc `CaptureServiceStub`) dùng khi `app/services/` cần gọi `CaptureService`.
- **`app/grpc/server/`**: code **nhận & xử lý** gRPC (`CaptureServiceServicer`), chạy riêng bằng lệnh:
  ```powershell
  python -m app.grpc.server
  ```
  - Đóng gói container riêng qua `app/grpc/server/Dockerfile` để **không** kéo phụ thuộc nặng của FastAPI/AI vào container camera.
  - Không import `app.routers`, `app.db` hay `app.models` vào `app/grpc/server/` để giữ ranh giới service sạch sẽ.

## 4. Lưu trữ dữ liệu & ảnh hiện tại

- **Database:** PostgreSQL (`DATABASE_URL=postgresql+psycopg://...`). Tests (`tests/conftest.py`) vẫn dùng SQLite in-memory cô lập để chạy nhanh.

| Thành phần | Nơi lưu ảnh | Ghi chú |
|---|---|---|
| `app/services/analysis_service.py` | **MinIO** (bucket mặc định `mushroom-images`) | Dùng `app/core/storage.py` (`MinioStorage`), upload trực tiếp ảnh gốc và ảnh annotated dưới key `analyses/mushroom_{id}/{timestamp}_{uid}_original.{ext}` và `_annotated.jpg`. |
| `app/grpc/server` (`CaptureAndUpload`) | **MinIO** (bucket mặc định `mushroom-images`) | Object key mặc định: `{scan_id}/step{step_index:02d}_r{row}_c{col}.jpg`. Khi `CAPTURE_DRY_RUN=true` dùng `InMemoryObjectStorage`. |

## 5. Sinh lại Protobuf stubs

Khi sửa `proto/capture.proto`, biên dịch lại vào `app/grpc/generated/`:

```powershell
python -m grpc_tools.protoc -Iproto --python_out=app/grpc/generated --grpc_python_out=app/grpc/generated proto/capture.proto
```

Sau đó đổi dòng import tuyệt đối trong `app/grpc/generated/capture_pb2_grpc.py` từ `import capture_pb2 as capture__pb2` sang `from . import capture_pb2 as capture__pb2`.
