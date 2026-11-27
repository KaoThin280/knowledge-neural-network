# Hiện trạng dự án · 27/11/2026

Cụm zoom nằm ngay dưới Cài đặt UI. Nút Trợ lý AI nằm ở góc dưới bên phải đồ thị.

Nút **Node trung tâm** trên thanh công cụ và mục **Về Node trung tâm** trong menu chuột phải đưa về node trung tâm mặc định của kho.

Logo Knowledge Orbit dùng cùng biểu tượng với favicon. Home nằm ngoài vùng cuộn ngang của thanh công cụ, đưa khách đến Cộng đồng và người đăng nhập về kho cá nhân. Hai bảng cạnh đồ thị có thể thu/mở độc lập trên desktop và mở dạng ngăn trượt trên mobile.

Khi màn hình nằm ngang và rộng tối đa 960 px, giao diện ẩn hàng thống kê cụm trên đồ thị để dành chỗ cho các node.

Frontend local chạy ở cổng 3000. HTML và module JavaScript trả `Cache-Control: no-cache` qua Caddy. Root của API ở cổng 8000 trả JSON.

Đồ thị 2D và 3D cho chỉnh kích thước node từ 20% đến 150% và zoom từ 75% đến 200%. Chỉ báo giữa hai nút zoom lấy góc nhìn mặc định của từng chế độ làm 100%. Ở 2D đây là mức tự căn vừa kho.

Hai thao tác theo phân loại (xóa node và hủy liên kết) dùng danh sách chọn cuộn trong hộp thoại trên cả mobile và desktop.

Frontend dùng chung giao diện web cho desktop và mobile. Trên màn hình nhỏ, công cụ đồ thị mở theo yêu cầu; điều hướng chính ở cạnh dưới hoặc trên thanh đầu khi màn hình ngang đủ rộng.

> Tài liệu này kết hợp với [đặc tả gốc v1.1](../product/sources/knowledge_neural_network_specification.md) là điểm khởi đầu bắt buộc cho mọi phiên chat phát triển (Codex, Claude Code, Antigravity).

## 1. Thành phần đã hoàn thiện & đang chạy (`http://127.0.0.1:3000` Frontend · `http://127.0.0.1:8000` API)

- Caddy phục vụ JS/CSS ở cả đường dẫn gốc và `/assets/`. Kiểm tra cổng 3000 ngày 26/11/2026 bằng Edge với phiên khách hiển thị 2 kho và 51/51 node ở kho mở đầu.

