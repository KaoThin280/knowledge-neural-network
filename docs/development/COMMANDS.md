# Sổ tay lệnh khởi động, vận hành và kiểm thử hệ thống

> Tài liệu ghi nhận toàn bộ lệnh thường dùng để **khởi động hệ thống**, **quản trị Docker/DB/Redis** và **chạy kiểm thử (test)** cho dự án Knowledge Neural Network (KNN), kèm giải thích chi tiết từng tham số.
>
> **Quy ước thư mục chạy lệnh:** Trừ khi ghi chú khác, hãy mở PowerShell tại thư mục gốc dự án `knowledge-neural-network/`:
> ```powershell
> cd c:\Users\ACER\Desktop\knowledge-neural-project\knowledge-neural-network
> ```

---

## 1. Khởi động & quản lý hệ thống chính (App Stack)

Hệ thống chính chạy qua Docker Compose gồm 4 container:
- `knn-local-db-1` (**PostgreSQL 16** — cơ sở dữ liệu chính)
- `knn-local-redis-1` (**Redis 7** — cache + thu hồi JWT + OAuth2 state)
- `knn-local-api-1` (**FastAPI Backend** tại `http://127.0.0.1:8000`, Swagger `/docs`)
- `knn-local-frontend-1` (**Caddy 2** phục vụ Frontend tĩnh tách riêng tại `http://127.0.0.1:3000` và proxy `/api/*`, `/mcp` sang `api:8000`)

### 1.1. Khởi động nhanh toàn bộ hệ thống (Khuyên dùng)
```powershell
powershell -ExecutionPolicy Bypass -File scripts/start_app.ps1
```
- **Ý nghĩa:** Khởi động tự động toàn bộ stack từ đầu đến khi sẵn sàng. Script sẽ tự thực hiện lần lượt:
  1. Tạo mật khẩu ngẫu nhiên `infra/.db-password` và `infra/.app-db-password` (nếu chưa có).
  2. Tạo tệp `.env` từ `.env.example` và tự sinh `KNN_JWT_SECRET` ngẫu nhiên (nếu chưa có `.env`).
  3. Khởi động `db` (PostgreSQL) và `redis`, đợi cả hai ở trạng thái `healthy`.
  4. Chạy migration DB (`/knn/migrations/apply.sh`).
  5. Tạo/cập nhật role ứng dụng `knn_app` với quyền tối thiểu (SELECT/INSERT/UPDATE/DELETE trên bảng, không dùng superuser `postgres`).
  6. Build và khởi động container `api`, đợi healthcheck `/api/v1/health` trả về OK.
- **Giải thích tham số:**
  - `-ExecutionPolicy Bypass`: Cho phép PowerShell chạy script `.ps1` cục bộ trong phiên hiện tại mà không bị chặn bởi chính sách mặc định của Windows (không làm thay đổi cấu hình bảo mật toàn máy).
  - `-File scripts/start_app.ps1`: Đường dẫn tới script PowerShell cần thực thi.

### 1.2. Các lệnh Docker Compose vận hành hàng ngày

> **Lưu ý tham số chung:** `-f infra/compose.yaml -f infra/compose.app.yaml`
> - `-f <file>`: Chỉ định tệp cấu hình Docker Compose.
> - Ghép 2 tệp vì `infra/compose.yaml` định nghĩa nền tảng `db` (PostgreSQL), còn `infra/compose.app.yaml` mở rộng thêm `redis` và `api`.

