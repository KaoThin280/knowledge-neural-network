# Module administration

## Persistence

Bảng `reports` ghi nhận báo cáo cộng đồng. `audit_logs` phục vụ truy vết thao tác. `admin_statistics` lưu lịch sử snapshot tổng toàn hệ thống theo ngày UTC.

Dùng `SELECT refresh_admin_statistics();` khi cần ghi số liệu hiện tại. Khi hiển thị dashboard, đọc bản ghi mới nhất kèm `sampled_at` để thể hiện độ mới. Số liệu cho kỳ trước chỉ có nếu hệ thống đã thu thập trong kỳ đó. Hiện tác vụ tự động, API quản trị và dashboard còn ở bước thiết kế.

Tài khoản hệ thống có thể sở hữu nhiều kho mẫu. Việc xuất bản và truy cập nội dung vẫn theo visibility và quyền sở hữu từng kho. [Mô hình dữ liệu](../../architecture/DATA_MODEL.md) · [Runbook](../../../backend/migrations/README.md)