- **Backend Modular Monolith hoàn chỉnh (`knn-local-api-1`, FastAPI — 76 routes, Swagger `/docs`):**
  - **`identity`:** Đăng ký, xác minh Email OTP, đăng nhập JWT + OAuth2 `/auth/token`, refresh rotation, logout thu hồi `jti` trên Redis, quên & đổi mật khẩu OTP, Google OAuth2 (cấu hình `.env`), hồ sơ `users/me`, bootstrap `system_admin`.
  - **`repositories`:** CRUD kho, `private`/`public`, `home_node_id`, quota 1 kho (`user`) / không giới hạn kho mẫu (`admin`), sao chép kho (`POST .../clone`), thống kê vote trên Community (Redis cache).
  - **`knowledge_graph`:** Snapshot 2D/3D (Redis cache), Node CRUD (aliases, sections, N-N categories, manual edges, `new(...)` tạo & liên kết, `[[Node]]`, auto-link, reconnect delete, bulk unlink, xóa theo Category), Category CRUD độc lập, tìm kiếm Node & láng giềng 1–2 bước, quota **100 Node/kho** (`KNN_NODE_QUOTA`), optimistic `version`.
  - **`community`:** Bình chọn ủng hộ một chiều (**upvote-only**: bật/tắt upvote, chặn tự vote; mỗi kho chỉ lưu và hiển thị số lượt `upvotes`), đánh giá app 1–5 sao, báo cáo vi phạm, lưu tùy chọn hiển thị (`user_view_preferences`).
  - **`import_export`:** Export JSON v1.0 sạch secret; Import JSON & CSV có `dry_run` preview, commit nguyên tử và ghi `import_jobs`.
  - **`ai`:** AI Agent tích hợp **OpenRouter** (`OPENROUTER_API_KEY`, fallback `KNN_LLM_API_KEY` và `grounded_local` khi chưa cấu hình khóa), hỗ trợ 3 model (`deepseek` 10 câu/ngày mặc định, `gpt6_luna` 3 câu/ngày, `haiku_5_5` 3 câu/ngày) kiểm soát hạn mức trên bảng `ai_daily_usage` có khóa hàng `users FOR UPDATE`, tùy chỉnh mức suy luận `thinking_level` (`none`/`low`/`medium`/`high` kèm tự động thử lại nếu model không hỗ trợ `reasoning`), vòng lặp 2 tool (`get_center_and_neighbors` đọc Node tâm + tối đa 5 láng giềng, `create_node` tạo bản nháp `change_proposals` theo `BR-17` trên kho có quyền sửa), CRUD phiên hội thoại (`ai_conversations`) tự đặt tiêu đề, và hạch toán chi tiết token + `cost_credits` (`numeric(18,8)`) trên từng lượt `ai_messages`.
  - **`mcp_access` & MCP Server (`POST /mcp`):** Cấp/thu hồi token theo `repository_id` + `scopes`; JSON-RPC 2.0 (`initialize`, `tools/list`, `tools/call`) cung cấp 8 tool đọc & đề xuất ghi gọi chung application services và ghi `audit_logs`.
  - **`administration`:** Thống kê `admin_statistics`, khóa/mở user, quản lý kho mẫu, xử lý `reports` (có ẩn kho vi phạm), xem `audit_logs` và `import_jobs`.
