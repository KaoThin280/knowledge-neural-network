# Frontend Agent Instructions

- Tuân thủ hợp đồng API từ backend; không nhân đôi luật phân quyền hay quota làm nguồn sự thật phía client.
- Tách biệt rõ tầng gọi API, quản lý state và tầng render đồ thị 2D/3D (hai chế độ phải đọc từ cùng một snapshot dữ liệu).
- Không dùng `innerHTML` cho dữ liệu người dùng chưa escape/sanitize; ưu tiên `textContent` hoặc bộ render Markdown an toàn.
- Giữ giao diện responsive cho desktop và mobile; hiển thị rõ trạng thái lỗi từ backend (đặc biệt lỗi `409 Conflict` lệch `version` và lỗi vượt quota).
- Chú thích code bằng tiếng Anh, chỉ cho logic quan trọng hoặc tùy chọn cấu hình.
- Cập nhật tài liệu liên quan và kiểm tra thực tế trên trình duyệt/test sau khi sửa đổi.