| Mục đích | Lệnh chạy | Giải thích tham số & ý nghĩa |
|---|---|---|
| **Xem trạng thái container** | `docker compose -f infra/compose.yaml -f infra/compose.app.yaml ps` | `ps`: Liệt kê các container thuộc stack, trạng thái (`Up`, `healthy`) và cổng đang mở. |
| **Khởi động lại API** (sau khi sửa code Python trong `backend/src/`) | `docker compose -f infra/compose.yaml -f infra/compose.app.yaml restart api` | `restart api`: Khởi động lại riêng container `api` (code được mount trực tiếp từ `backend/src` nên không cần build lại image). |
| **Build lại & chạy lại API** (sau khi sửa `infra/api/requirements.txt` hoặc `Dockerfile`) | `docker compose -f infra/compose.yaml -f infra/compose.app.yaml up -d --build --wait api` | `up`: Tạo/khởi động service.<br>`-d`: Chạy ngầm (detached).<br>`--build`: Build lại Docker image trước khi chạy.<br>`--wait`: Đợi healthcheck báo `healthy` rồi mới trả kết quả.<br>`api`: Chỉ áp dụng cho service `api`. |
| **Xem log API theo thời gian thực** | `docker compose -f infra/compose.yaml -f infra/compose.app.yaml logs -f --tail 100 api` | `logs`: Xem stdout/stderr của container.<br>`-f`: Theo dõi liên tục (follow; bấm `Ctrl+C` để thoát).<br>`--tail 100`: Chỉ hiện 100 dòng gần nhất.<br>`api`: Tên service cần xem log (có thể thay bằng `db` hoặc `redis`). |
| **Tạm dừng toàn bộ stack** (giữ nguyên dữ liệu DB) | `docker compose -f infra/compose.yaml -f infra/compose.app.yaml stop` | `stop`: Dừng các container nhưng không xóa container và giữ nguyên volume dữ liệu. |
| **Gỡ container** (vẫn giữ nguyên dữ liệu DB) | `docker compose -f infra/compose.yaml -f infra/compose.app.yaml down` | `down`: Dừng và xóa các container + mạng nội bộ, **giữ lại** volume `postgres_data`. |
| **Xóa sạch cả dữ liệu DB để làm lại từ đầu** | `docker compose -f infra/compose.yaml -f infra/compose.app.yaml down -v` | `-v` (`--volumes`): **CẢNH BÁO — Xóa cả volume `postgres_data`**, toàn bộ dữ liệu tài khoản/kho/node trong DB local sẽ mất và được tạo lại trắng khi chạy `start_app.ps1`. |

---

## 2. Các lệnh chạy Kiểm thử (Testing & Verification)

### 3.1. Integration Test cốt lõi (`/api/v1` — 6 bộ test)
```powershell
py -3 backend/tests/integration/api_v1_test.py http://127.0.0.1:8000
```
- **Ý nghĩa:** Kiểm thử đầu-cuối (end-to-end) các luồng cốt lõi trên API đang chạy thật:
  1. `test_01_health_and_static_ui`: Kiểm tra `/api/v1/health` (Postgres + Redis) và HTTP 200 của trang chủ `/` cùng toàn bộ 6 tệp tĩnh trong `/assets/`.
  2. `test_02_guest_community_redis_cache_and_auth_guard`: Kiểm tra Guest xem Community, Redis cache hit và chặn Guest tạo kho (401).
  3. `test_03_auth_jwt_oauth2_otp_and_graph_lifecycle`: Đăng ký → xác minh OTP → đăng nhập JWT & OAuth2 `/auth/token` → refresh token → CRUD kho/node/cạnh → logout thu hồi token trên Redis.
  4. `test_04_admin_endpoints_and_rbac`: Phân quyền Admin (thống kê, quản lý kho mẫu, khóa/mở user) và chặn user thường (403).
  5. `test_05_clone_repository_and_quota`: Sao chép kho mẫu sang kho cá nhân & kiểm tra quota 1 kho/user.
  6. `test_06_inline_references_new_and_wikilinks`: Cú pháp `new(...)`, `#new(...)` và `[[Node]]` tự tạo node & liên kết.
