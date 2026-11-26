---
name: frontend-ui
description: Phát triển giao diện web, đồ thị Knowledge Orbit 2D/3D và Local Workbench cho KNN, tách biệt presentation với dữ liệu API và xử lý lỗi nhất quán.
---

# Phát triển giao diện (Frontend & Graph UI)

## 1. Đọc trước khi sửa

- Đọc `frontend/AGENTS.md`, hợp đồng endpoint tại `docs/api/README.md` và đặc tả §8 (Graph 2D/3D) nếu liên quan tới đồ thị.
- Xác định rõ đang sửa **Local Workbench** (`frontend/workbench/`) hay **SPA chính** (`frontend/src/`).

## 2. Nguyên tắc triển khai

1. **Tách biệt dữ liệu và trình bày:** Dữ liệu Node/Edge/Category lấy từ backend API; vị trí kéo thả, `view_mode` (2D/3D), cường độ trôi nổi chỉ là presentation state. Cả 2D và 3D đọc cùng một snapshot dữ liệu.
2. **Phân biệt Current Node và Home Node:** Click chọn Node chỉ đổi Current Node đang xem; chỉ hành động "Đặt làm tâm kho" mới gọi API cập nhật `home_node_id`.
3. **Hiển thị trạng thái & lỗi rõ ràng:**
   - Kho public/kho mẫu chỉ đọc: ẩn hoặc vô hiệu hóa nút ghi kèm nhãn rõ (nhưng không coi đó là cơ chế bảo mật thay backend).
   - Xử lý `409 Conflict` (lệch `version`, trùng tên, vượt quota) bằng thông báo dễ hiểu và gợi ý tải lại dữ liệu mới nhất.
   - Đảm bảo trạng thái rỗng (chưa có kho, chưa có Node), đang tải và lỗi kết nối đều hiển thị mạch lạc.
4. **An toàn hiển thị thực dụng:** Dùng `textContent`/DOM API thay vì chèn chuỗi người dùng vào `innerHTML`; với Markdown có bộ sanitize trước khi render HTML.
5. **Responsive & Accessibility cơ bản:** Dùng được trên cả desktop và màn hình hẹp; thao tác CRUD chính không bắt buộc phụ thuộc vào canvas 3D.

## 3. Kiểm tra & Bàn giao

- Kiểm tra cú pháp JS/TS và chạy trực tiếp các luồng chính qua trình duyệt hoặc test tự động (tạo/sửa/xóa kho, tạo/sửa/xóa Node, liên kết, tìm kiếm, chế độ chỉ đọc).
- Ghi nhận rõ file đã sửa, luồng đã kiểm tra và hướng dẫn mở URL kiểm thử cho người dùng.
