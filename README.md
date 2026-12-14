# Mushroom AI — FastAPI Starter

Starter backend dựa trên chính cấu trúc `mushroom_AI` của bạn: **Router → Service → Repository**, có Pydantic validation, DB migration, CRUD, upload ảnh minh họa, exception, request logging và tests.

> **Quan trọng:** Endpoint upload ảnh **chưa có mô hình AI**. Trả `MODEL_NOT_CONFIGURED` thay vì bịa dự đoán thu hoạch. Mặc định dùng SQLite để chạy dễ trên Windows; khi cần có thể đổi sang PostgreSQL.

## 1. Cài đặt lần đầu trên Windows (VS Code / PowerShell)

Yêu cầu: Python 3.11+ (khuyên 3.12), `py` launcher, PowerShell và VS Code.

Mở PowerShell tại thư mục có `requirements.txt`, chạy:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
```

Có thể dùng `powershell -ExecutionPolicy Bypass -File .\scripts\setup.ps1` để setup, sau đó `powershell -ExecutionPolicy Bypass -File .\scripts\run.ps1` để chạy. Hai script dùng Python của `.venv`, không cần activate. Không chạy setup script không rõ nguồn gốc.

Truy cập:

- Swagger UI: <http://127.0.0.1:8000/docs>
- OpenAPI JSON: <http://127.0.0.1:8000/openapi.json>
- Liveness: <http://127.0.0.1:8000/api/v1/health>
- Database readiness: <http://127.0.0.1:8000/api/v1/health/ready>

## 2. Cấu trúc

```text
mushroom_AI/
├── app/
│   ├── main.py                 # FastAPI entry point + middleware + exception handler
│   ├── dependencies.py         # Service DI
│   ├── core/                   # Config, API key demo, app exceptions, logging
│   ├── db/                     # SQLAlchemy engine và Session
│   ├── models/                 # ORM entities
│   ├── schemas/                # Pydantic DTOs
│   ├── repositories/           # DB queries
│   ├── services/               # Business rules, transactions
│   ├── routers/                # REST API
│   ├── ai/                     # Kiểm tra ảnh + inference YOLO + QR calibration
│   ├── grpc/                   # gRPC layer: generated/ stubs, client/, server/ (CaptureService -> MinIO)
│   └── utils/                  # Helpers
├── proto/                      # Contract gRPC (.proto)
├── alembic/                    # SQL migration
├── tests/                      # pytest (isolated SQLite)
├── docs/                       # Quy tắc code, kiến trúc & cách thêm API
├── examples/requests.http      # Ví dụ gọi API từ VS Code REST Client
├── scripts/                    # PowerShell setup/run
├── .env.example                # Sample config, không có secret thật
├── requirements.txt
├── pyproject.toml
├── Dockerfile
└── docker-compose.yml          # Tuỳ chọn PostgreSQL trong Docker
```

## 3. Test API

Mở `/docs`, thử theo thứ tự:

1. `GET /api/v1/health` → 200
2. `POST /api/v1/mushrooms` → 201, gửi JSON bên dưới
3. `GET /api/v1/mushrooms` → 200 danh sách có phân trang
4. `GET /api/v1/mushrooms/1` → 200
5. `PATCH /api/v1/mushrooms/1` → 200
6. `POST /api/v1/mushrooms/1/analyze-image` → 200 với dữ liệu ảnh thật nhưng chưa có model
7. `DELETE /api/v1/mushrooms/1` → 204

JSON tạo mẫu:

```json
{
  "code": "LC-001",
  "name": "Nam linh chi do",
  "stage": "UNKNOWN",
  "description": "Phoi nam dau tien"
}
```

JSON PATCH:

```json
{"stage": "FRUITING", "description": "Dang phat trien qua the"}
```

**Upload ảnh:** trong Swagger UI chọn `AI Demo` → endpoint upload → `Try it out` → ảnh `.png`/`.jpg`. Đây là pipeline kiểm tra ảnh, **không nhận diện hay dự đoán thực sự**.

## 4. Chạy tests và lint

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format .
```

## 5. Dùng PostgreSQL thay SQLite

Có hai cách:

**A. PostgreSQL đã cài trên máy:** tạo DB `mushroom_db` rồi sửa `.env`:

```env
DATABASE_URL=postgresql+psycopg://postgres:your_password@localhost:5432/mushroom_db
```

Sau đó chạy `python -m alembic upgrade head`, rồi khởi động API.

**B. Docker Compose:** cần Docker Desktop, chạy tại thư mục gốc:

```powershell
docker compose up --build
```

Compose tự chạy Alembic migration trong container, DB PostgreSQL chỉ có cổng nội bộ; API tại `localhost:8000`. Credentials Compose chỉ dành cho môi trường phát triển.

> Đừng chạy đồng thời server local và Docker trên cùng port 8000. Không commit mật khẩu thật hoặc dùng cấu hình Compose ví dụ cho production.

## 6. Alembic migration

Sau khi chỉnh ORM model, tạo revision mới (kiểm tra nội dung trước khi chạy):

```powershell
.\.venv\Scripts\python.exe -m alembic revision --autogenerate -m "add field"
.\.venv\Scripts\python.exe -m alembic upgrade head
```

Không dùng `Base.metadata.create_all()` trong production; tests dùng nó riêng để khởi tạo SQLite tạm.

## 7. API key bảo vệ thao tác ghi (demo)

Nếu `.env` có `API_KEY=some-long-random-secret`, các POST/PATCH/DELETE cần header `X-API-Key: some-long-random-secret`. Nếu API_KEY trống, write endpoints không yêu cầu xác thực (chỉ phù hợp học trên localhost). **API key không thay thế OAuth2/JWT, user authentication, RBAC, HTTPS hoặc rate limiting.**

## 8. Tạo API mới

Đọc `docs/ADDING_NEW_API.md`, `docs/CODING_CONVENTIONS.md` và tham khảo `mushrooms.py` trong routers/services/repositories/schemas.

## 9. Những gì starter chưa triển khai

- AI nhận diện QR, phân đoạn nấm và dự đoán thời gian thu hoạch (cần dataset + model đã được kiểm định).
- JWT/OAuth2/RBAC và phân quyền người dùng.
- Async database, Celery/Redis worker, object storage, metrics production.
- Quản lý upload lưu lâu dài (endpoint hiện chỉ đọc ảnh trong bộ nhớ rồi hủy).

Tách riêng các mục này để bộ khung **thực sự chạy được trước khi thêm AI**.
