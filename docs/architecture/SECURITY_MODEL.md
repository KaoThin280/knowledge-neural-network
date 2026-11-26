# Mô hình Bảo mật Thực dụng (Pragmatic Security Model)

> **Nguyên tắc:** Bảo mật đủ chắc cho các ranh giới cốt lõi (quyền sở hữu, riêng tư dữ liệu, tránh lỗ hổng phổ biến), **không gây rườm rà quá mức** làm chậm tốc độ phát triển MVP và kiểm thử cục bộ.

## 1. Các ranh giới bắt buộc phải giữ

1. **Kiểm tra quyền tại Backend:** Mọi đường ghi (`HTTP`, `AI`, `MCP`) đều kiểm tra danh tính (`actor`), quyền sở hữu kho (`owner_id`) và trạng thái `private/public` ở tầng service. Ẩn nút ở frontend chỉ là UX.
2. **Cách ly dữ liệu Private:** Kho `private` không xuất hiện ở Community, search công khai hay context AI/MCP của người khác. Chuyển `public` → `private` có hiệu lực ngay ở request tiếp theo.
3. **AI & MCP có kiểm soát:**
   - Kho public của người khác chỉ mở tool đọc.
   - Thao tác ghi từ AI/MCP đi qua **proposal + xác nhận của chủ kho** (BR-17).
   - Coi nội dung Node/import là dữ liệu người dùng, không cho text trong Node tự đổi quyền hoặc tự gọi ghi.
4. **Chống lỗi phổ biến cơ bản:**
   - Luôn dùng parameterized SQL (không nối chuỗi SQL từ input).
   - Escape/sanitize HTML khi render Markdown ở frontend để tránh XSS.
   - Hash mật khẩu (Argon2id hoặc tương đương) và hash OTP khi triển khai module `identity`.
   - Không commit mật khẩu/API key thật vào Git; không in secret/token/OTP ra log.
5. **Cô lập PostgreSQL:** Container PostgreSQL không mở cổng ra Internet; chỉ kết nối qua mạng nội bộ Docker/VPS.

## 2. Điều KHÔNG cần làm phức tạp ở giai đoạn MVP / Dev cục bộ

- Không cần mTLS nội bộ, service mesh, WAF phức tạp, KMS riêng hay mã hóa từng cột DB cho ghi chú thường.
- Môi trường dev cục bộ (như **Local Workbench**) cho phép bind `127.0.0.1` với tài khoản thử cố định không cần đăng nhập để test nhanh CRUD kho/Node trên PostgreSQL thật, miễn không mở ra Internet.
- Không chặn tiến độ phát triển bằng các yêu cầu compliance nặng (SOC2, audit toàn phần mọi trường hợp biên) khi tính năng lõi chưa hoàn thiện; chỉ ghi audit cho hành động nhạy cảm khi triển khai production (`auth`, `visibility`, `AI/MCP commit`, `admin`).