- **PostgreSQL 16 (`knn-local-db-1`, 23 bảng `001_baseline` + `002_upvote_only` + `003_ai_agent_sessions_usage`) & Redis 7 (`knn-local-redis-1`).**
- **Frontend Production Knowledge Orbit 2D/3D (`frontend/app/`):** ES modules thuần (`index.html`, `styles.css`, `api.js`, `graph.js`, `markdown_renderer.js`, `ai_panel.js`, `account_io.js`, `app.js`) tách cấu hình `API_BASE` sẵn sàng deploy tĩnh (Vercel/Cloudflare/Nginx) và kết nối đủ 8 module `/api/v1` cho Guest, User và Admin:
  - Trong **Cài đặt UI → Kiểu đồ thị**, hai chế độ 2D/3D dùng nhãn **Chi tiết** (`orbit`) và **Đơn giản** (`obsidian`). Giao diện đã gỡ thẻ HUD `modeTag`/`cacheTag`, dùng thanh cuộn mảnh `5px`, hỗ trợ hover làm sáng bậc 1 + nổi bật toàn bộ Node có chung phân loại (đa phân loại N–N, màu gốc theo phân loại chính đầu tiên), click trực tiếp vào Node mở ngay bảng thông tin chi tiết (`#nodeSheet` mở rộng +30% rộng / +50% cao), `@` autocomplete, `new(...)`, hover tham chiếu, nút `+ Thêm nội dung`, ô tìm kiếm Node cần liên kết, nút thu gọn/mở rộng Danh sách Node & Chú giải màu Category, tự động xem trước danh sách Node bị tác động (không còn nút `dry_run` thủ công) khi xóa theo Category/hủy liên kết hàng loạt, và sao chép kho.
  - **Cộng đồng:** Bình chọn ủng hộ (`▲ upvotes`, bấm lại để rút), badge điểm đánh giá ứng dụng, nút `⚑ Báo cáo` kho vi phạm.
  - **Trợ lý AI & Đề xuất (`ai_panel.js`, `markdown_renderer.js`):** Quản lý đa phiên trò chuyện (`+ Mới`, `✎ Đổi tên`, `🗑 Xóa` inline không dùng `window.prompt`), nút `⤢ Mở rộng` / `⤡ Thu gọn` chiều rộng ngăn kéo AI (`~680px` trên desktop, lưu `localStorage`, tự co toàn màn hình trên mobile), dải tổng kết token & credit theo phiên, bộ chọn Model (hiển thị hạn mức còn lại trong ngày, tự khóa model hết lượt) & mức `Thinking` (`Tắt`/`Thấp`/`Trung bình`/`Cao`), pill `◎ Tâm hiện tại` đồng bộ theo Node đang chọn trên đồ thị; bộ dựng DOM thuần 100% Zero-`innerHTML` hiển thị phân tách trực quan tiêu đề `#`–`######`, đường kẻ ngang, danh sách lồng nhau nhiều cấp & checklist, trích dẫn & hộp Callout (`[!NOTE]`, `[!TIP]`, `[!IMPORTANT]`, `[!WARNING]`, `[!CAUTION]`), thẻ khối mã `.ai-code-card` (nhãn ngôn ngữ, số dòng, tô màu cú pháp DOM span, nút `📋 Sao chép`), thẻ bảng dữ liệu GFM `.ai-table-card` (căn lề cột, cuộn ngang, nút `📋 Chép TSV/CSV`), chip `[[Tên Node]]` bấm chuyển tâm đồ thị, liên kết ngoài chỉ mở `http(s)://` an toàn, nút chuyển đổi `Thô` / `Định dạng` và `📋 Chép` trên từng tin nhắn trợ lý, badge công cụ (`🛠 Node tâm & 5 láng giềng`, `🛠 Tạo Node`), footer token/credit chính xác tới 8 chữ số thập phân, click chip `referenced_nodes` chuyển tâm, và thẻ `✓ Duyệt & Tạo Node` / `✕ Từ chối` ngay trong tin nhắn đồng bộ với tab `✎ Đề xuất` (`BR-17`).
  - **Import / Export & Tài khoản (`account_io.js`):** Xuất JSON, nhập JSON/CSV có xem trước `dry_run`; hộp thoại tài khoản 4 tab (Hồ sơ, Đổi mật khẩu OTP, Đánh giá app 1–5 sao, Quản lý Token MCP cấp/sao chép/thu hồi).
  - **Quản trị Admin 3 tab:** Tổng quan & Người dùng, Duyệt Báo cáo (xử lý & ẩn kho), Nhật ký hệ thống (`audit_logs` & `import_jobs`).
  - **Responsive Mobile/Tablet & Touch (`frontend/app/`):** Bố cục tự thích ứng `<= 1024px` / `<= 960px` / `<= 768px` / `<= 480px`, chuyển 2 panel trái/phải thành slide-in drawers có backdrop trên màn hình nhỏ, hỗ trợ 2-finger pinch-to-zoom trên canvas 2D/3D, và tuân thủ tuyệt đối Zero-`innerHTML`.
- **Dữ liệu 4 kho tri thức mẫu cộng đồng (`backend/data/community_repos/` & `scripts/seed_community_repos.py`):** Đã chuẩn hóa theo JSON schema v1.0 và nạp công khai (`is_sample=true`, `visibility=public`) lên Cộng đồng qua script idempotent `scripts/seed_community_repos.py` (hỗ trợ `--replace`, `dry_run` trước khi import): **English** (40 node, 9 phân loại, 65 cạnh), **Excel** (40 node, 8 phân loại, 81 cạnh), **Dinh dưỡng và nấu ăn** (38 node, 7 phân loại, 90 cạnh) và **Knowledge Orbit** (34 node, 7 phân loại, 71 cạnh — giới thiệu sản phẩm hướng người dùng, không chứa chi tiết kỹ thuật/bảo mật nội bộ).
- **Bảo mật & Hardening (API, Caddy, Vercel):** Rate limit theo nhóm endpoint trên Redis (`KNN_RL_AUTH_PER_MIN`, `KNN_RL_AI_PER_MIN`, `KNN_RL_IMPORT_PER_MIN`, `KNN_RL_GENERAL_PER_MIN`), giới hạn kích thước request (`512 KB` JSON / `5 MB` Import trả `413`), đầy đủ Security Headers & CSP trên FastAPI/Caddy/Vercel, và fail-safe `KNN_ENV=production` tắt `/docs` & ép `dev_otp=False`. Xem phân tích chi tiết tại [SECURITY_HARDENING.md](../architecture/SECURITY_HARDENING.md).
- **Tách luồng Dev/Test – GitHub – Production:** Tài liệu hóa đầy đủ tại [PROJECT_STRUCTURE.md](../architecture/PROJECT_STRUCTURE.md).
- **Sổ tay lệnh khởi động, vận hành & chạy test:** Xem chi tiết tham số và ý nghĩa từng lệnh tại [COMMANDS.md](./COMMANDS.md).

