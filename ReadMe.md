# UDM_07 — Theo dõi giá chứng khoán thời gian thực

## 1. Thông tin đề tài và nhóm thực hiện
- **Mã đề tài:** UDM_07
- **Tên đề tài:** Theo dõi giá chứng khoán thời gian thực
- **Mô hình và kiến trúc:** Client–Server qua Socket TCP
- **Nhóm:** NET_262702304_11
- **Danh sách thành viên:** 


| STT | Họ và tên |  
| :--- | :--- | 
| 1 | Dương Ngọc Huyền Anh |  
| 2 | Nguyễn Hoàng Duy | 
| 3 | Võ Thành Đức Huy | 
| 4 | Đoàn Tú Huyên | 
| 5 |  | 
| 6 |  | 
## 2. Kiến trúc & giao thức mạng
- **Mô hình:** Client–Server tách biệt tiến trình; khi demo chạy tối thiểu 3 Client đồng thời (có thể chạy trên cùng máy hoặc khác máy qua mạng).
- **Giao thức và Port:** TCP trên port cấu hình (mặc định `9009`), host/IP và tham số mạng đọc từ cấu hình/tham số khởi chạy (không hard-code cố định một máy).
- **Định dạng message và framing:** JSON (UTF-8) kèm tiền tố độ dài 4-byte (big-endian) để tránh nhận nhầm dữ liệu chưa truyền xong là bản tin hoàn chỉnh.
- **Các bản tin chính:**
  - `SNAPSHOT`: gửi trạng thái hiện tại của toàn bộ mã chứng khoán khi Client mới kết nối.
  - `TICK_UPDATE`: cập nhật biến động giá theo thời gian thực (`symbol`, `price`, `change`, `timestamp`).
  - `CONTROL` / `ERROR`: điều chỉnh tham số hoặc phản hồi lỗi rõ ràng khi dữ liệu đầu vào không hợp lệ.
- **Quản lý kết nối và tài nguyên:** có timeout cho thao tác mạng, kiểm tra dữ liệu phía Server trước khi xử lý, ghi log sự kiện quan trọng (thời gian, kết nối, ngắt kết nối, lỗi, thao tác chính; không ghi dữ liệu bí mật), xử lý khi Client/Server ngắt kết nối đột ngột và giải phóng socket/tài nguyên khi kết thúc hoặc gặp lỗi.

## 3. Yêu cầu môi trường & cấu hình
- **Python:** `>= 3.10`
- **Thư viện:** Thư viện chuẩn Python (`socket`, `threading`, `queue`, `json`, `struct`, `time`, `logging`, `argparse`, `tkinter`) hoặc `PyQt6`/`PySide6` nếu chọn giao diện Qt.
- **Cấu hình:** Sao chép `Code/config.example.json` thành `Code/config.local.json` (nếu dùng file riêng) hoặc truyền tham số dòng lệnh để chỉnh IP, port, số lượng mã chứng khoán và tần suất gửi (`message/giây`).

## 4. Hướng dẫn chạy
Chạy mỗi thành phần ở một tiến trình/terminal riêng (hoặc trên các máy khác nhau trong mạng):

1. **Khởi động Server:**
   ```bash
   python Code/server/server_app.py --host 0.0.0.0 --port 9009 --symbols 20 --rate 5