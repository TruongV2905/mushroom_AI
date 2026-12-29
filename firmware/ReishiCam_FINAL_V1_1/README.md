# ReishiCam FINAL 1.1.0 — Live / Zoom / Video

Firmware nguồn và Python client cho **ESP32-CAM S014-TF REV 1.2.1 + OV5640 AF + CH340X + PSRAM**. Nâng cấp từ hai file được cung cấp: `firmware.zip` (main.cpp) và `代码例程资料.zip` (tài liệu/code mẫu S014-TF).

## Bắt đầu nhanh — tính năng mới V1.1

- Livestream VGA 640×480, SVGA 800×600 hoặc HD 1280×720. Chọn độ phân giải ở giao diện rồi bấm **Xem trực tiếp**.
- Zoom kỹ thuật số 1×–4× ngay khi live. Bấm vào QR hoặc nấm để chọn tâm, sau đó kéo thanh zoom. Zoom không làm đổi AF hay tạo thêm chi tiết quang học.
- FPS đo từ các frame camera gửi thành công hiện trên web; Python có benchmark đo FPS thực tế nhận/giải mã.
- Python quay MP4, chọn tâm và mức zoom, tự lưu khi đủ thời lượng hoặc bấm Ctrl+C.
- Vẫn giữ chụp 5 MP có AF và kiểm tra ảnh như V1.0.
- Trước khi quay bằng Python: **bấm Dừng live trên web**, để tránh hai client tranh luồng ESP32.
- Đọc `docs/LIVE_VIDEO_TEST_V1_1.md` để test nhanh.

**Trạng thái phát hành:** đã kiểm thử Python và C++ trên máy tính bằng API/camera/SCCB mô phỏng. Chưa biên dịch bằng bộ công cụ ESP32 thực và chưa nạp lên board. Không kèm firmware.bin cũ hoặc file .pio để tránh nạp nhầm. Cần build và thực hiện checklist phần cứng trước khi đưa vào vận hành 24/7.

## 1. Cài đặt nhanh (Windows, Visual Studio Code + PlatformIO)

1. Giải nén ZIP, mở chính thư mục **ReishiCam_FINAL** trong VS Code (thư mục chứa platformio.ini).
2. Cài extension **PlatformIO IDE**. Chờ cài bộ công cụ; cần Internet để tải framework. Project cố định platform `espressif32@6.9.0`, cùng version với code đã cung cấp. AF firmware đã nằm trong thư mục lib, không cần tải lại thư viện AF.
3. Kiểm tra model board đúng S014-TF. Đây **không phải** sơ đồ GPIO của AI-Thinker ESP32-CAM hay WROVER, dù dùng profile build `esp32cam`.
4. Mở `include/settings.h`:
   - Mặc định WIFI_SSID rỗng, camera tự phát Wi-Fi **ReishiCam-FINAL**.
   - Đổi AP_PASS (**mật khẩu cài đặt mặc định:** ReishiCamSetup26) trước khi dùng thật.
   - Nếu muốn camera cùng mạng LAN với máy tính, nhập WIFI_SSID và WIFI_PASS của router. AP dự phòng vẫn hoạt động.
   - XCLK_HZ mặc định 8 MHz. Giữ mặc định ở lần chạy đầu. Không thay pin theo board khác.
5. Cắm cáp USB Type-C **có dữ liệu**. CH340X cung cấp cổng COM để nạp và đọc log; bản Final dùng HTTP Wi-Fi để truyền ảnh (không dùng USB Serial truyền JPEG). Dùng nguồn USB ổn định và tránh cấp đồng thời hai nguồn không rõ thiết kế.
6. Trong PlatformIO: Build → Upload → Serial Monitor (115200). Hoặc dùng Terminal:

```powershell
pio run
pio run -t upload
pio device monitor -b 115200
```

Nếu nhiều cổng COM:

```powershell
pio run -t upload --upload-port COM5
pio device monitor -p COM5 -b 115200
```

COM5 chỉ là ví dụ. Khi không có `pio`, dùng VS Code PlatformIO Terminal hoặc cài Python 3.10+ và chạy `py -m pip install platformio`, sau đó `py -m platformio run`. File binary mới được PlatformIO tạo tại `.pio/build/esp32cam/firmware.bin` **chỉ sau khi build thành công**. Nên dùng Upload của PlatformIO để ghi đúng layout flash, không tự ghi file app vào địa chỉ tùy ý.

Nếu không thấy COM, kiểm tra cáp dữ liệu, Device Manager và driver CH340X. Đóng Serial Monitor trước khi Upload. Nếu Upload lỗi hãy đọc hướng dẫn nút IO0/RESET riêng của S014-TF, không đổi GPIO ngẫu nhiên.

## 2. Kiểm tra camera

