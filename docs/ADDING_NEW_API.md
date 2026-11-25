# Thêm một API mới như thế nào?

Ví dụ: tính năng `bags`.

1. Thêm `app/models/bag.py` nếu cần database table.
2. Thêm `app/schemas/bag.py`: `BagCreate`, `BagUpdate`, `BagRead`.
3. Thêm `app/repositories/bag_repository.py` để truy vấn DB.
4. Thêm `app/services/bag_service.py` để xử lý nghiệp vụ + commit/rollback.
5. Thêm `app/dependencies.py` factory `get_bag_service()`.
6. Thêm `app/routers/bags.py` với `router = APIRouter(prefix="/bags", tags=["Bags"])`.
7. Thêm `api_router.include_router(bags.router)` trong `app/routers/router.py`.
8. Nếu schema DB đổi: `python -m alembic revision --autogenerate -m "create bags"`, xem lại code revision, rồi `python -m alembic upgrade head`.
9. Thêm `tests/test_bags.py`, chạy pytest.
10. Mở `/docs` kiểm tra endpoint.

**Lưu ý:** AI trả về `MODEL_NOT_CONFIGURED` có chủ ý. Muốn dự đoán thật phải có tập ảnh nhãn, pipeline model và kiểm định.
