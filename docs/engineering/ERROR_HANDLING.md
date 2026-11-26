# Quy ước Xử lý Lỗi (Error Handling)

Nguồn chuẩn: [Đặc tả v1.1 §14.1–§14.2](../product/sources/knowledge_neural_network_specification.md).

## 1. Bảng mã lỗi chuẩn

| HTTP Status | Mã lỗi (`code`) | Khi nào sử dụng |
|---:|---|---|
| 400 | `validation_error` | Dữ liệu đầu vào không hợp lệ, thiếu trường bắt buộc, UUID sai định dạng, self-loop, khác kho. |
| 401 | `unauthorized` | Chưa đăng nhập hoặc phiên/token hết hạn/bị thu hồi. |
| 403 | `forbidden` | Không có quyền trên tài nguyên (ví dụ sửa kho public của người khác, thiếu MCP scope). |
| 404 | `not_found` | Tài nguyên không tồn tại hoặc là kho private của người khác (không tiết lộ sự tồn tại). |
| 409 | `conflict` | Trùng tên chuẩn hóa, vượt quota (1 kho hoặc 50 Node), xung đột `version` (optimistic locking). |
| 415 | `unsupported_media_type` | Sai `Content-Type` yêu cầu. |
| 429 | `rate_limited` | Vượt giới hạn tần suất (auth/OTP/AI/MCP). |
| 500 / 503 | `internal_error` / `service_unavailable` | Lỗi hệ thống hoặc mất kết nối PostgreSQL/AI provider. |

## 2. Cấu trúc phản hồi lỗi

- **API chuẩn `/api/v1` và MCP:** Trả JSON có `code`, `error` (thông điệp tiếng Việt dễ hiểu cho người dùng) và `request_id` (đồng bộ với header `X-Request-ID`).
- **Local Workbench hiện tại:** Trả `{ "error": "<message>" }` kèm header `X-Request-ID` và HTTP status chuẩn tương ứng; khi nâng lên `/api/v1` bổ sung trường `code` ổn định.
- **Nguyên tắc an toàn:** Không trả stack trace, câu SQL thô hoặc secret ra response; ghi chi tiết kỹ thuật vào server log gắn kèm `request_id`.