- Kết nối máy tính vào Wi-Fi ReishiCam-FINAL, truy cập **http://192.168.4.1**; địa chỉ thực được in trong Serial.
- Nếu dùng router, lấy địa chỉ từ log STA_URL. Máy tính và camera phải truy cập được cùng mạng. AP trực tiếp không cần Internet.
- Chọn **Trạng thái**: kiểm tra camera_ready = true, af_ready = true, psram_bytes > 0.
- Chọn VGA/SVGA/HD và **Xem trực tiếp**. Bật **AF liên tục** nếu cần; mỗi lần đổi chế độ phải bật AF lại. Xem FPS ở bên cạnh.
- Đặt nấm cách camera 20–30 cm, dùng ánh sáng trắng khuếch tán cố định.
- Chọn **Lấy nét & chụp** để chụp 5 MP, JPEG Quality 10. Đợi lấy nét xong. Web hiển thị kích thước ảnh và trạng thái AF.
- Nếu AF không sẵn sàng, xem serial log và /status. Trạng thái AF chỉ là báo cáo của chip; vẫn cần kiểm định bằng ảnh thật.
- Trong môi trường phun sương: ngưng/đợi hết giọt sương và rung trước khi chụp; bảo vệ camera, kiểm tra bề mặt kính hoặc ống kính.

### Thiết kế chế độ ảnh
| Chế độ | Kích thước | Chất lượng JPEG mặc định | Buffer |
|---|---|---|---|
| Preview VGA | 640×480 | 16 | 2 |
| Preview SVGA | 800×600 | 16 | 2 |
| Preview HD | 1280×720 | 18 | 2 |
| Still 5MP | QSXGA 2560×1920 (~4.92 MP) | 10 | 1 |
| Still UXGA | 1600×1200 (~1.92 MP) | 10 | 1 |
| Still HD | 1280×720 (~0.92 MP) | 10 | 1 |

Số JPEG Quality càng thấp, mức nén thường càng nhẹ. Không đồng nghĩa tự động với lấy nét tốt. Hai chế độ được tái khởi tạo riêng nhằm cấp bộ nhớ đúng độ phân giải; quá trình chuyển chế độ tốn thời gian và nạp lại mã AF. Khi chụp nhiều vị trí gantry, giữ chế độ still và không mở lại stream mỗi lần. Livestream bị dừng khi chuyển sang still. Không cho streaming 5 MP. Nếu 5 MP lỗi, thử chất lượng 12–16 hoặc UXGA; firmware không tự giả vờ đã chụp 5 MP khi trả về ảnh nhỏ.

## 3. Python (dùng máy tính/mini PC/Raspberry Pi)

Python 3.10+; kiểm tra đã cài driver mạng và có thể truy cập camera.

```powershell
cd python
py -m pip install -r requirements.txt
py reishi_client.py status --url http://192.168.4.1
py reishi_client.py capture --url http://192.168.4.1 --size 5MP --distance 20 --mushroom-id N001 --retries 3
```

Thay `py` bằng `python3` trên Linux. Đặt ROI theo khung có nấm. Giá trị x,y,w,h theo tỉ lệ 0..1. Ví dụ trung tâm mặc định:

```powershell
py reishi_client.py capture --size 5MP --distance 30 --roi 0.2,0.2,0.6,0.6 --min-sharpness 80 --output captures
```

- `captures/accepted/`: chỉ có ảnh đã nhận AF báo khóa nét, decode JPEG toàn bộ, đúng độ phân giải yêu cầu và đạt ngưỡng ảnh.
- `captures/rejected/`: ảnh tốt nhất trong các lần không đạt, hoặc chụp chẩn đoán không dùng AF.
- `captures/logs/`: JSON thông số ảnh, khoảng cách, mã nấm, lý do từ chối, lần thử và lỗi. Nếu không có ảnh hợp lệ, chỉ có log.
- Exit code 0: ảnh được chấp nhận; 2: không đạt tiêu chí; 1: lỗi chương trình/cấu hình.
- Giá trị 80 là ngưỡng thử ban đầu, **không phải ngưỡng đã đo trên nấm thật**. Dùng công cụ inspect, benchmark và checklist ở docs để hiệu chuẩn. Laplacian có thể cao do nhiễu hoặc chi tiết nền; cần chọn ROI bao nấm và kiểm tra mẫu bằng mắt/AI khi thiết lập.
- `--no-focus` là để chẩn đoán (ảnh luôn được xếp vào rejected); không dùng cho dataset.

`python/gantry_example.py` là ví dụ tích hợp vào Harness/gantry. Chỉ gọi capture_at_position sau khi bộ điều khiển xác nhận đã dừng tại tọa độ. Kiểm tra outcome.accepted trước khi gửi về server. Chưa kết nối hệ thống XY, servo, server hay API upload riêng của bạn vì chưa có giao thức/mã nguồn của chúng.

## Video Python — test, benchmark và MP4

```powershell
cd python
py -m pip install -r requirements-video.txt
py video.py benchmark --profile all --seconds 10
py video.py record --profile HD --zoom 4 --duration 15 --output recordings/nam_HD_4x.mp4
py video.py record --profile VGA --zoom 1 --duration 0 --output recordings/QR_VGA.mp4
```

