# Test trực tiếp trên ESP32-CAM S014-TF — V1.1

## 1. Nạp code

1. Mở project này bằng VS Code + PlatformIO.
2. Kiểm tra `include/settings.h`, đặt mật khẩu Wi-Fi AP riêng nếu cần.
3. Build và Upload qua COM của CH340X. Serial Monitor 115200.
4. Vẫn dùng GPIO S014-TF và Wi-Fi ReishiCam-FINAL như V1.0. USB chỉ nạp/log, ảnh đi qua HTTP.
5. Kết nối Wi-Fi camera, mở http://192.168.4.1 hoặc IP LAN đã báo trong log.

## 2. Xem live

- Chọn VGA rồi **Xem trực tiếp**, bấm AF liên tục nếu camera AF sẵn sàng.
- Sau 2–3 giây, FPS trên web cập nhật. Dùng SVGA và HD từng chế độ; khi đổi cần chờ camera khởi tạo lại, stream cũ kết thúc.
- Nếu HD bị giật/lỗi JPEG/VSYNC, quay lại VGA. Chưa đo được hiệu năng phần cứng. Dùng XCLK 8 MHz trước, không tự ép tăng clock.
- Tại 1×, bấm vào vùng chứa nấm hoặc QR, sau đó tăng zoom 2×–4×. Nhấn Về 1× để xem toàn bộ.
- Zoom là crop bên client, không đổi độ phân giải stream, không tăng độ nét quang học và không điều khiển mô-tơ lấy nét theo vùng click.
- Với camera đứng cách 20/30 cm, kiểm tra QR ở 1× và chi tiết nấm ở 2×/4×. Nếu vùng nấm ngoài tâm, click chọn tâm zoom hoặc điều chỉnh gantry để nấm nằm giữa cảnh.
- Chụp 5 MP tạm ngắt live. Ảnh gốc lưu không bị cắt theo zoom trên web. Sau khi chụp, bấm Xem trực tiếp để mở lại.
- Một stream client tại một thời điểm. Dừng live trước khi dùng Python recorder hoặc benchmark. Không mở nhiều tab cùng stream.

| Nguồn | 1× | 2× | 4× |
|---|---|---|---|
| VGA | 640×480 | 320×240 | 160×120 |
| SVGA | 800×600 | 400×300 | 200×150 |
| HD | 1280×720 | 640×360 | 320×180 |
| Ảnh 5 MP | 2560×1920 | 1280×960 | 640×480 |

Web zoom hiển thị phóng lớn vùng ảnh; ghi MP4 lưu crop gốc, làm tròn số chẵn để tương thích H.264. Chụp ảnh 5 MP là lựa chọn tốt hơn khi cần phân tích chi tiết nấm.

## 3. Quay video bằng Python

Từ thư mục project, mở PowerShell:

```powershell
cd python
py -m pip install -r requirements-video.txt
py video.py record --profile VGA --duration 10 --output recordings/test_vga.mp4
py video.py record --profile HD --zoom 4 --center 0.5,0.5 --duration 15 --output recordings/test_nam_4x.mp4
```

Để quay đến lúc dừng thủ công:

```powershell
py video.py record --profile HD --zoom 2 --duration 0 --output recordings/live_nam.mp4
```

Bấm Ctrl+C một lần rồi chờ đóng file MP4. Không tắt Terminal đột ngột. Các file được tạo ở python/recordings/ theo đường dẫn trên. Mỗi file có JSON bên cạnh chứa số frame, chất lượng kết nối và trạng thái hoàn thành.

Nếu cần chẩn đoán camera chưa lấy nét được, thêm `--af none`. Trong vận hành bình thường mặc định bật AF liên tục; `--af single` khóa nét một lần.

## 4. Benchmark FPS thực

```powershell
py video.py benchmark --profile all --seconds 10
```

Ghi nhận FPS, valid_frames, invalid_frames, first_frame_seconds và received_mbit_s. Đây là tốc độ nhận và giải mã tại PC, khác FPS nominal của MP4. Chạy trên cả 20 và 30 cm, khi gantry đứng yên, với ánh sáng trắng khuếch tán cố định.

## 5. Nghiệm thu đề xuất

- [ ] VGA/SVGA/HD: xác nhận frame đúng kích thước, live ≥60 giây mỗi mode; ghi FPS và lỗi.
- [ ] Đổi VGA → HD → SVGA → VGA; stream cũ dừng, không treo.
- [ ] AF liên tục và AF một lần thực sự hoạt động.
- [ ] Zoom 1×–4× chọn tâm, quan sát QR và nấm ở 20 cm và 30 cm.
- [ ] Chụp 5 MP sau HD preview, xác nhận file JPEG 2560×1920, kiểm tra độ nét thật.
- [ ] Quay và mở 3 MP4: VGA 1×, HD 2× và HD 4×; kiểm tra thời lượng và kích thước.
- [ ] Dừng Ctrl+C; ngắt mạng giữa lúc quay; kiểm tra file partial hợp lệ và báo lỗi.
- [ ] Đánh giá 20/30 cm theo TEST_20_30_CM.md trước khi chạy tự động.

## 6. Giới hạn

Chưa build SDK ESP32 hoặc test trên thiết bị vật lý. FPS/zoom hữu dụng phụ thuộc sensor, ánh sáng, khoảng cách, VCM, PSRAM và mạng. 5 MP chỉ chụp ảnh tĩnh, không livestream 5 MP. Không có zoom quang học, không ghi âm và không quay vào SD. Phần mềm browser và recorder dùng cùng nguồn stream, không chạy đồng thời trên ESP32 phiên bản này. Không mở HTTP ra Internet.