- **Giải thích tham số:**
  - `py -3`: Gọi trình thông dịch Python 3 qua Windows Python Launcher.
  - `backend/tests/integration/api_v1_test.py`: Đường dẫn file test.
  - `http://127.0.0.1:8000` *(tham số vị trí `base_url`, bắt buộc)*: Địa chỉ gốc của KNN API đang chạy.
  - `--admin-email <email>` *(tùy chọn, mặc định `admin@knn.local`)*: Email tài khoản admin dùng để test các endpoint quản trị.
  - `--admin-password <pass>` *(tùy chọn, mặc định `Admin12345!`)*: Mật khẩu tài khoản admin tương ứng (truyền vào nếu bạn đổi `KNN_BOOTSTRAP_ADMIN_PASSWORD` trong `.env`).

### 3.2. Integration Test đầy đủ 8 module & MCP Server (7 bộ test)
```powershell
py -3 backend/tests/integration/full_backend_test.py http://127.0.0.1:8000
```
- **Ý nghĩa:** Kiểm thử toàn bộ các tính năng nâng cao của Backend và MCP Server:
  1. `test_01_change_password_otp_flow`: Yêu cầu OTP đổi mật khẩu, đổi mật khẩu và thu hồi phiên cũ.
  2. `test_02_categories_search_neighbors_and_delete_by_category`: CRUD Category, tìm kiếm Node, láng giềng 1–2 bước, xóa Node theo Category (kèm `dry_run`).
  3. `test_03_community_votes_reviews_reports_and_admin_moderation`: Vote `+1/-1`/rút phiếu, chặn tự vote, đánh giá app 1–5 sao, báo cáo vi phạm & Admin duyệt ẩn kho.
  4. `test_04_view_preferences_roundtrip`: Lưu & đọc lại cấu hình hiển thị (`2d`/`3d`, `float_settings`, `layout_json`).
  5. `test_05_export_import_json_and_csv`: Xuất JSON sạch secret, nhập JSON & CSV có `dry_run` preview và ghi `import_jobs`.
  6. `test_06_ai_chat_and_change_proposals_lifecycle`: Trò chuyện AI bám ngữ cảnh đồ thị, tạo/duyệt/từ chối `change_proposals` và kiểm tra xung đột `409` khi `base_versions` cũ.
  7. `test_07_mcp_full_lifecycle_and_audit_logs`: Cấp token MCP → gọi JSON-RPC 2.0 `POST /mcp` (`initialize`, `tools/list`, `tools/call`) → thu hồi token (401) → xác minh `audit_logs`.
- **Tham số:** Giống `api_v1_test.py` (`base_url` bắt buộc, tùy chọn `--admin-email`, `--admin-password`).

### 3.3. Integration Test Bảo mật & Security Hardening (5 bộ test)
```powershell
py -3 backend/tests/integration/security_hardening_test.py http://127.0.0.1:8000 http://127.0.0.1:3000
```
- **Ý nghĩa:** Kiểm thử các lớp bảo vệ ở cả FastAPI API (`:8000`) và Caddy Frontend (`:3000`):
  1. `test_01_api_security_and_rate_limit_headers`: Kiểm tra `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`, `X-RateLimit-Limit`, `X-RateLimit-Remaining`, `X-Request-ID`, và `Cache-Control: no-store` trên route auth.
  2. `test_02_frontend_caddy_security_headers`: Kiểm tra `Content-Security-Policy`, `X-Frame-Options`, `X-Content-Type-Options`, `Referrer-Policy`, `Permissions-Policy` tại Caddy Frontend.
  3. `test_03_payload_too_large_413`: Gửi JSON >512 KB tới endpoint thường và xác nhận API trả `413 Payload Too Large` (`code="payload_too_large"`).
  4. `test_04_auth_rate_limit_429_with_retry_after`: Vượt ngưỡng rate limit nhóm auth bằng IP giả lập `X-Forwarded-For: 198.51.100.99` (không ảnh hưởng `127.0.0.1`) và xác nhận `429 Too Many Requests` kèm `Retry-After`.
  5. `test_05_production_config_disables_docs_and_dev_otp`: Kiểm tra đơn vị `load_settings()` khi `KNN_ENV=production` bắt buộc tắt `enable_docs` và ép `dev_otp=False`.
