# Hợp đồng REST (`/api/v1`) và MCP (`/mcp`)

Nguồn chuẩn nghiệp vụ: [Đặc tả v1.1 §10, §14](../product/sources/knowledge_neural_network_specification.md) và [ERROR_HANDLING.md](../engineering/ERROR_HANDLING.md).

Adapter FastAPI tại `backend/src/knn/interfaces/http/api_v1.py` (tổng 76 route), tài liệu Swagger tương tác tại `http://127.0.0.1:8000/docs`. Mọi lỗi trả `{ "code", "error", "request_id" }` kèm header `X-Request-ID`.

## 1. REST API `/api/v1`

| Nhóm | Method & Path | Quyền | Chức năng |
|---|---|---|---|
| Health | `GET /api/v1/health` | Public | Trạng thái PostgreSQL, Redis, Google OAuth2, `dev_otp` |
| Auth | `POST /api/v1/auth/register`, `verify-email`, `login`, `token`, `refresh`, `logout` | Public / Auth | Đăng ký, OTP email, JWT + OAuth2 Bearer, refresh rotation, logout thu hồi `jti` trên Redis |
| Auth | `POST /api/v1/auth/forgot-password`, `reset-password`, `change-password/request-otp`, `change-password` | Public / Auth | Quên & đổi mật khẩu bằng OTP (thu hồi các phiên khác) |
| OAuth2 | `GET /api/v1/auth/oauth/google/login`, `callback` | Public | Google OAuth 2.0 (cấu hình qua `.env`, state lưu Redis) |
| Profile | `GET/PATCH /api/v1/users/me` | Auth | Hồ sơ cá nhân (`username`, `gender`, `bio`, `gender_public`) |
| Community | `GET /api/v1/community/repositories` | Guest / Auth | Danh sách kho `public` kèm `upvotes` (Redis cache) |
| Community | `GET/PUT/DELETE /api/v1/repositories/{id}/vote`, `POST .../reports` | Auth | Bình chọn ủng hộ một chiều `value=1` / rút phiếu (chặn tự vote), báo cáo kho public vi phạm |
| Community | `GET /api/v1/reviews`, `PUT/DELETE /api/v1/reviews/me` | Public / Auth | Đánh giá ứng dụng 1–5 sao kèm nhận xét |
| Prefs | `GET/PUT /api/v1/repositories/{id}/preferences` | Auth | Lưu `view_mode`, `float_settings`, `layout_json` trong `user_view_preferences` |
| Repo | `GET/POST /api/v1/repositories`, `PUT/DELETE /api/v1/repositories/{id}`, `POST .../clone` | Owner / Admin (kho mẫu) | CRUD kho, đổi `private`/`public`, `home_node_id`, sao chép nguyên tử kho khác (BR-01) |
| Graph | `GET /api/v1/repositories/{id}/snapshot`, `GET .../nodes/search`, `GET .../nodes/{nid}`, `GET .../nodes/{nid}/neighbors` | Owner / Public | Snapshot 2D/3D (Redis cache), tìm kiếm theo tên/alias/brief/category, láng giềng 1–2 bước |
| Graph | `POST .../nodes`, `PUT/DELETE .../nodes/{nid}`, `POST .../nodes/{nid}/auto-link`, `POST .../unlink`, `POST .../nodes/delete-by-category` | Owner / Admin (kho mẫu) | CRUD Node (aliases, sections, N-N categories, manual edges, `new(...)` tạo & liên kết, `[[Node]]`, auto-link, reconnect delete, xóa theo Category, quota 100 Node, `version` 409) |
| Categories | `GET/POST /api/v1/repositories/{id}/categories`, `PATCH/DELETE .../categories/{cid}` | Owner / Public (đọc) | Quản lý Category độc lập (xóa Category không xóa Node) |
| Import/Export | `GET /api/v1/repositories/{id}/export`, `POST .../import`, `POST .../import/csv` | Owner / Public (export) | Export JSON v1.0 sạch secret; Import JSON/CSV có `dry_run` preview + commit nguyên tử + `import_jobs` |
| AI Models | `GET /api/v1/ai/models` | Auth | Danh mục 3 model OpenRouter (`deepseek`, `gpt6_luna`, `haiku_5_5`), các mức `thinking_levels` (`none`/`low`/`medium`/`high`) và hạn mức câu hỏi còn lại trong ngày |
| AI Sessions | `GET/POST /api/v1/repositories/{id}/ai/conversations`, `GET/PATCH/DELETE /api/v1/ai/conversations/{cid}` | Read-access (Owner phiên) | Quản lý phiên trò chuyện AI (tạo mới, đổi tên `<=120` ký tự, cập nhật `model_key`/`thinking_level`, xem lịch sử kèm tổng token/credit, xóa phiên) |
| AI Chat | `POST /api/v1/repositories/{id}/ai/chat` | Read-access | AI Agent OpenRouter đa vòng bám `center_node_id` (2 tool `get_center_and_neighbors` & `create_node` tạo đề xuất BR-17 khi kho cho phép sửa), hạch toán token & `cost_credits`, kiểm tra quota ngày (`429 quota_exceeded`), fallback `grounded_local` |
| Proposals | `GET/POST .../proposals`, `POST .../proposals/{pid}/approve`, `reject` | Owner / Admin (kho mẫu) | Quy trình đề xuất thay đổi (`change_proposals`), kiểm tra `base_versions` và chỉ ghi sau khi chủ kho duyệt (BR-17) |
| MCP Auth | `GET/POST /api/v1/mcp/authorizations`, `DELETE /api/v1/mcp/authorizations/{aid}` | Auth | Cấp/liệt kê/thu hồi token MCP giới hạn theo `repository_id` & `scopes` |
| Admin | `GET/POST /api/v1/admin/statistics(/refresh)`, `GET/PATCH /api/v1/admin/users`, `POST .../sample-repositories`, `GET/PATCH .../reports`, `GET .../audit-logs`, `GET .../import-jobs` | `admin` / `system_admin` | Thống kê `admin_statistics`, khóa/mở user, tạo kho mẫu, xử lý báo cáo (có ẩn kho), xem `audit_logs` & `import_jobs` |

## 2. MCP JSON-RPC 2.0 (`POST /mcp`)

Yêu cầu `Authorization: Bearer <mcp_token>` cấp từ `POST /api/v1/mcp/authorizations`. Hỗ trợ `initialize`, `ping`, `tools/list`, `tools/call`:
- **Đọc:** `get_repository` (`repository:read`), `search_nodes`, `get_node` (`node:read`), `get_neighbors`, `get_graph_context` (`graph:read`).
- **Đề xuất ghi (`proposal:create`, BR-17):** `propose_node`, `propose_node_update`, `propose_edge` — tạo bản nháp trong `change_proposals` chờ chủ kho duyệt, không ghi trực tiếp vào graph; mọi lệnh đều ghi `audit_logs(source='mcp')`.
