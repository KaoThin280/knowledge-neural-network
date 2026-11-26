# Cập nhật tài liệu theo task

Coordinator chịu trách nhiệm chốt CHANGELOG và CURRENT_STATE sau mỗi task. Changelog ghi thay đổi theo thời gian. Current state mô tả code và workflow mà chat kế tiếp sẽ gặp. Thay đổi route/tool cập nhật docs/api; thay schema cập nhật DATA_MODEL và hồ sơ module; quyết định kiến trúc ảnh hưởng nhiều module ghi ADR. Chỉ thay baseline khi yêu cầu nghiệp vụ mới được duyệt.

Với task đang làm, ghi bằng chứng và bước kế tiếp ở handoffs/<task-id>.md. Dùng lệnh, kết quả hoặc vị trí code để phân biệt thiết kế, code đã viết và hành vi đã kiểm tra.
