# Module repositories

Mỗi repository có một owner. Tài khoản thường có quota một kho theo chính sách backend. Tài khoản `system_admin` được tạo nhiều kho và dùng `is_sample` để đánh dấu kho mẫu. Chỉ kho `public` xuất hiện trong cộng đồng. Quyền đọc kho private và quota Node áp dụng theo cùng quy tắc cho kho mẫu.

Migration đã định nghĩa dữ liệu, chỉ mục và ràng buộc tham chiếu. API, policy quota, kiểm tra owner và quy trình xuất bản thuộc bước triển khai application service. Tất cả adapter dùng chung service này. Xem [mô hình dữ liệu](../../architecture/DATA_MODEL.md) và [runbook](../../../backend/migrations/README.md).