`--duration 0` quay đến khi Ctrl+C. `--af continuous` mặc định; chọn `--af single` để lấy nét và khóa trước khi quay, hoặc `--af none` để chẩn đoán khi camera không có AF. `--center 0.65,0.4` chọn tâm crop theo ảnh gốc (0..1). `--fps 10` là FPS video đầu ra, không phải cam thực tế; có thể lặp/bỏ frame để bám thời gian. Dùng benchmark để đo FPS thực.

File MP4 là H.264, không có âm thanh; ghi trên máy tính, không ghi vào thẻ SD ESP32. Nếu kết nối bị ngắt, lưu video một phần khi còn frame hợp lệ và báo trạng thái không hoàn thành (exit 2). FFmpeg hệ thống hoặc từ imageio-ffmpeg (được cài cùng requirements-video). Không ghi đè MP4 cũ.

## 4. API HTTP

Base URL: http://192.168.4.1 (hoặc IP LAN). Dùng POST để thay đổi trạng thái, GET để đọc. Các API GET thay đổi AF/control của bản cũ cần chuyển sang POST. Không có API cloud; giữ camera trên mạng riêng/đáng tin cậy, đổi mật khẩu AP, **không port-forward lên Internet**. Bản này chưa có xác thực HTTP/mã hóa TLS.

| Method | URL | Mô tả |
|---|---|---|
| GET | / | Web điều khiển |
| GET | /status | JSON camera/AF/PSRAM/kết nối/lỗi và stream_fps/stream_frames |
| GET | /capture | JPEG trong mode hiện tại, không yêu cầu AF mới; chẩn đoán |
| GET | http://IP:81/stream | MJPEG, cần một trong ba mode preview |
| POST | /mode?value=preview | Về VGA preview (tương thích V1.0) |
| POST | /mode?value=preview_svga | Preview 800×600 |
| POST | /mode?value=preview_hd | Preview 1280×720 |
| POST | /stream_stop | Kết thúc stream hiện tại |
| POST | /mode?value=5MP | Đổi mode ảnh tĩnh; cũng nhận UXGA, HD, QSXGA |
| POST | /shot?size=5MP&quality=10&focus=1 | Chuyển mode nếu cần → ổn định → single AF → khóa → ảnh tĩnh |
| POST | /af | AF 1 lần rồi khóa |
| POST | /af_continuous | AF liên tục trong mode hiện tại |
| POST | /af_off | Tạm dừng AF |
| POST | /control?var=brightness&val=1 | Điều chỉnh cảm biến |
| POST | /recover | Khởi tạo lại camera ở mode hiện tại |

Control hợp lệ: quality 8..30; brightness/contrast/saturation/sharpness -2..2; awb/aec/agc 0..1; exposure 0..1200 khi aec=0 (giá trị thanh ghi, không phải đơn vị ms). Phơi sáng tự động và cân bằng trắng bật mặc định. Thông số control lưu RAM, không lưu qua reboot. Lệnh /shot và /mode có quality mặc định riêng theo mode.

Phản hồi ảnh gồm Content-Type image/jpeg, X-Image-Width/Height, X-JPEG-Quality và X-AF-State. 400: tham số sai; 409: stream không ở preview; 422: AF lỗi hoặc điều khiển không thành công; 503: camera bận/khởi tạo/chụp lỗi. Không dùng HTTP 200 làm bằng chứng độ nét. `FOCUS_REPORTED_LOCKED` chỉ báo chip đã trả trạng thái AF phù hợp và lệnh pause được xác nhận.

Ví dụ PowerShell (curl.exe):

```powershell
curl.exe http://192.168.4.1/status
curl.exe -X POST "http://192.168.4.1/shot?size=5MP&quality=10&focus=1" -o test.jpg
```

Cho vận hành AI nên dùng Python client để kiểm tra mã HTTP/nội dung trước khi lưu.

## 5. Cấu trúc

- src/main.cpp: firmware PlatformIO duy nhất, GPIO S014-TF, HTTP/MJPEG, mode, kiểm soát tranh chấp, Wi-Fi AP+STA/reconnect.
- src/web_ui.h: trang live, chọn profile, zoom, FPS, AF và test ảnh tĩnh.
- include/settings.h: pin/cấu hình tại một vị trí.
- include/jpeg_check.h: kiểm tra cấu trúc JPEG và đúng kích thước.
- lib/OV5640_AF/: driver AF đã sửa kiểm tra lỗi SCCB có dấu, timeout và AF blob từ nguồn cung cấp; giữ LICENSE của thư viện gốc.
- python/: client, kiểm tra ảnh, retry/recover, benchmark ảnh, video.py (benchmark video + record MP4), ví dụ gantry.
- tests/: test Python qua HTTP mock, test JPEG/AF, test handler C++ với driver mô phỏng.
- docs/: checklist kiểm tra thực tế, báo cáo vòng đánh giá.

## 6. Kiểm thử tại máy tính

```powershell
py -m pip install -r python/requirements.txt
py tests/run_tests.py
```

Nếu có g++ trong PATH, script chạy thêm C++11 native mock. Test này **không thay thế** `pio run` hoặc kiểm thử ESP32. Xem docs/TEST_REPORT_V1_1.md cho test mới và TEST_REPORT.md cho lịch sử V1.0.
