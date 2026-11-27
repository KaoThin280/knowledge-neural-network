# Bàn giao giao diện mobile và đồ thị

- **Trạng thái:** `completed` · 27/11/2026 · Codex. Bản bàn giao được lập khi rà soát lại các việc ngày 26–27/11. Đã bỏ sót bước tạo checkpoint trước lần sửa đầu tiên của các việc nhiều bước.
- **Phạm vi:** Khôi phục tải module ở cổng 3000, chỉnh bố cục mobile dọc/ngang, bộ chọn phân loại, kích thước node, zoom và tên kiểu đồ thị. Phạm vi triển khai và nghiệm thu là web local.
- **Mã nguồn:** Giao diện và đồ thị ở `frontend/app/`, cấu hình phục vụ tệp ở `infra/frontend/Caddyfile` và `frontend/app/vercel.json`. Các thay đổi dùng hợp đồng API và schema DB hiện có.
- **Kiểm chứng từ các lần thực hiện:** Ba bài kiểm tra HTTP đã đạt. Edge từng tải 2 kho, 51/51 node qua cổng 3000. Bố cục và hộp thoại đã được kiểm tra bằng trình duyệt ở kích thước desktop và mobile mô phỏng. Giới hạn zoom cuối 75–200% đã được kiểm tra qua bộ xử lý nút, bánh xe và cử chỉ hai ngón. Chi tiết theo ngày ở [changelog](../CHANGELOG.md).
- **Vận hành:** Đã nạp lại Caddy local sau khi sửa cấu hình tệp tĩnh và cache. Kiểm tra hộp thoại dùng phản hồi xem trước mô phỏng. Việc triển khai production và thử trên điện thoại thật nằm ngoài phạm vi nghiệm thu lần này.
- **Nghiệm thu:** Đã đồng bộ tên kiểu đồ thị ở [hiện trạng](../CURRENT_STATE.md) và changelog. Từ thư mục gốc repo, `py -3 scripts/check_docs.py` kiểm tra đạt liên kết nội bộ của 116 tệp Markdown và header của 10 skill.