- **Tham số:** `api_url` (mặc định `http://127.0.0.1:8000`), `frontend_url` (mặc định `http://127.0.0.1:3000`).

### 3.4. Kiểm thử Database Migration & Ràng buộc SQL (DB tạm — an toàn)
```powershell
docker compose -f infra/compose.yaml exec -T db sh /knn/tests/test-db.sh
```
- **Ý nghĩa:** Tạo một database tạm (`knn_test_<timestamp>_<pid>`), chạy lặp migration `apply.sh` 2 lần liên tiếp để kiểm tra tính idempotent (chạy lại không lỗi), chạy toàn bộ bài kiểm tra ràng buộc trong `backend/tests/integration/database.sql`, rồi tự động xóa database tạm (`dropdb`). **Không ảnh hưởng** dữ liệu thật trong DB `knn`.
- **Giải thích tham số:**
  - `exec`: Chạy lệnh bên trong container đang hoạt động.
  - `-T`: Tắt chế độ pseudo-TTY (giúp lệnh chạy ổn định trong script/CI và PowerShell).
  - `db`: Tên service PostgreSQL.
  - `sh /knn/tests/test-db.sh`: Chạy shell script test được mount sẵn trong container `db`.

### 3.4. Kiểm tra cú pháp JavaScript Frontend (ES Modules)
```powershell
node --check frontend/app/api.js
node --check frontend/app/graph.js
node --check frontend/app/ai_panel.js
node --check frontend/app/account_io.js
node --check frontend/app/app.js
```
- **Ý nghĩa:** Kiểm tra nhanh lỗi cú pháp (syntax error) của toàn bộ 5 file ES module thuộc Frontend Production mà không cần chạy trình duyệt.
- **Giải thích tham số:**
  - `--check`: Cờ của Node.js yêu cầu chỉ phân tích cú pháp (parse) tệp JS mà **không thực thi** code bên trong. Exit code `0` là hợp lệ.

### 3.5. Kiểm tra liên kết tài liệu & cấu trúc Skills
```powershell
py -3 scripts/check_docs.py
```
- **Ý nghĩa:** Quét toàn bộ file Markdown (`.md`) trong dự án để phát hiện liên kết nội bộ bị hỏng (broken links) và kiểm tra phần đầu (frontmatter/header) của các skill trong `.agents/skills/`. Không cần truyền tham số.

### 3.6. Kiểm tra ranh giới kiến trúc module Backend
```powershell
py -3 scripts/check_architecture.py
```
- **Ý nghĩa:** Kiểm tra quy tắc import giữa các module trong `backend/src/knn/` (đảm bảo không import chéo sai kiến trúc Modular Monolith). Không cần truyền tham số.

### 2.7. Lệnh chạy gộp toàn bộ kiểm thử chuẩn (PowerShell)
Dùng trước khi commit hoặc sau mỗi đợt chỉnh sửa lớn:
```powershell
$ErrorActionPreference = 'Stop'
py -3 backend/tests/integration/api_v1_test.py http://127.0.0.1:8000
py -3 backend/tests/integration/full_backend_test.py http://127.0.0.1:8000
py -3 backend/tests/integration/security_hardening_test.py http://127.0.0.1:8000 http://127.0.0.1:3000
docker compose -f infra/compose.yaml exec -T db sh /knn/tests/test-db.sh
py -3 scripts/check_docs.py
py -3 scripts/check_architecture.py
```
- **Giải thích:** `$ErrorActionPreference = 'Stop'` buộc PowerShell dừng ngay nếu có lệnh lỗi (tương tự `set -e` trên Linux).

---

## 4. Thao tác nhanh với PostgreSQL & Redis khi gỡ lỗi

