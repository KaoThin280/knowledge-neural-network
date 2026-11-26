# Mô hình PostgreSQL

[Đặc tả §12](../product/sources/knowledge_neural_network_specification.md) mô tả nghiệp vụ. [Migration 001](../../backend/migrations/001_baseline.sql) định nghĩa schema vật lý, [hướng dẫn vận hành](../../backend/migrations/README.md) ghi lệnh thiết lập và kiểm thử.

| Module | Dữ liệu sở hữu |
|---|---|
| identity | Tài khoản, vai trò, hồ sơ, session và OTP dạng hash |
| repositories | Metadata kho, chủ sở hữu, trạng thái public/private và dấu hiệu kho mẫu |
| knowledge_graph | Node, alias, section có thứ tự, Category nhiều–nhiều, Edge vô hướng và Home Node cùng kho |
| community | Vote hiện hành theo cặp tài khoản/kho và đánh giá app |
| ai, mcp_access | Hội thoại, message, proposal có version và quyền ủy quyền theo kho/scope |
| import_export | Trạng thái job và tóm tắt lỗi nhập dữ liệu |
| administration | Báo cáo, audit và lịch sử thống kê tổng hợp |

## Ranh giới giữa DDL và use case

PostgreSQL bảo đảm tham chiếu cùng kho cho hai đầu Edge, Category của Node và Home Node. Cặp ID Edge được chuẩn hóa theo thứ tự và duy nhất. Tên chuẩn hóa của Node và Category duy nhất trong từng kho. Backend tính chuỗi chuẩn hóa trước khi ghi và xử lý alias mơ hồ. Một vote hiện hành gắn với một cặp user/kho.

Tại backend, mọi đường tạo kho khóa hàng user trước khi đọc role và đếm kho. Đường thêm Node khóa hàng repository rồi đếm cả số Node cần thêm trong batch. Kiểm tra và ghi trong cùng transaction; import, AI và MCP dùng chung use case. Tài khoản thường có quota ban đầu một kho. Tài khoản hệ thống có thể sở hữu nhiều kho mẫu. Cả hai dùng quota 50 Node mỗi kho. Hai quota thay đổi được qua policy backend.

## Thống kê quản trị

Bảng `admin_statistics` dùng `bucket_date` là ngày UTC và `sampled_at` để biết thời điểm thu thập. `SELECT refresh_admin_statistics();` ghi số tài khoản, kho, kho public, kho mẫu, Node, Edge, vote up/down, job import lỗi và báo cáo mở. Lấy lại trong ngày thay thế snapshot của ngày đó. Tổng kho mẫu và tổng kho public có thể giao nhau; số vote tăng hoặc giảm khi người dùng đổi/rút phiếu. Khi chưa có scheduler, chỉ có dữ liệu cho ngày tác vụ thu thập thực sự chạy.
