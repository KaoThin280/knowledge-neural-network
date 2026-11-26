---
name: maintain-docs
description: Cập nhật đồng bộ CURRENT_STATE.md, CHANGELOG.md, hồ sơ module, hợp đồng API và kiểm tra liên kết Markdown sau mỗi công việc hoàn tất.
---

# Duy trì tài liệu dự án (Documentation Sync)

## Khi nào chạy

Bắt buộc chạy ở bước cuối của **mọi task có thay đổi code, schema, hợp đồng, cấu hình hoặc quy trình**.

## Quy trình

1. **Cập nhật `docs/development/CURRENT_STATE.md`:**
   - Luôn phản ánh **trạng thái hiện tại** của cấu trúc code, entry point, dịch vụ đang chạy, workflow phát triển và kết quả kiểm tra mới nhất.
   - Không biến `CURRENT_STATE.md` thành nhật ký dài dòng — chỉ giữ bức tranh hiện hành để phiên chat sau đọc là hiểu ngay dự án đang ở đâu.
2. **Ghi thêm mục vào `docs/development/CHANGELOG.md`:**
   - Ghi rõ ngày (`YYYY-MM-DD`), tên task/BR-AC, thay đổi quan sát được, module/hợp đồng liên quan, lệnh kiểm tra đã chạy + kết quả thật và điểm còn mở.
3. **Cập nhật tài liệu kỹ thuật bị ảnh hưởng:**
   - Đổi schema DB → cập nhật `docs/architecture/DATA_MODEL.md` và `backend/migrations/README.md`.
   - Đổi endpoint HTTP hoặc MCP tool → cập nhật `docs/api/README.md` và hồ sơ module trong `docs/modules/`.
   - Đổi quyết định kiến trúc lớn → thêm ADR từ `.agents/templates/ADR_TEMPLATE.md`.
   - Chỉ sửa đặc tả gốc v1.1 khi có thay đổi nghiệp vụ được người dùng duyệt.
4. **Kiểm tra tự động:** Chạy `python scripts/check_docs.py` (hoặc `py -3 scripts/check_docs.py`) từ thư mục `knowledge-neural-network/` để bảo đảm 0 liên kết hỏng và frontmatter skill hợp lệ.
