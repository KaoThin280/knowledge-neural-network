---
name: database-migration
description: Thiết kế schema PostgreSQL, migration và backfill cho dữ liệu KNN, gồm quota đồng thời và toàn vẹn graph.
---

# Thay đổi dữ liệu

1. Đọc đặc tả §12, migration hiện có và module sở hữu. Ghi schema trước/sau, dữ liệu cũ cần giữ và thứ tự tương thích giữa code với schema.
2. Biểu diễn Edge bằng cặp ID có thứ tự chuẩn, unique theo kho, chặn self-loop. Dùng khóa tham chiếu bảo toàn cùng repo ở cả hai đầu. Dùng bảng nối cho Node–Category. Tên chính chuẩn hóa unique theo repo, alias mơ hồ trả lựa chọn.
3. Đặt quota số kho/Node trong application service. Tài khoản system_admin miễn quota số kho. Giữ DDL ở mức toàn vẹn và serialize các đường ghi cùng owner/repo trong backend hoặc dùng chiến lược tương đương. COUNT rồi INSERT ở hai transaction độc lập dễ vượt quota. Giữ reconnect, import và các thay đổi nhiều bảng trong một transaction.
4. Xét dữ liệu đang có trước khi thêm constraint. Với backfill lớn, mô tả cách chia lô, chạy lại và xử lý hàng không hợp lệ. Nêu chiến lược phục hồi phù hợp, kể cả restore hoặc migration sửa tiếp khi downgrade làm mất dữ liệu.
5. Trên PostgreSQL dùng một lần, thử nâng từ schema cũ có dữ liệu, tạo mới từ đầu, constraint bất hợp lệ, rollback khi lỗi giữa chừng và dữ liệu vượt quota nghiệp vụ để phát hiện hard-cap ngoài ý muốn. Khi bổ sung backend, kiểm thử hai writer đồng thời qua use case chung. Ghi phiên bản migration, lệnh thật và kết quả vào hồ sơ module.
