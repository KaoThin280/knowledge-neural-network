---
name: mcp-tool
description: Thêm hoặc sửa tool MCP của KNN, kiểm tra schema, scope theo repository, proposal, approval và parity với HTTP.
---

# Hợp đồng tool

Theo §10 và §14, mô tả tên tool, input/output schema, scope, repo đích, service chung và mã lỗi. Bắt đầu từ use case có owner rõ ràng. Identity lấy từ context đã xác thực và quyền ủy quyền còn hiệu lực.

Tool đọc kiểm tra quyền mỗi lần gọi. Với mutation, tạo proposal chứa đích, diff và version. Chỉ thực thi khi có approval hợp lệ gắn với đúng actor, repo và nội dung đã duyệt. Tại commit kiểm tra lại scope, ownership, version và quota. Bảo đảm retry hoặc replay không nhân đôi thay đổi. Audit actor, resource, result và request ID.

Qua client kiểm thử, khám phá tool rồi gọi đọc hợp lệ, sai repo, scope bị thu hồi, mutation thiếu approval, proposal cũ và retry sau thành công. So sánh hiệu ứng với cùng use case qua HTTP. Cập nhật docs/api với schema và ví dụ lỗi sạch. Nếu chưa có server, ghi phần thiết kế và điểm tích hợp còn thiếu.
