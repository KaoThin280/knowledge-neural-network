# Backend Agent Instructions

- Tuân thủ ranh giới Modular Monolith trong `docs/architecture/MODULE_BOUNDARIES.md`.
- `interfaces/http/` và `interfaces/mcp/` chỉ là adapter mỏng gọi chung application services của các module trong `modules/`. Không đặt luật nghiệp vụ hoặc query SQL trực tiếp trong router/MCP handler.
- Mọi kiểm tra quota (1 kho/user thường, 50 Node/kho) phải chạy trong transaction có khóa hàng (`SELECT ... FOR UPDATE`), không hardcode giới hạn bằng trigger hay unique `owner_id` trong DB.
- Dùng optimistic locking bằng `version` cho cập nhật/xóa tài nguyên; mọi thay đổi nhiều bảng (Node + aliases/sections/categories/edges, reconnect delete, import) phải atomic.
- Thay đổi schema luôn đi qua migration 3 chữ số trong `backend/migrations/` và kiểm chứng trên PostgreSQL thật.
- Chú thích code bằng tiếng Anh, chỉ cho logic quan trọng hoặc phần configurable.
- Áp dụng bảo mật thực dụng theo `docs/architecture/SECURITY_MODEL.md`: kiểm tra quyền server-side, SQL có tham số, không log secret/token/OTP.
