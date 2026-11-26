# Quy chuẩn Mã nguồn (Coding Standards)

## 1. Ngôn ngữ giao tiếp và chú thích

- **Giao tiếp với người dùng & tài liệu dự án:** Tiếng Việt rõ ràng, ngắn gọn.
- **Tên định danh & chú thích trong code:** Tiếng Anh.
- **Quy tắc comment:** Chỉ chú thích các đoạn logic quan trọng (tại sao cần khóa hàng, bất biến graph, edge case đồng thời) hoặc các hằng số/tùy chọn có thể cấu hình (`configurable`). Không viết comment thừa lặp lại những gì code đã diễn đạt rõ.

## 2. Python (Backend & Scripts)

- Hướng tới Python 3.12+, ưu tiên code ngắn gọn, dễ đọc, tách hàm rõ trách nhiệm.
- Khai báo type hints cho public contracts, DTO và service signatures.
- Dùng chuẩn hóa tên nhất quán: `unicodedata.normalize("NFC", value.strip().casefold())`.
- Mọi thao tác nhiều bước (tạo/sửa Node kèm aliases/sections/categories/edges, xóa Node reconnect, import) phải chạy trọn vẹn trong **1 transaction**.
- Kiểm tra quota (1 kho/user thường, 50 Node/kho) bằng khóa hàng (`SELECT ... FOR UPDATE`) trong transaction thay vì check rời rạc.
- Đưa các tham số thay đổi được (quota, TTL, giới hạn kích thước, port) vào cấu hình/env có giá trị mặc định hợp lý.

## 3. Frontend (HTML / CSS / JS / TypeScript)

- Tách biệt lớp gọi API, quản lý state và render đồ thị 2D/3D.
- Không dùng `innerHTML` với dữ liệu người dùng chưa escape; ưu tiên `textContent` / DOM API hoặc bộ sanitize Markdown rõ ràng.
- Luôn xử lý trạng thái loading, empty và thông báo lỗi từ server (đặc biệt lỗi `409 Conflict` khi lệch `version`).

## 4. SQL & Migrations

- Đặt tên migration tăng dần 3 chữ số: `001_baseline.sql`, `002_<short_name>.sql`.
- Không sửa trực tiếp file migration đã áp dụng trên DB chia sẻ; tạo revision mới nếu cần thay đổi.
- Ràng buộc toàn vẹn graph (cùng repo, `node_a_id < node_b_id`, unique normalized name) đặt ở DDL; chính sách quota đặt ở backend service.
