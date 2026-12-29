# V1.1 — Báo cáo kiểm thử nâng cấp

Nguồn gốc: project V1.0 đã giao, giữ nguyên GPIO S014-TF, AF blob, ảnh 5 MP, client kiểm tra ảnh và cấu hình build.

## Thay đổi
- Ba profile live độc lập. Sửa điều kiện tái khởi tạo: HD preview và HD still có cùng kích thước nhưng khác buffer/grab mode, phải phân biệt.
- Generation token kết thúc stream cũ khi đổi mode hoặc gọi /stream_stop, các thống kê bảo vệ bởi camera mutex.
- Live FPS đo từ frame gửi thành công; nếu không có frame gần đây báo 0. FPS thực tế của client đo qua benchmark Python.
- Zoom client 1–4× (tâm tùy chọn), không giải mã/nén lại trên ESP32. Ảnh tĩnh gốc không bị crop.
- Recorder Python đọc multipart MJPEG, kiểm tra JPEG và kích thước, tạo H.264 MP4 qua FFmpeg. Thời gian lấy mẫu theo arrival time, output FPS cố định; có thể lặp/bỏ frame.
- Lưu MP4 khi đủ thời lượng hoặc Ctrl+C; file đã ghi được giữ và đánh dấu không hoàn thành nếu mất kết nối.

## Các vòng test
1. Kiểm tra lại chuỗi xử lý V1.0, thêm mode và đo FPS; phát hiện C++ mock build chặn indentation không rõ, đã sửa. Thêm test đổi HD preview (2 buffers) sang HD still (1 buffer), stop stream, đo FPS, profile SVGA và tham số quality sai.
2. Test Python MJPEG qua HTTP local, crop cạnh ảnh, dữ liệu thiếu, benchmark; ghi MP4 thực bằng FFmpeg và decode lại ảnh để kiểm tra đúng kích thước crop 320×180 từ HD zoom 4×. Kiểm tra stream kết thúc sớm giữ video hợp lệ nhưng báo không hoàn thành, và mô phỏng Ctrl+C để kiểm tra file MP4 được đóng/giải mã lại.
3. Chạy lại toàn bộ test; kiểm tra cú pháp JS, Python. Xem test_output_v1_1.txt.

## Kết quả và giới hạn
- 21/21 unittest Python (14 hồi quy + 7 video), trong đó 3 test encoder FFmpeg thực, dùng nguồn ảnh tổng hợp.
- Native C++ với mock SCCB/camera/HTTP: PASS; cú pháp C++11 với mock headers: PASS; Python py_compile và node syntax: PASS.
- Chưa build SDK thật do không có ESP32 toolchain, không có firmware.bin được tạo; chưa nạp và đo FPS trên camera thật.
- Giao diện kiểm tra cú pháp JavaScript, chưa xác minh browser kết nối thiết bị thật.
- QR có đọc được và nấm có đủ nét hay không ở 20/30 cm phải kiểm tra bằng ảnh thật. Zoom không làm tăng độ chi tiết.
- Video không chứa âm thanh, không ghi trực tiếp SD, không đồng thời nhiều stream. Ctrl+C xử lý trong recorder, nhưng không đảm bảo lưu container nếu hệ điều hành tắt tiến trình cưỡng bức.
