# Changelog

## 2026-11-27 · Hiển thị Rich Markdown, Thẻ Code, Bảng dữ liệu & Chế độ mở rộng cho Trợ lý AI

- **Bộ dựng Rich Markdown & Khối dữ liệu (`frontend/app/markdown_renderer.js`):**
  - Xây dựng ES module thuần DOM (`createElement` / `createTextNode`, tuyệt đối 100% Zero-`innerHTML` / `outerHTML` / `insertAdjacentHTML`).
  - Hỗ trợ thẻ khối mã `.ai-code-card` (fenced ` ```lang ` / `~~~` kể cả khối chưa đóng cuối tin, nhãn ngôn ngữ, đếm số dòng khi `> 5` dòng, tô màu cú pháp DOM span `.tok-kw`/`.tok-str`/`.tok-num`/`.tok-cmt` bảo toàn chính xác `textContent`, nút `📋 Sao chép` → `✓ Đã chép`).
  - Hỗ trợ thẻ bảng dữ liệu GFM `.ai-table-card` (căn lề `left`/`center`/`right`, xử lý `\|`, inline backtick & `[[Node|Alias]]` trong ô, cuộn ngang `.ai-table-scroll`, thanh tiêu đề `Bảng dữ liệu · N hàng` và nút `📋 Chép TSV/CSV`).
  - Hỗ trợ tiêu đề `#`–`######`, đường phân cách `---`/`***`/`___`, danh sách lồng nhau nhiều cấp (`ul`/`ol`) & task list (`- [ ]`/`- [x]`), blockquote & hộp Callout kiểu GitHub (`[!NOTE]`, `[!TIP]`, `[!IMPORTANT]`, `[!WARNING]`, `[!CAUTION]`), định dạng inline (`**đậm**`, `*nghiêng*`, `***đậm nghiêng***`, `~~gạch ngang~~`, `` `code` ``, giữ nguyên dấu `_` trong tên biến), chip tham chiếu `[[Tên Node]]` nhảy trực tiếp tới Node trên đồ thị, và lọc cứng liên kết ngoài chỉ nhận `http://` / `https://` (`rel="noopener noreferrer"`, vô hiệu hóa `javascript:` / `data:` / `vbscript:` thành văn bản thuần).
- **Điều khiển tin nhắn & Mở rộng ngăn kéo AI (`frontend/app/ai_panel.js`, `frontend/app/styles.css`):**
  - Bổ sung trên mỗi tin nhắn trợ lý nút chuyển đổi **`Thô` / `Định dạng`** (`<pre class="ai-msg-raw">` vs `.ai-rich-body`) và nút **`📋 Chép`** sao chép nhanh toàn bộ phản hồi.
  - Bổ sung trên thanh đầu `.ai-drawer-head` nút **`⤢ Mở rộng` / `⤡ Thu gọn`** bật/tắt `.ai-drawer.wide` (`min(680px, 96vw)` trên desktop, lưu `localStorage`, tự co giãn toàn chiều ngang trên mobile).
- **Kiểm thử xác minh (`frontend/tests/test_frontend_http.py`):** Mở rộng kiểm tra HTTP/MIME cho `markdown_renderer.js` trên Caddy `:3000` (**3/3 OK**), `security_hardening_test.py` **5/5 OK**, `node --check frontend/app/*.js` **6/6 OK**, vượt qua kiểm thử GFM thực tế + chống XSS (`<script>`, `<img onerror>`, `javascript:`) + biên ký tự đơn inline, `check_docs.py` & `check_architecture.py` **Đạt**.

## 2026-11-27 · Nâng cấp AI Agent OpenRouter, Quản lý phiên chat, Quota ngày & Công cụ đồ thị

- **Database (`backend/migrations/003_ai_agent_sessions_usage.sql`, `backend/tests/integration/database.sql`):**
  - Mở rộng idempotent bảng `ai_conversations` (`title`, `model_key`, `thinking_level`, `updated_at` kèm backfill từ `created_at` và chỉ mục `ai_conversations_repo_user_updated_idx`).
  - Mở rộng bảng `ai_messages` lưu vết `model_id`, `thinking_level`, `prompt_tokens`, `completion_tokens`, `reasoning_tokens`, `total_tokens`, `cost_credits numeric(18,8)`, `tool_calls`, `referenced_nodes`, `proposals`.
  - Tạo bảng mới `ai_daily_usage` (khóa chính `(user_id, usage_date, model_key)`, `CHECK >= 0`, `ON DELETE CASCADE`) và cấp quyền cho role `knn_app`.
- **Backend AI Agent & OpenRouter (`config.py`, `.env.example`, `modules/ai/service.py`, `interfaces/http/api_v1.py`):**
  - Bổ sung cấu hình `OPENROUTER_API_KEY` (fallback `KNN_LLM_API_KEY`), `OPENROUTER_API_BASE`, `OPENROUTER_DEEPSEEK` (`10` câu/ngày, mặc định), `OPENROUTER_GPT6_LUNA` (`3` câu/ngày), `OPENROUTER_ANTHROPIC_HAIKY_5-5` / `OPENROUTER_ANTHROPIC_HAIKU_5_5` (`3` câu/ngày), `LLM_TIMEOUT`.
  - Mở các endpoint `GET /api/v1/ai/models` và CRUD phiên chat `POST .../ai/conversations`, `PATCH /api/v1/ai/conversations/{id}`, `DELETE /api/v1/ai/conversations/{id}` bên cạnh `GET` danh sách/chi tiết và `POST .../ai/chat`.
  - Triển khai vòng lặp OpenRouter multi-turn (`MAX_TOOL_ROUNDS = 4`) kèm `reasoning.effort` (`none`/`low`/`medium`/`high`, tự động retry không kèm `reasoning` nếu model trả `400/422`), hạch toán cộng dồn token & `Decimal` credit (có fallback `/generation?id=...`), khóa hàng `users FOR UPDATE` kiểm tra hạn mức ngày (`429 quota_exceeded`), đảm bảo thứ tự tin nhắn `user` → `assistant` bằng `clock_timestamp()`, và cung cấp 2 tool: `get_center_and_neighbors` (Node tâm + tối đa 5 láng giềng) & `create_node` (tạo đề xuất nháp `BR-17`, chặn kho chỉ đọc `403`).
- **Frontend Drawer Trợ lý AI (`frontend/app/ai_panel.js`, `frontend/app/styles.css`):**
  - Tuân thủ 100% Zero-`innerHTML` (`el()` + `textContent`), thêm thanh chọn phiên kèm thao tác inline `+ Mới`, `✎ Đổi tên`, `🗑 Xóa` và dải tổng token/credit của phiên.
  - Thêm bộ chọn Model hiển thị quota còn lại trong ngày, bộ chọn mức `Thinking`, pill `◎ Tâm hiện tại` bám `activeNodeId`, badge công cụ đã gọi, footer token/credit định dạng tới 8 số lẻ thập phân và thẻ duyệt/từ chối đề xuất `create_node` ngay dưới tin nhắn trợ lý.
- **Kiểm thử xác minh:** `test-db.sh` **Đạt**, `api_v1_test.py` **6/6 OK**, `full_backend_test.py` **8/8 OK** (bao gồm smoke test OpenRouter thật với `deepseek` + `thinking_level="low"` ghi nhận token & credit thực tế, CRUD phiên chat và unit suite 2 tool + vòng lặp đa bước + quota `429`), `security_hardening_test.py` **5/5 OK**, `node --check frontend/app/*.js` **5/5 OK**, `check_architecture.py` & `check_docs.py` **Đạt**.

## 2026-11-27 · Đổi vị trí zoom và Trợ lý AI

Chuyển cụm zoom xuống dưới Cài đặt UI và đặt nút Trợ lý AI vào góc dưới bên phải đồ thị. Đã kiểm tra vị trí và thao tác trên Edge ở ba kích thước. [Bàn giao](handoffs/graph-control-placement.md).

## 2026-11-27 · Đổi nhãn điều hướng node trung tâm

Thanh công cụ hiển thị **Node trung tâm** và menu chuột phải hiển thị **Về Node trung tâm**. Đã đối chiếu nhãn và đích điều hướng trong mã nguồn.

## 2026-11-27 · Nút Home và thu/mở bảng đồ thị

Thêm favicon, Home theo trạng thái đăng nhập và hai nút thu/mở bảng. Edge trên localhost đã xác minh canvas đổi kích thước, Home đứng yên khi cuộn thanh công cụ ở 1100×800, favicon tải được và hai ngăn mobile mở được ở 390×844. Đã thử điều hướng khách và phiên người dùng mô phỏng. [Bàn giao](handoffs/home-panels.md).

## 2026-11-27 · Ẩn thống kê cụm trên điện thoại ngang

Ẩn cả hàng ba nhãn thống kê đồ thị ở chiều ngang trong breakpoint mobile. Đã kiểm tra bằng Edge tại cổng 3000 ở 800×360, 640×360, 360×800 và 1440×900. [Kết quả theo kích thước](handoffs/landscape-graph-stats.md).

## 2026-11-27 · Chuyển cơ chế bình chọn sang chỉ hỗ trợ Upvote (Upvote-only)

- **Database (`backend/migrations/002_upvote_only.sql`):** Xóa các lượt downvote cũ (nếu có), siết ràng buộc `repository_votes` chỉ chấp nhận `value = 1` (`DEFAULT 1`, `CHECK (value = 1)`), bỏ cột `downvote_count` trong `admin_statistics` và cập nhật hàm `refresh_admin_statistics()`.
- **Backend (`repositories/service.py`, `community/service.py`, `interfaces/http/api_v1.py`):** Mỗi kho chỉ đếm và trả về `upvotes` (gỡ `downvotes` và `support_ratio`); `PUT /api/v1/repositories/{id}/vote` từ chối giá trị khác `1` với `400`, giữ `DELETE` để rút lượt ủng hộ và trả kèm `upvoted: bool`.
- **Frontend (`frontend/app/app.js`, `styles.css`):** Gỡ nút downvote (`▼`) và tỷ lệ `% ủng hộ`, chỉ còn 1 nút `▲ <upvotes>` bật/tắt ủng hộ kèm nhãn `<n> lượt ủng hộ` trên thanh kho và danh sách Cộng đồng.
- **Kiểm thử:** Cập nhật `backend/tests/integration/database.sql` và `backend/tests/integration/full_backend_test.py` kiểm tra chặn downvote ở cả tầng DB (`check_violation`) lẫn API (`400`).

## 2026-11-27 · Bổ sung 4 kho tri thức cộng đồng & script nạp mẫu `seed_community_repos.py`

- **4 kho tri thức mẫu cộng đồng (`backend/data/community_repos/`):** Chuẩn hóa theo JSON schema `1.0`, có `home_node_ref`, đa phân loại và đồ thị liên thông đầy đủ:
  - **English** (`english.json`): 40 node, 9 phân loại, 65 cạnh (thì ngữ pháp, tiền tố/hậu tố `Pre-`/`Re-`/`Un-`/`-tion`/`-ment` liên kết từ vựng, thành ngữ, phương pháp học).
  - **Excel** (`excel.json`): 40 node, 8 phân loại, 81 cạnh (20 hàm trọng tâm đủ 4 mục Khái niệm, Ý nghĩa, Cú pháp & Cách sử dụng, Ví dụ cụ thể).
  - **Dinh dưỡng và nấu ăn** (`nutrition_cooking.json`): 38 node, 7 phân loại, 90 cạnh (dinh dưỡng đa lượng/vi lượng, kỹ thuật nấu ăn, công thức món ăn & an toàn thực phẩm).
  - **Knowledge Orbit** (`knowledge_orbit.json`): 34 node, 7 phân loại, 71 cạnh (giới thiệu hệ thống & tính năng ở mức người dùng, không chứa chi tiết SQL/bảng DB/biến môi trường/cổng/thuật toán nội bộ).
- **Script nạp dữ liệu mẫu (`scripts/seed_community_repos.py`):** Python 3 stdlib thuần, đăng nhập admin qua `/api/v1/auth/login`, hỗ trợ idempotent (bỏ qua kho trùng tên hoặc `--replace` để nạp lại), tạo kho mẫu công khai qua `/api/v1/admin/sample-repositories`, chạy kiểm tra `dry_run=true` trước khi import nguyên tử qua `/api/v1/repositories/{id}/import`.
- **Xác minh:** Đã chạy `py -3 scripts/seed_community_repos.py --replace` trên API local `http://127.0.0.1:8000`; xác minh `GET /api/v1/community/repositories` hiển thị đủ 4 kho mẫu và `GET /api/v1/repositories/{id}/snapshot` trả 200 với `home_node_id` hợp lệ; `py -3 scripts/check_docs.py` đạt.

## 2026-11-27 · Sửa tên tiếng Việt Google OAuth & Bổ sung SMTP Mailer (Gmail App Password)

- **Google OAuth Unicode username (`backend/src/knn/modules/identity/service.py`):** Gỡ regex ASCII `[^a-zA-Z0-9_.-]+` làm mất dấu tiếng Việt (`Thịnh Nguyễn` → `Th_nh_Nguy_n`); giữ nguyên tên hiển thị UTF-8 từ Google profile (chuẩn hóa khoảng trắng, giới hạn 32 ký tự).
- **SMTP Mailer (`backend/src/knn/infrastructure/email/smtp_mailer.py`, `config.py`, `api_v1.py`, `.env.example`):** Bổ sung gửi email OTP thật qua SMTP (hỗ trợ Gmail App Password STARTTLS cổng `587` & SSL cổng `465`, tự động bỏ khoảng trắng trong App Password, tự bỏ qua địa chỉ `.local` khi chạy test tự động, hiển thị `smtp_enabled` tại `/api/v1/health`).

## 2026-11-27 · Tinh chỉnh UX đồ thị, đa phân loại, tìm kiếm liên kết & xem trước tự động

- **Đồ thị & HUD (`frontend/app/graph.js`, `index.html`, `styles.css`, `app.js`):**
  - Xóa 2 thẻ HUD `HYPERBOLIC · POINCARÉ-INSPIRED` / `KNOWLEDGE ATLAS · 2D` và `Redis: HIT/MISS`.
  - Hỗ trợ highlight đa phân loại khi rê chuột (cả 2D/3D, giữ màu gốc theo phân loại chính `is_primary`).
  - Thu mảnh thanh cuộn toàn ứng dụng (`5px`, bo tròn hợp nền tối).
  - Click trực tiếp vào Node trên đồ thị mở ngay bảng thông tin `#nodeSheet` (mở rộng kích thước +30% rộng, +50% cao).
- **Trải nghiệm chỉnh sửa & thao tác hàng loạt (`frontend/app/index.html`, `styles.css`, `app.js`):**
  - Đổi nhãn `+ Thêm phần` → `+ Thêm nội dung`.
  - Thêm ô tìm kiếm Node cần liên kết trong hộp thoại Tạo/Sửa Node (giữ nguyên các mục đã tích khi lọc) và ở chế độ Sửa liên kết panel phải.
  - Thêm nút thu gọn/mở rộng có lưu trạng thái cho **Danh sách Node** và **Chú giải màu Category**.
  - Xóa nút `dry_run` thủ công ở hộp thoại **Xóa Node theo phân loại** và bổ sung xem trước tự động cho cả **Xóa theo phân loại** & **Hủy liên kết hàng loạt**.
- **Đồng bộ tài liệu:** Cập nhật `docs/architecture/PROJECT_STRUCTURE.md` (gỡ tham chiếu Local Workbench đã xóa, bổ sung Caddy `:3000` & `vercel.json`) và `docs/development/CURRENT_STATE.md`.

## 2026-11-27 · Đổi nhãn kiểu đồ thị và bổ sung bàn giao frontend

Trong `frontend/app/index.html`, đổi Orbit thành **Chi tiết** và Obsidian thành **Đơn giản**. Đã đối chiếu bằng `rg -n 'data-graph-style' frontend/app` từ gốc repo. Hai nút dùng giá trị `orbit` và `obsidian` mà `app.js` truyền vào `applyGraphStyle`. Mục này và [bản bàn giao frontend](handoffs/frontend-mobile-graph.md) được bổ sung trong lần rà soát workflow sau khi sửa giao diện.

## 2026-11-27 · Giới hạn zoom theo góc nhìn ban đầu

Nút −/+, bánh xe và cử chỉ hai ngón dừng ở 75% và 200% trong cả 2D và 3D. Đã kiểm tra hai giới hạn qua bộ xử lý sự kiện, gồm trường hợp mức tự căn vừa kho 2D khác 1.

## 2026-11-27 · Giới hạn node và chỉ báo zoom

Giới hạn kích thước node ở 20–150% và hiển thị phần trăm zoom so với góc nhìn ban đầu. Kiểm tra bằng Edge ở 2D và 3D cho kết quả 115% sau một lần phóng to, 87% sau một lần thu nhỏ từ ban đầu và 100% khi đặt lại góc nhìn.

## 2026-11-27 · Sửa lỗi khởi động sau cập nhật zoom

Đổi URL module của app và graph để trình duyệt tải đúng cặp phiên bản. Cấu hình frontend Caddy và Vercel yêu cầu kiểm tra lại tệp tĩnh trước khi dùng cache. Đã xác minh header trên Caddy và kiểm tra bằng Edge tại cổng 3000, phiên khách hiển thị 2 kho và 51/51 node.

## 2026-11-27 · Mở rộng kích thước node và zoom đồ thị

Thanh chỉnh kích thước hỗ trợ 10–400%, bước 5%. Nút zoom, bánh xe và thao tác hai ngón dùng cùng giới hạn 0,05×–8×. Đã kiểm tra hai đầu phạm vi ở cả 2D và 3D bằng Edge trên localhost, gồm sự kiện cảm ứng mô phỏng, cập nhật nhãn, lưu tùy chọn và vẽ canvas.

## 2026-11-27 · Bộ chọn phân loại trong hộp thoại

Hai hộp thoại xóa node theo phân loại và hủy liên kết hàng loạt hiển thị lựa chọn ngay trong form. Đã kiểm tra chọn mục cuối, cập nhật xem trước và giới hạn chiều rộng bằng Edge ở 412×924, 924×412, 320×568 và 1366×768 với quyền sửa và phản hồi xem trước xóa mô phỏng.

## 2026-11-27 · Bố cục web app trên điện thoại

Thu gọn công cụ đồ thị, chuyển điều hướng theo chiều màn hình và bổ sung khoảng đệm vùng an toàn. Kiểm tra bằng Edge ở 320×568, 390×844, 844×390 và 1440×900 qua cổng 3000. Phiên khách tải 2 kho ở cả bốn kích thước. Đã kiểm tra mở công cụ, mở/đóng danh sách kho và chuyển sang Cộng đồng trên ba kích thước mobile.

## 2026-11-26 · Security Hardening (API, Caddy, Vercel) & Responsive Mobile/Tablet UI

- **Backend & Hạ tầng Bảo mật (`config.py`, `redis_cache.py`, `api_v1.py`, `infra/frontend/Caddyfile`, `frontend/app/vercel.json`, `.env.example`):**
  - Bổ sung `KNN_ENV` (`development`/`production`), fail-safe tự động tắt `/docs`, `/redoc`, `/openapi.json` (`KNN_ENABLE_DOCS`) và ép `dev_otp=False` khi chạy `KNN_ENV=production`.
  - Thêm middleware `PayloadSizeLimitMiddleware` giới hạn `512 KB` cho JSON thường (`KNN_MAX_JSON_BODY_BYTES=524288`) và `5 MB` cho `/import/json`, `/import/csv` (`KNN_MAX_IMPORT_BODY_BYTES=5242880`), trả `413 Payload Too Large`.
  - Thêm `security_and_rate_limit_middleware` đếm rate limit trên Redis theo nhóm `auth` (`45/phút`), `ai` (`30/phút`), `import` (`15/phút`), `general` (`300/phút`), trả `429 Too Many Requests` kèm `Retry-After`, `X-RateLimit-Limit`, `X-RateLimit-Remaining`, cùng các Security Headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`, `Cache-Control: no-store` cho `/auth/`, `/mcp`).
  - Bổ sung `Content-Security-Policy` và các Security Headers đồng nhất tại `infra/frontend/Caddyfile` và `frontend/app/vercel.json`.
- **Responsive Mobile/Tablet & Touch (`frontend/app/index.html`, `styles.css`, `app.js`, `graph.js`):**
  - Tối ưu hiển thị các breakpoint `<= 1024px`, `<= 960px`, `<= 768px`, `<= 480px`: chuyển panel trái/phải thành slide-in drawers kèm backdrop và nút mở nhanh trên mobile; hỗ trợ 2-finger pinch-to-zoom trên canvas 2D/3D; giữ nguyên Zero-`innerHTML`.
- **Tài liệu & Kiểm thử xác minh:**
  - Tạo tài liệu phân tích [SECURITY_HARDENING.md](../architecture/SECURITY_HARDENING.md) (ước tính trần payload 100 Node, đánh giá `localStorage` vs `HttpOnly Cookie`, chính sách Rate Limit/Headers/`KNN_ENV=production`).
  - Tạo bộ test `backend/tests/integration/security_hardening_test.py` (5 test).
  - Kết quả chạy thật sau khi recreate container `api` & `frontend`: `api_v1_test.py` **6/6 OK**, `full_backend_test.py` **7/7 OK**, `security_hardening_test.py` **5/5 OK**, `scripts/check_docs.py` **OK**.

## 2026-11-26 · Sửa lỗi tải module ở cổng 3000

Caddy hỗ trợ đường dẫn tĩnh `/assets/` như FastAPI và trả 404 khi thiếu tệp. Đã nạp lại cấu hình và chạy đạt 3 kiểm thử HTTP bằng `py -3 frontend/tests/test_frontend_http.py` trong thư mục dự án. Edge đã hiển thị danh sách kho và số node từ API qua cổng 3000.

Mỗi mục ghi nhận ngày, phạm vi task/BR-AC, thay đổi quan sát được, module/hợp đồng liên quan, lệnh kiểm tra đã chạy + kết quả thật và điểm còn mở.

## 2026-11-26 · Dọn dẹp dự án — Gỡ Local Workbench & Tách sạch Backend thuần API/MCP/DB

- **Gỡ bỏ hoàn toàn Local Workbench (web test cũ):** Xóa container `knn-local-workbench-1`, `frontend/workbench/`, `backend/src/knn/modules/workbench.py`, `backend/src/knn/interfaces/http/workbench.py`, `backend/tests/integration/workbench_http.py`, `infra/compose.workbench.yaml`, `infra/workbench/`, `infra/.workbench-password`, `scripts/start_workbench.ps1`.
- **Tách sạch Backend (`api-1`) khỏi Frontend tĩnh:** Gỡ các route phục vụ HTML/JS/CSS trong `api_v1.py`, gỡ `ui_dir` khỏi `config.py` và gỡ volume `frontend/app:/app/ui` khỏi container `api` trong `infra/compose.app.yaml`. Backend hiện chỉ chạy thuần API `/api/v1`, MCP `/mcp`, PostgreSQL và Redis; Frontend chạy độc lập qua container Caddy (`http://127.0.0.1:3000`) hoặc Vercel.

## 2026-11-26 · Hoàn thiện Frontend Production (`frontend/app/`) & Phân tách cấu trúc Dev / GitHub / VPS

- **Tài liệu cấu trúc triển khai (`docs/architecture/PROJECT_STRUCTURE.md`):** Phân tách rõ thành phần Local Dev & Kiểm thử (`frontend/workbench/`, `backend/tests/`, `.env`, `infra/.app-db-password`) với mã nguồn đưa lên GitHub và thành phần triển khai lên VPS / Frontend Host.
- **Tách cấu hình API (`frontend/app/api.js`, `index.html`):** Hỗ trợ `API_BASE` qua `window.KNN_API_BASE` hoặc `<meta name="knn-api-base">` để triển khai Frontend tĩnh độc lập với Backend API.
- **Các module Frontend mới (`frontend/app/`):**
  - `ai_panel.js`: Drawer **Trợ lý AI & Đề xuất** gồm lịch sử hội thoại, trò chuyện bám ngữ cảnh đồ thị, chip `referenced_nodes` click chuyển tâm, và tab duyệt/từ chối `change_proposals`.
  - `account_io.js`: Hộp thoại **Import / Export** (tải JSON, nhập JSON/CSV có `dry_run` preview) và hộp thoại **Tài khoản** 4 tab (Hồ sơ, Đổi mật khẩu OTP, Đánh giá ứng dụng 1–5 sao, Quản lý Token MCP cấp/sao chép 1 lần/thu hồi).
  - `app.js`, `index.html`, `styles.css`: Gắn đủ các module mới, thêm badge điểm đánh giá & nút `⚑ Báo cáo` ở Cộng đồng, thêm nút **Xóa theo phân loại** có xem trước `dry_run`, nâng cấp **Admin Dashboard 3 tab** (Tổng quan & Người dùng, Duyệt Báo cáo, Nhật ký hệ thống `audit_logs` + `import_jobs`).
- **Backend static allowlist (`api_v1.py`, `api_v1_test.py`):** Mở phục vụ `/assets/ai_panel.js` và `/assets/account_io.js`, đồng thời kiểm tra HTTP 200 trong integration test.

## 2026-11-26 · Hoàn thiện toàn bộ Backend Modular Monolith (`/api/v1`) và MCP Server (`/mcp`)

- **Phủ đủ 8 module nghiệp vụ & 22 bảng PostgreSQL (tổng 73 route FastAPI):**
  - `core/audit.py`: Ghi `audit_logs` chuẩn hóa, tự loại bỏ các trường nhạy cảm (`password`, `token`, `otp`, `secret`).
  - `identity`: Bổ sung đổi mật khẩu bằng OTP (`POST /api/v1/auth/change-password/request-otp`, `change-password`) và thu hồi các phiên khác.
  - `knowledge_graph`: Bổ sung CRUD Category độc lập, tìm kiếm Node (`nodes/search`), truy vấn láng giềng 1–2 bước (`neighbors`), `get_graph_context`, và xóa Node theo Category (`delete-by-category` hỗ trợ `dry_run`).
  - `community`: Vote `+1/-1`/rút phiếu chống tự vote, tính `support_ratio` hiển thị trên Community, đánh giá ứng dụng 1–5 sao (`reviews`), báo cáo vi phạm (`reports`), và lưu `user_view_preferences`.
  - `import_export`: Export JSON v1.0 sạch secret; Import JSON & CSV có `dry_run` preview, commit nguyên tử và ghi `import_jobs`.
  - `ai`: Hội thoại `ai_conversations`/`ai_messages` bám ngữ cảnh đồ thị (hỗ trợ gắn LLM ngoài qua `.env` hoặc fallback cục bộ), và quy trình `change_proposals` (draft → duyệt/từ chối kèm kiểm tra `base_versions` theo BR-17).
  - `mcp_access` + `interfaces/mcp/server.py`: Cấp/thu hồi token MCP theo repo & scope; endpoint `POST /mcp` JSON-RPC 2.0 (`initialize`, `tools/list`, `tools/call`) cung cấp 8 tool đọc & đề xuất ghi gọi chung application services.
  - `administration`: Bổ sung quản lý `reports` (có ẩn kho vi phạm), xem `audit_logs` và `import_jobs`.
- **Kiểm thử xác minh:** `full_backend_test.py` đạt **7/7**, `api_v1_test.py` đạt **6/6**, `check_docs.py` đạt.
- **Giao diện Vote (`frontend/app/`):** Bổ sung thanh bình chọn (`▲` / `▼` / rút phiếu và `% ủng hộ`) trên từng thẻ kho ở tab **Cộng đồng** và trên panel trái khi xem kho `public` trong **Workspace**.

## 2026-11-26 · Tính năng kiểu Obsidian, sao chép kho, chế độ đồ thị & tối ưu giao diện

- **Backend (`repositories/service.py`, `knowledge_graph/service.py`, `api_v1.py`):**
  - Thêm `POST /api/v1/repositories/{id}/clone` sao chép nguyên tử toàn bộ Node, Alias, Section, Category, Edge và `home_node_id` sang kho `private` mới của user (áp quota BR-01).
  - Xử lý tham chiếu trực tiếp trong `description` khi tạo/sửa Node: `new(Tên mới)` / `#new(Tên mới)` tự tạo Node mới (kiểm tra quota 100 Node), tạo cạnh liên kết và chuẩn hóa thành `[[Tên mới]]`; `[[Tên Node]]` tự đảm bảo cạnh liên kết với Node đích.
- **Đồ thị & CSS (`graph.js`, `styles.css`):**
  - Thêm chế độ đồ thị **Obsidian** (chấm nhỏ gọn) song song với **Orbit** cho cả 2D và 3D; thêm tùy chỉnh **kích thước Node** (`50%–180%`); làm sáng nổi bật Node & liên kết bậc 1 khi rê chuột.
  - Sắp xếp lại lưới nút ở 2 panel, gom cài đặt giao diện vào popover `⚙ Cài đặt UI`, tạo style `.ref-link`, `.mention-menu` và hộp thoại đăng nhập thân thiện.
- **Tương tác Frontend (`index.html`, `app.js`):**
  - Gõ `@` trong mọi ô mô tả Node để chọn gợi ý Node và chèn `[[Tên Node]]`; rê chuột vào chữ tham chiếu hiện bảng xem nhanh như rê vào Node, click để chuyển tâm; nút **⧉ Sao chép làm kho của tôi** ở Cộng đồng và Workspace; giao diện đăng nhập gần gũi không dùng thuật ngữ kỹ thuật.
- **Kiểm thử:** `api_v1_test.py` mở rộng lên 6 test suite (thêm `test_05_clone_repository_and_quota` và `test_06_inline_references_new_and_wikilinks`).

## 2026-11-26 · Nâng giới hạn quota Node lên 100 Node/kho

- Cập nhật chính sách `KNN_NODE_QUOTA` từ `50` lên `100` cho mọi kho trong `.env`, `.env.example`, `backend/src/knn/core/config.py`, `backend/src/knn/modules/workbench.py`, `frontend/workbench/app.js` và test `workbench_http.py`.
- Đồng bộ tài liệu `BUSINESS_RULES.md`, `DATA_MODEL.md`, `CURRENT_STATE.md`.

## 2026-11-26 · MVP Baseline `/api/v1` (FastAPI + JWT/OAuth2 + Redis + Knowledge Orbit 2D/3D)

- **Hạ tầng & cấu hình `.env`:**
  - Hoàn thiện `.env.example`, bổ sung `infra/compose.app.yaml` (`redis:7-alpine` + FastAPI `api` trên `127.0.0.1:8000`), `infra/api/{Dockerfile,requirements.txt}` và `scripts/start_app.ps1` (tự sinh `.env` local có `KNN_JWT_SECRET` ngẫu nhiên, cấp role `knn_app`). Cập nhật `.gitignore` bỏ qua `.env` và `infra/.app-db-password`.
- **Backend Modular Monolith (`/api/v1`):**
  - Tầng `core/` & `infrastructure/`: cấu hình tập trung, Argon2id + PyJWT + OTP hash, connection pool PostgreSQL và `RedisCache` (cache community/snapshot có auto-invalidation, JWT `jti` revocation khi logout, OAuth2 `state`, rate-limit).
  - 4 module nghiệp vụ: `identity` (register, verify email OTP, login JWT, OAuth2 `/auth/token`, refresh rotation, logout, forgot/reset password OTP, Google OAuth2 login/callback, profile, bootstrap admin), `repositories` (CRUD, quota 1 kho/user thường, admin quản lý & chỉnh sửa mọi kho mẫu `is_sample=true`, community public), `knowledge_graph` (snapshot 2D/3D, Node/Edge CRUD, aliases, sections, N-N categories, auto-link, reconnect delete, bulk unlink, quota 50 Node, optimistic `version`), và `administration` (`admin_statistics`, refresh snapshot, quản lý trạng thái user, tạo kho mẫu).
  - HTTP Adapter: `backend/src/knn/interfaces/http/api_v1.py` (FastAPI + OpenAPI `/docs` + phục vụ giao diện baseline).
- **Frontend Baseline (`frontend/app/`):**
  - Xây dựng giao diện ES modules thuần (`index.html`, `styles.css`, `api.js`, `graph.js`, `app.js`) kế thừa đầy đủ trải nghiệm 2D/3D Knowledge Orbit (vòng tròn nét đứt thể hiện chiều sâu 3D, đường bao cụm 2D, sửa lỗi `#cv2d[hidden]` đè sự kiện chuột 3D & thứ tự vẽ 3D painter's order, kéo nền xoay 3D/pan 2D, kéo Node di chuyển vị trí + Shift kéo chiều sâu + nút đặt lại bố cục, hover peek card không đè lên Node + slide-up sheet có chế độ sửa trực tiếp, form sửa nhanh Node ngay trên panel phải, banner hướng dẫn rõ khi xem kho chỉ đọc, chặn bôi đen ngoài ý muốn, menu chuột phải thao tác nhanh, tích/bỏ liên kết trực tiếp ở panel phải có khóa chống ghi đè) kết nối `/api/v1` cho **Guest**, **User** và **Admin**.
- **Kiểm tra đã chạy (từ `knowledge-neural-network/`):**
  - `powershell -ExecutionPolicy Bypass -File scripts/start_app.ps1` → Đạt (`db`, `redis`, `api` đều `Healthy`).
  - `py -3 backend/tests/integration/api_v1_test.py http://127.0.0.1:8000` → Đạt (`Ran 4 tests in 1.973s — OK`).
  - `py -3 scripts/check_docs.py` → Đạt.
- **Điểm còn mở:** Chưa triển khai community voting, import/export file, MCP server và AI Agent nội bộ.

## 2026-11-26 · Đồng bộ tài liệu, chuẩn hóa Agent/Skill đa nền tảng và hoàn thiện Local Workbench

- Đồng bộ `knowledge-sphere/{README,PROJECT_OVERVIEW,SRS}.md` và các tài liệu lõi `docs/` theo Baseline v1.1.
- Chuẩn hóa hệ thống Agent/Skill cho Codex, Claude Code và Antigravity (10 skill dùng chung tại `.agents/skills/`, 5 subagent `.claude/agents/`, `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `.agents/rules/knn-core.md`).
- Nối tiếp hoàn thiện Local Workbench (`workbench.py`, `frontend/workbench/app.js`, `workbench_http.py`), chạy đạt 3/3 test trên PostgreSQL 16 thật.

## 2026-11-26 · Nạp kho mẫu Knowledge Orbit

- Tạo kho mẫu public với 49 Node, 82 Edge và 8 Category lấy từ HTML; giữ Home Node Python và làm mới thống kê quản trị.

## 2026-11-25 · Database foundation & Chuẩn bị bộ phát triển

- Áp dụng `001_baseline` (22 bảng) trên PostgreSQL 16 Docker, chạy `test-db.sh` và kiểm thử `pg_dump`/`pg_restore`.