| Mục đích | Lệnh chạy | Giải thích tham số |
|---|---|---|
| **Mở dòng lệnh `psql` vào DB chính** | `docker compose -f infra/compose.yaml exec db psql -U postgres -d knn` | `-U postgres`: Đăng nhập bằng user `postgres`.<br>`-d knn`: Chọn database `knn`. |
| **Chạy lại migration thủ công** | `docker compose -f infra/compose.yaml exec -T db sh /knn/migrations/apply.sh` | Áp dụng các file SQL mới trong `backend/migrations/` vào DB `knn`. |
| **Kiểm tra Redis đang sống** | `docker compose -f infra/compose.yaml -f infra/compose.app.yaml exec -T redis redis-cli ping` | Trả về `PONG` nếu Redis hoạt động bình thường. |
| **Xóa sạch cache Redis** (giữ nguyên DB) | `docker compose -f infra/compose.yaml -f infra/compose.app.yaml exec -T redis redis-cli flushdb` | `flushdb`: Xóa toàn bộ key cache & phiên tạm trong Redis DB 0 (user đang đăng nhập sẽ cần đăng nhập lại nếu đang dùng token cũ đã cache). |

---

## 5. Các biến cấu hình quan trọng trong `.env`

Tệp `.env` nằm tại thư mục gốc `knowledge-neural-network/.env` (được tạo từ `.env.example`, **không commit lên Git**). Sau khi sửa `.env`, chạy lại lệnh `up -d api` hoặc `scripts/start_app.ps1` để áp dụng:

| Biến môi trường | Mặc định local | Ý nghĩa |
|---|---|---|
| `KNN_API_PORT` | `8000` | Cổng HTTP Backend API trên máy local (`127.0.0.1:<port>`). |
| `KNN_FRONTEND_PORT` | `3000` | Cổng HTTP Frontend Caddy trên máy local (`127.0.0.1:<port>`). |
| `KNN_JWT_SECRET` | *(tự sinh ngẫu nhiên)* | Khóa bí mật ký JWT Access/Refresh token. |
| `KNN_NODE_QUOTA` | `100` | Giới hạn số Node tối đa cho mỗi kho tri thức. |
| `KNN_DEV_OTP` | `true` | Khi `true`, API trả về trường `dev_otp` trong phản hồi để test đăng ký/đổi mật khẩu không cần SMTP thật. **Production (`KNN_ENV=production`) tự động ép `false`.** |
| `KNN_ENV` | `development` | Chế độ môi trường (`development` / `production`). Khi đặt `production`, hệ thống tự tắt Swagger `/docs` và ép `dev_otp=False`. |
| `KNN_ENABLE_DOCS` | `true` (dev) / `false` (prod) | Bật/tắt Swagger UI (`/docs`, `/redoc`, `/openapi.json`). |
| `KNN_MAX_JSON_BODY_BYTES` | `524288` (512 KB) | Giới hạn kích thước request JSON thông thường (trả `413` nếu vượt). |
| `KNN_MAX_IMPORT_BODY_BYTES` | `5242880` (5 MB) | Giới hạn kích thước request cho `/import/json` và `/import/csv` (trả `413` nếu vượt). |
| `KNN_RATE_LIMIT_ENABLED` | `true` | Bật/tắt middleware giới hạn tần suất (Rate Limit trên Redis). |
| `KNN_RL_AUTH_PER_MIN` / `AI` / `IMPORT` / `GENERAL` | `45` / `30` / `15` / `300` | Ngưỡng số request mỗi phút theo IP cho từng nhóm endpoint (trả `429` + `Retry-After` khi vượt). |
| `KNN_ADMIN_EMAIL` | `admin@knn.local` | Email tài khoản `system_admin` mặc định tạo khi khởi động API. |
| `KNN_ADMIN_PASSWORD` | `Admin12345!` | Mật khẩu tài khoản `system_admin` mặc định. |
| `KNN_LLM_API_KEY` | *(trống)* | API key gọi LLM ngoài cho Trợ lý AI; nếu để trống, hệ thống dùng bộ trả lời cục bộ bám ngữ cảnh đồ thị. |
| `KNN_GOOGLE_CLIENT_ID` / `SECRET` | *(trống)* | Thông tin Google OAuth 2.0 (chỉ kích hoạt khi có domain HTTPS production). |
