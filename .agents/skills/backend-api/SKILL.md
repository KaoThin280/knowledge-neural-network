---
name: backend-api
description: Phát triển use case và HTTP API KNN, gồm hợp đồng request/response, quyền theo repo, version và test contract.
---

# Hợp đồng HTTP

Đọc §3, §14 và hồ sơ module. Trước khi sửa, thống nhất với consumer method/path, input, output, danh tính, version, lỗi và tương thích client hiện tại. Đánh dấu route dự kiến cho tới khi router thực sự đăng ký nó.

Route xác thực/parse request, lấy actor từ session và gọi application service do module sở hữu. Service kiểm tra actor, repo, action, quota, version và transaction. Repository adapter chịu trách nhiệm persistence. Công bố contract dùng lại cho MCP thay vì sao chép luật sang handler khác.

Chỉ trả trường public đã chọn khi đọc kho public. Ánh xạ lỗi domain sang HTTP có mã ổn định và request ID. Với sửa Node dùng version để phát hiện ghi đè. Với import/reconnect xác minh toàn bộ hoặc rollback.

Kiểm tra qua router thật với owner và non-owner, input lỗi và conflict liên quan, đối chiếu response và dữ liệu DB sau thất bại. Ghi ví dụ request/response đã khử dữ liệu riêng vào docs/api khi contract thay đổi.