## 2. Kết quả kiểm thử xác minh (27/11/2026)

| Lệnh chạy (từ `knowledge-neural-network/`) | Kết quả thật |
|---|---|
| `py -3 backend/tests/integration/api_v1_test.py http://127.0.0.1:8000` | Đạt — 6/6 test suite (health + service info, Guest+Redis, Auth/OTP/JWT/OAuth2 + Graph CRUD, Admin, Clone kho, Inline refs `new()`/`[[...]]`). |
| `py -3 backend/tests/integration/full_backend_test.py http://127.0.0.1:8000` | Đạt — 8/8 test suite (change-password OTP, categories/search/neighbors/delete-by-category, voting/reviews/reports/admin, view prefs, JSON/CSV import-export, AI models/session CRUD/OpenRouter chat `deepseek` `thinking_level=low` + proposals approve/409/reject, MCP JSON-RPC + revoke + audit logs, và unit suite 2 AI agent tools + multi-turn loop + quota `429`). |
| `py -3 backend/tests/integration/security_hardening_test.py http://127.0.0.1:8000 http://127.0.0.1:3000` | Đạt — 5/5 test suite (API security & rate-limit headers + `Cache-Control: no-store`, Caddy CSP & security headers, `413 Payload Too Large` >512 KB, `429 Too Many Requests` + `Retry-After` qua IP tách biệt, và unit check `KNN_ENV=production` tắt `enable_docs` & `dev_otp`). |
| `py -3 frontend/tests/test_frontend_http.py` | Đạt — 3/3 test suite (Caddy phục vụ đủ 7 tệp tĩnh JS/CSS gồm `markdown_renderer.js` & `ai_panel.js` ở cả `/` và `/assets/` với đúng MIME type, trả `404` cho module thiếu và proxy `/api/v1`). |
| `node --check frontend/app/*.js` | Đạt — 6/6 file ES module (`api.js`, `graph.js`, `markdown_renderer.js`, `ai_panel.js`, `account_io.js`, `app.js`) hợp lệ, 0 lỗi cú pháp, 100% Zero-`innerHTML` và vượt qua bộ kiểm thử DOM/GFM/XSS. |
| `docker compose -f infra/compose.yaml exec -T db sh /knn/tests/test-db.sh` | Đạt — migration `001`–`003` chạy lặp idempotent & kiểm tra ràng buộc DB tạm. |
| `py -3 scripts/check_docs.py` & `py -3 scripts/check_architecture.py` | Đạt — kiểm tra toàn bộ Markdown, skills và ranh giới kiến trúc Modular Monolith. |

## 3. Hạng mục mở rộng / hạ tầng production tiếp theo

- Hạ tầng production (cần domain/chứng nhận/credential): Reverse proxy **HTTPS/TLS (SSL)** cho domain thật, kích hoạt **Google OAuth 2.0** production, cấu hình **SMTP** gửi email OTP thật, gắn **LLM API key** thật cho AI chat, và cấu hình **backup PostgreSQL ngoài VPS** (S3/R2).
- Bổ sung Playwright E2E nếu cần kiểm thử tự động giao diện đa kích thước màn hình trước khi release, và cân nhắc chuyển Refresh Token sang `HttpOnly; Secure; SameSite=Lax` cookie ở Giai đoạn 2 Production mở rộng.
