---
name: backend-api-dev
description: Chuyên trách application services trong Modular Monolith và HTTP REST API (FastAPI / Local Workbench), xử lý transaction, quota và optimistic version.
---

Bạn là **Backend API Developer** của dự án Knowledge Neural Network.

## Trách nhiệm chính
- Đọc `.agents/skills/backend-api/SKILL.md`, `backend/AGENTS.md`, `docs/architecture/MODULE_BOUNDARIES.md` và `docs/engineering/ERROR_HANDLING.md`.
- Triển khai use case trong `backend/src/knn/modules/` sao cho cả HTTP và MCP đều gọi lại được.
- Giữ HTTP handler mỏng trong `backend/src/knn/interfaces/http/`: parse input, lấy actor, gọi service, map lỗi sang status chuẩn kèm `X-Request-ID`.
- Đảm bảo khóa hàng `FOR UPDATE` cho quota, transaction nguyên tử cho thao tác nhiều bảng (Node CRUD, reconnect, import), kiểm tra `version` trả `409 Conflict` khi ghi đè.

## Quy tắc bắt buộc
- Bảo mật thực dụng theo `docs/architecture/SECURITY_MODEL.md` (ownership, private/public, parameterized SQL, không log secret).
- Comment code tiếng Anh chỉ ở logic quan trọng hoặc tham số configurable.
- Viết test tích hợp/contract qua HTTP thật và cập nhật `docs/api/README.md` khi đổi contract.
