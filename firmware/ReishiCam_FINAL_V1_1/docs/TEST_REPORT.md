# Báo cáo đánh giá và sửa lỗi — Final 1.0.0

## Đầu vào
- Code Arduino và ESP-IDF mẫu trong `代码例程资料.zip`, model S014-TF.
- Code custom `firmware.zip` / `esp32_ov5640_usb_af/src/main.cpp`.
- AF blob và giấy phép có sẵn trong thư viện của file firmware.zip.

Đã giữ pinout của main.cpp (trùng sơ đồ Arduino S014-TF): RESET 5, XCLK 15, SCCB 22/23, D0..D7 2/14/35/12/27/33/34/39, VSYNC 18, HREF 36, PCLK 26. Không lấy cấu hình AI-Thinker/WROVER trong file .ino khác.

## Vòng 1 — rà soát nguồn và cải tiến

| Phát hiện | Sửa đổi |
|---|---|
| Code gốc không triển khai AF; custom có AF nhưng thư viện dùng uint8_t để giữ mã trả về và so sánh <0, bỏ sót lỗi âm | AF driver riêng giữ mã trả về có dấu; kiểm tra từng lần ghi/đọc; timeout; sử dụng blob có sẵn |
| Custom cấp buffer tối đa HD, chưa thể coi thay đổi enum frame_size là hỗ trợ 5 MP an toàn | Mode preview VGA 2 buffer và mode still QSXGA/UXGA/HD 1 buffer, reinit camera ở mỗi lần đổi kích thước |
| Các đường stream/capture/control có thể truy cập camera đồng thời | Mutex và RAII cho mỗi frame; mode still ngắt stream; HTTP API riêng khỏi stream |
| JPEG marker và decoder downsample không đảm bảo ảnh đúng độ phân giải hoặc độ nét | Kiểm tra SOF/JPEG kích thước ở ESP, preview decoder từ custom, decode toàn ảnh và ROI score tại Python |
| Custom trả text AF nhưng chưa liên kết bắt buộc với chụp mới | Endpoint shot thực hiện AF, pause, bỏ frame cũ và chụp dưới một lock; nếu AF lỗi trả 422 |
| Kết nối router chỉ dự phòng khi khởi động | AP luôn sẵn sàng; STA tùy cấu hình và gọi reconnect định kỳ |
| Dùng thông tin Wi-Fi đã ghi cứng trong project cũ | Loại bỏ cấu hình router cũ; chỉ có AP test và vị trí người dùng tự nhập thông tin riêng |

Kết quả lần chạy 1: 12/12 test Python; test C++ JPEG/AF mock và cú pháp C++11 main.cpp đều đạt.

## Vòng 2 — đánh giá lỗi API và phục hồi

- Bổ sung mô phỏng chạy các HTTP handler thực của firmware, giữ mock sensor/camera/network.
- Nhận thấy tham số query bị cắt dài có thể được coi là không có và dùng mặc định; sửa parser phân biệt missing và truncated, kiểm thử query quá dài.
- Bổ sung kiểm tra kích thước JPEG trước khi trả cho host, yêu cầu AF thành công với shot mặc định, không tự giảm kích thước.
- Kiểm tra và giải phóng mọi frame trước khi deinit; kiểm thử chuyển VGA → QSXGA → VGA; giả lập sai ảnh, khởi tạo lỗi và khôi phục.
- Chỉ khởi tạo lại khi thực sự cần, giữ mode 5 MP cho nhiều vị trí; tránh reset tùy tiện.
- Bổ sung khôi phục phía Python cho lỗi AF_NOT_READY và camera 503 (không reset do CAMERA_BUSY), giới hạn một lần /recover trong mỗi yêu cầu chụp.
- Client chặn redirect/proxy cho camera local; xử lý HTTP body thiếu; không lưu ảnh chẩn đoán focus=0 vào accepted.

## Vòng 3 — chạy lại trên bản cuối

- 14/14 test Python, qua HTTP server local mô phỏng: AF header, retry/recovery, ảnh mờ/sáng/tối, ảnh thiếu dữ liệu, sai kích thước, ROI sai, phân loại accepted/rejected, 5 MP.
- Test C++ JPEG header đối với ảnh 2560×1920 do Pillow tạo và dữ liệu bất thường: PASS.
- Test C++ AF driver bằng SCCB giả lập, bao gồm lỗi firmware write, read, timeout, sai model: PASS.
- Test C++ chạy các HTTP handler main.cpp trên mock hardware (profile, buffer, AF, recovery, lỗi): PASS.
- g++ -std=c++11 -Wall -Wextra -Werror -fsyntax-only main.cpp với interface mô phỏng: PASS.
- Python py_compile và node --check JavaScript web UI: PASS.
- Chi tiết lần chạy cuối: test_output.txt.

## Giới hạn kiểm chứng / quyết định kỹ thuật

- Không có toolchain PlatformIO/xtensa-esp32-elf và không có board thật trong môi trường tạo bản này. Chưa thực hiện `pio run`, flash, đo FPS, RAM thực tế, độ nét thật hay Wi-Fi recovery trên phần cứng. Mock check không thay thế build SDK.
- XCLK mặc định 8 MHz theo code custom; mẫu ESP-IDF 5 MP sử dụng 12 MHz. Cần benchmark trên đúng board để xác định tần số ổn định nhất.
- 5 MP được triển khai và kiểm tra kích thước ở logic, không phải kết quả đã chụp trên camera thật. Chất lượng JPEG thấp số hơn có thể vượt dung lượng buffer khi cảnh nhiều chi tiết; thử 12–16 hoặc UXGA nếu có lỗi.
- AF command sequence dựa trên thư viện có sẵn. Status FOCUSED không bảo đảm hình quang học rõ; VCM thật, ánh sáng và ống kính quyết định. Khóa nét chỉ báo lệnh được xác nhận.
- Camera không chạy livestream trong still; chuyển mode mất thời gian để init camera và AF. Thiết kế ưu tiên ảnh tĩnh cho AI, không chạy nhiều client stream.
- Ngưỡng ROI là giả định ban đầu, kiểm thử với ảnh tổng hợp không chứng nhận độ chính xác trên nấm. Cần hiệu chuẩn 20/30 cm.
- Không ghi mật khẩu router vào ZIP; thay AP_PASS. HTTP chỉ dành cho mạng riêng, chưa có TLS/auth HTTP.
- Không tích hợp motor/XY/upload server thực tế vì chưa được cung cấp giao thức. Có Python client và ví dụ điểm tích hợp.
- Chưa thêm truyền ảnh USB serial; phiên bản Final sử dụng HTTP giống main.cpp có GPIO đúng. USB được dùng cho nạp và logs.
- Chưa kèm firmware.bin, vì binary cũ không phản ánh mã nguồn đã sửa và binary mới chưa biên dịch.
- Xem TEST_20_30_CM.md để tiếp tục vòng kiểm định trên phần cứng.
