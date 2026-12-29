# Checklist kiểm định thực tế: nấm linh chi 20 cm / 30 cm

Mục tiêu: đo được tỷ lệ ảnh chấp nhận, tốc độ và độ nét thật, thay vì dựa vào thông số camera.

## Trước khi chụp
- [ ] Xác nhận board S014-TF Rev 1.2.1, OV5640 với mô-tơ VCM thật. Không có VCM thì code không biến camera fixed-focus thành AF.
- [ ] Build PlatformIO thành công; flash; ghi lại phiên bản và kiểm tra serial 115200.
- [ ] /status: camera_ready=true, af_ready=true, PSRAM > 0; ghi nhận lỗi nếu có.
- [ ] Ánh sáng LED trắng khuếch tán cố định. Làm sạch kính/ống kính, ngừng phun sương khi thử.
- [ ] Dừng gantry. Đo khoảng cách từ mặt ống kính đến bề mặt nấm (20 cm trước).
- [ ] Giữ camera đúng hướng; sửa CAMERA_VFLIP/HMIRROR nếu cần.
- [ ] Đặt nấm nằm trong ROI; không dùng nền có hoa văn mạnh lấn ROI.

## Vòng 1: xác nhận từng mode
Mở preview 30–60 giây, sau đó chụp 5 MP trên web. Xem ảnh ở 100% để kiểm tra mắt thường.
- [ ] Mở ảnh: 2560×1920, không có đường sọc/ảnh lỗi, không sai màu.
- [ ] Từ 5 MP về preview rồi trở lại 5 MP ít nhất 5 lần.
- [ ] So sánh 20 cm và 30 cm, bấm AF một lần mỗi vị trí.
- [ ] So sánh quality 10, 12 và 16. Nếu ảnh 5 MP lỗi, thử UXGA để xác định giới hạn.
- [ ] Rút/mất Wi-Fi router rồi kết nối lại; nếu cấu hình STA, ghi thời gian khôi phục. AP vẫn là đường dự phòng.

## Vòng 2: đo bằng Python
Từ thư mục python, đặt nấm ở 20 cm rồi chạy:

```powershell
py benchmark.py --distance 20 --samples 10 --size 5MP --quality 10 --min-sharpness 80
```

Đặt nấm ở 30 cm (chỉ thay khoảng cách), nấm phải nằm trong ROI:

```powershell
py benchmark.py --distance 30 --samples 10 --size 5MP --quality 10 --min-sharpness 80
```

Sử dụng IP thực tế bằng --url. Xem benchmarks/.../summary.json: accepted/total, pass_percent, median_sharpness, median_seconds và số lần thử. Benchmark tính mỗi mẫu tối đa 3 lần chụp, không phải FPS livestream.

## Vòng 3: hiệu chuẩn độ nét
1. Chọn ảnh rõ bằng mắt (mép nấm/vân bề mặt sắc nét) và ảnh mờ bằng mắt ở cả hai khoảng cách, với cùng chất lượng và kích thước.
2. Dùng `py reishi_client.py inspect path/to/photo.jpg --roi 0.2,0.2,0.6,0.6` để xem sharpness.
3. Tìm ngưỡng phân tách phù hợp: nếu nhóm rõ và mờ không tách được, kiểm tra ROI, ánh sáng, thay ngưỡng hoặc dùng mô hình đánh giá nét. Không hạ ngưỡng chỉ để đạt tỷ lệ cao.
4. Chạy lại benchmark với ngưỡng vừa hiệu chuẩn. Lặp ở vị trí khác và khi có sương, nếu phù hợp.
5. Dùng quality/ROI cố định cho dataset; lưu log để truy vết. Kiểm tra false accept (ảnh mờ nhưng score cao vì nhiễu hoặc phông nền).

## Tiêu chí nghiệm thu đề xuất (chưa đo)
- Đúng 2560×1920 cho mọi ảnh 5 MP được chấp nhận; 0 ảnh decode lỗi trong thư mục accepted.
- Ít nhất 9/10 mẫu tại mỗi khoảng cách được chấp nhận trong 3 lần thử, đồng thời kiểm tra bằng mắt. Nếu chưa đạt, đánh giá thêm.
- Thử ít nhất 50 ảnh liên tiếp và 10 lần chuyển preview/still không treo; ghi thời gian, heap/PSRAM, bad_frames.
- Sau cùng thử vận hành dài hơn với gantry, tốc độ thực, khôi phục mạng, nhiệt độ/độ ẩm.
- Không tuyên bố ổn định 24/7 cho đến khi kiểm thử dài hạn.

## Nếu gặp lỗi
| Lỗi | Hướng kiểm tra |
|---|---|
| CAMERA_INIT_FAILED | Đúng GPIO, nguồn, cáp FPC, camera đúng sensor, PSRAM; thử reboot |
| PSRAM_REQUIRED | Board/PSRAM thực tế và cấu hình; không ép 5 MP vào DRAM |
| AF_NOT_READY / AF_INIT_TIMEOUT | Mô-đun có AF thật không, FPC, nguồn; /recover rồi xem log |
| AF_ACK_TIMEOUT / AF_FOCUS_TIMEOUT | Nấm đủ ánh sáng và tương phản, không quá gần, kiểm tra chuyển động VCM |
| JPEG_CAPTURE_FAILED | Thử chất lượng 12–16, UXGA; kiểm tra nguồn, PSRAM, timing |
| VSYNC overflow | Dùng XCLK 8 MHz mặc định; khi cần thử 12 MHz theo mẫu ESP-IDF 5 MP, benchmark và quay lại nếu kém |
| Ảnh vẫn mờ dù AF báo OK | Kiểm tra thực tế ống kính/VCM, rung, khoảng cách lấy nét, sương, ROI |
| Stream bị ngắt | Khi chụp still là chủ ý; chọn preview để mở lại |
| Camera offline | Kiểm tra Wi-Fi/AP, IP, nguồn; access log serial |
