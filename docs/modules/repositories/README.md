# Module `repositories`

- Mỗi repository có một `owner_id`. Tài khoản thường có quota mặc định 1 kho theo cấu hình backend (`KNN_USER_REPO_QUOTA`).
- Tài khoản `admin` / `system_admin` được tạo nhiều kho và **toàn quyền quản lý, chỉnh sửa mọi kho mẫu (`is_sample = true`)**, kể cả kho mẫu đã seed từ hệ thống. Admin vẫn **không** được đọc hay sửa kho `private` của người dùng thường.
- Chỉ kho `visibility = 'public'` mới xuất hiện ở danh sách cộng đồng; người khác và Guest chỉ có quyền đọc.
- Triển khai hiện tại: [service.py](../../../backend/src/knn/modules/repositories/service.py) kết nối PostgreSQL qua [DATA_MODEL.md](../../architecture/DATA_MODEL.md) và Redis cache.
