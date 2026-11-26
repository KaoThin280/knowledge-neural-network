---
name: implement-feature
description: Triển khai một tính năng hoặc thay đổi hành vi trên KNN gắn với BR/AC, kiểm thử tương ứng và cập nhật đồng bộ tài liệu dự án.
---

# Triển khai tính năng (Feature Implementation)

## Quy trình

1. **Xác định ngữ cảnh:** Đọc `AGENTS.md`, `docs/development/CURRENT_STATE.md`, `docs/product/BUSINESS_RULES.md`, mục liên quan trong đặc tả v1.1 và hồ sơ module tại `docs/modules/`.
2. **Lập phạm vi & checkpoint:** Chốt các `BR`/`AC`, hợp đồng dữ liệu/API và danh sách file cần sửa. Nếu thay đổi nhiều bước, tạo checkpoint trong `docs/development/handoffs/<task-id>.md` theo `resume-task`.
3. **Triển khai gọn và đúng ranh giới:**
   - Giữ luật nghiệp vụ ở `backend/src/knn/modules/`, giữ HTTP/MCP adapter mỏng.
   - Chú thích code bằng tiếng Anh chỉ cho logic quan trọng hoặc tham số cấu hình.
   - Áp dụng bảo mật thực dụng theo `docs/architecture/SECURITY_MODEL.md`.
4. **Viết & chạy kiểm thử:** Viết test phủ kịch bản chính, trường hợp lỗi/quyền và xung đột `version` (nếu có). Chạy test thực tế và ghi lại lệnh + kết quả.
5. **Chốt tài liệu:** Cập nhật `docs/api/`, `docs/modules/`, `docs/development/CURRENT_STATE.md`, `docs/development/CHANGELOG.md` và đóng checkpoint.

## Kết quả bàn giao (Tiếng Việt)

- Tóm tắt thay đổi và danh sách file đã sửa/tạo.
- Lệnh kiểm tra đã chạy (kèm thư mục chạy) và kết quả thật.
- Cách người dùng kiểm tra lại và các giới hạn/việc còn mở (nếu có).
