# Mô hình PostgreSQL

[Đặc tả §12](../product/sources/knowledge_neural_network_specification.md) mô tả nghiệp vụ. Các tệp [Migration 001](../../backend/migrations/001_baseline.sql), [Migration 002](../../backend/migrations/002_upvote_only.sql) và [Migration 003](../../backend/migrations/003_ai_agent_sessions_usage.sql) định nghĩa schema vật lý (23 bảng), [hướng dẫn vận hành](../../backend/migrations/README.md) ghi lệnh thiết lập và kiểm thử.

| Module | Dữ liệu sở hữu |
|---|---|
| identity | Tài khoản, vai trò, hồ sơ, session và OTP dạng hash |
| repositories | Metadata kho, chủ sở hữu, trạng thái public/private và dấu hiệu kho mẫu |
| knowledge_graph | Node, alias, section có thứ tự, Category nhiều–nhiều, Edge vô hướng và Home Node cùng kho |
| community | Vote ủng hộ hiện hành (`value = 1`) theo cặp tài khoản/kho và đánh giá app |
| ai, mcp_access | Phiên hội thoại (`title`, `model_key`, `thinking_level`, `updated_at`), tin nhắn kèm thống kê token/`cost_credits numeric(18,8)`/`tool_calls`/`referenced_nodes`/`proposals`, bảng hạn mức ngày theo model `ai_daily_usage`, proposal có `base_versions` và quyền ủy quyền MCP theo kho/scope |
| import_export | Trạng thái job và tóm tắt lỗi nhập dữ liệu |
| administration | Báo cáo, audit và lịch sử thống kê tổng hợp |

## Ranh giới giữa DDL và use case

PostgreSQL bảo đảm tham chiếu cùng kho cho hai đầu Edge, Category của Node và Home Node. Cặp ID Edge được chuẩn hóa theo thứ tự và duy nhất. Tên chuẩn hóa của Node và Category duy nhất trong từng kho. Backend tính chuỗi chuẩn hóa trước khi ghi và xử lý alias mơ hồ. Một vote hiện hành gắn với một cặp user/kho (`value = 1`). Bảng `ai_daily_usage` dùng khóa chính tổng hợp `(user_id, usage_date, model_key)` và các ràng buộc `CHECK >= 0` cho số câu hỏi, tổng token và chi phí credit.

Tại backend, mọi đường tạo kho khóa hàng user trước khi đọc role và đếm kho. Đường thêm Node khóa hàng repository rồi đếm cả số Node cần thêm trong batch. Đường hỏi đáp AI khóa hàng user (`SELECT id FROM users WHERE id = ... FOR UPDATE`) trước khi kiểm tra `ai_daily_usage` theo ngày UTC để thực thi hạn mức câu hỏi/ngày của từng model (`deepseek`: 10, `gpt6_luna`: 3, `haiku_5_5`: 3). Kiểm tra và ghi trong cùng transaction; import, AI và MCP dùng chung use case (mọi đề xuất tạo/sửa Node từ AI Agent và MCP đều đi qua `change_proposals` theo `BR-17`). Tài khoản thường có quota ban đầu một kho. Tài khoản hệ thống có thể sở hữu nhiều kho mẫu. Cả hai dùng quota 100 Node mỗi kho (`KNN_NODE_QUOTA`). Các quota đều thay đổi được qua cấu hình backend.

## Thống kê quản trị

Bảng `admin_statistics` dùng `bucket_date` là ngày UTC và `sampled_at` để biết thời điểm thu thập. `SELECT refresh_admin_statistics();` ghi số tài khoản, kho, kho public, kho mẫu, Node, Edge, lượt upvote, job import lỗi và báo cáo mở. Lấy lại trong ngày thay thế snapshot của ngày đó. Tổng kho mẫu và tổng kho public có thể giao nhau; số vote tăng hoặc giảm khi người dùng bật/rút ủng hộ. Khi chưa có scheduler, chỉ có dữ liệu cho ngày tác vụ thu thập thực sự chạy.
