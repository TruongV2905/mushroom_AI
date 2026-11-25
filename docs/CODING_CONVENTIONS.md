# Quy tắc coding FastAPI

## Naming và formatting

- Module và function dùng `snake_case`, class/Pydantic schema dùng `PascalCase`.
- Constant dùng `UPPER_SNAKE_CASE`.
- Ưu tiên type hints trên function; indentation 4 spaces; line length tối đa 100 ký tự.
- Chạy `python -m ruff check .` và `python -m ruff format .` trước khi commit.

## Quy tắc kiến trúc

1. `routers/`: khai báo HTTP endpoint, request/response, Depends; KHÔNG chứa query SQL.
2. `schemas/`: DTO + validation bằng Pydantic; không dùng model ORM làm request.
3. `services/`: business rules, transaction boundary; không trả `JSONResponse` tại đây.
4. `repositories/`: chỉ persistence access qua SQLAlchemy.
5. `models/`: SQLAlchemy ORM entity, tách biệt với AI model tại `ai/`.
6. `db/`: engine, Session; không tái dùng một Session global qua nhiều request.
7. `core/`: config, security, exception, logging.
8. Mọi thay đổi schema SQL đi kèm Alembic revision.
9. Không hardcode secret; không commit `.env`.
10. Mọi API mới cần test happy path, bad input và lỗi không tìm thấy.

## Async vs sync

Starter cố ý dùng `def` và SQLAlchemy sync. `def` routes được FastAPI chạy trong thread pool.
Đừng thêm `async` mà vẫn gọi blocking DB/AI trực tiếp trên event loop.
CPU-heavy AI cần worker/process hoặc một kiến trúc phù hợp.

## API convention

- Route: `/api/v1/<resources>` (danh từ, số nhiều), dùng HTTP Method đúng ngữ nghĩa.
- 201 cho create, 204 cho delete, 404 khi không tìm thấy, 409 cho duplicate, 422 cho validation.
- Response DTO tách khỏi ORM model. Không trả password/secret.
- Không bắt `Exception` rồi trả 200; không log password hoặc API key.

## Gợi ý quy trình Git

`feat/mushroom-history` -> code + tests -> `ruff check .` -> `pytest` -> PR.
