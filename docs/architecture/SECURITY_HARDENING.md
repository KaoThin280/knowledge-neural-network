# Phân tích Kiến trúc Bảo mật & Hardening (Security Hardening)

> Tài liệu chuẩn hóa các quyết định bảo mật cho **Knowledge Neural Network (KNN)** ở tầng Backend FastAPI, Reverse Proxy (Caddy / Vercel) và Frontend SPA: giới hạn kích thước request cho kho tối đa 100 Node, kiến trúc lưu trữ JWT/Refresh Token, chính sách Rate Limit, Security Headers và cấu hình `KNN_ENV=production`.

---

## Phần 1: Ước tính kích thước trần Request cho kho 100 Node & các trường hợp

### 1.1. Giới hạn trường dữ liệu hiện hành trong mã nguồn Backend

Các con số dưới đây được trích trực tiếp từ tầng service (`backend/src/knn/modules/knowledge_graph/service.py`, `import_export/service.py`, `ai/service.py`) và cấu hình `KNN_NODE_QUOTA=100`:

| Thành phần | Trường dữ liệu | Giới hạn CRUD Node (`knowledge_graph`) | Giới hạn Import JSON/CSV (`import_export`) | Ghi chú mã hóa UTF-8 tiếng Việt |
|---|---|---:|---:|---|
| **Repository** | `KNN_NODE_QUOTA` | 100 Node/kho | 100 Node/kho | Hạn mức cứng theo `BR-02` |
| **Node** | `name` | 160 ký tự | 120 ký tự | Tiếng Việt có dấu trung bình ~1.3–1.6 bytes/ký tự |
| **Node** | `brief` | 600 ký tự | 500 ký tự | Tối đa ~900–1,000 bytes |
| **Node** | `description` | 30,000 ký tự | 50,000 ký tự | Nội dung dài tiếng Việt có thể đạt ~45–75 KB |
| **Alias** | `other_names[i]` / `aliases[i]` | 120 ký tự/mục | 120 ký tự/mục | Thường 2–8 alias/Node |
| **Section** | `title` + `content` | 160 + 20,000 ký tự/mục | 160 + 20,000 ký tự/mục | Mỗi section dày tối đa ~30 KB UTF-8 |
| **Category** | `name` / `color` | 80 / 32 ký tự | 80 / 32 ký tự | Thường 5–20 phân loại/kho |
| **Edge** | `from`, `to`, `source` | Danh sách UUID (~40 B/cạnh) | `{"from":"node_1","to":"node_2","source":"import"}` (~55 B/cạnh) | 500 cạnh tốn ~28 KB JSON |
| **AI Chat** | `message` (`ai/service.py`) | 4,000 ký tự | — | ~6–8 KB kể cả JSON wrapper & `conversation_id` |

### 1.2. Bảng ước tính kích thước Payload theo từng kịch bản

*(Hệ số quy đổi UTF-8 tiếng Việt sử dụng trong bảng: ~1.4 bytes/ký tự cho văn bản kỹ thuật trộn tiếng Việt + tiếng Anh, cộng ~15% overhead cấu trúc JSON/escape ký tự xuống dòng `\n`.)*

| Kịch bản Request | Cấu trúc dữ liệu tiêu biểu | Ước tính kích thước thực tế | Mức trần đề xuất |
|---|---|---:|---:|
| **1. CRUD 1 Node đơn lẻ — mức thông thường** | `name` (~30 kt), `brief` (~150 kt), `description` (~1,500 kt), 3 aliases, 2 categories, 1–2 sections ngắn (~500 kt), 5 neighbors | **~3 – 8 KB** | 512 KB |
| **2. CRUD 1 Node đơn lẻ — nhiều section dài** | `name` (160 kt), `brief` (600 kt), `description` đầy (30,000 kt ≈ 45 KB), 5 sections dài (~15,000 kt/mục ≈ 110 KB), 10 aliases, 30 neighbors | **~160 – 250 KB** | 512 KB |
| **3. AI Chat request** (`POST .../ai/chat`) | `conversation_id` (36 B) + `message` tối đa 4,000 ký tự UTF-8 + JSON wrapper | **~1 – 8 KB** | 512 KB |
| **4. Import JSON 100 Node — mức trung bình** | 100 Node × (`description` ~800 kt + 1–2 sections ngắn + 2 aliases) ≈ 1.8–2.5 KB/Node + 150 edges (~9 KB) + 10 categories | **~150 – 300 KB** | 5 MB |
| **5. Import JSON 100 Node — mức dày nội dung** | 100 Node × (`description` ~5,000 kt + 3 sections ~2,000 kt/mục + 4 aliases) ≈ 12–18 KB/Node + 300 edges (~17 KB) | **~1.0 – 2.0 MB** | 5 MB |
| **6. Import JSON 100 Node — mức cực đại thực tế** | 100 Node × (`description` ~15,000 kt + 4 sections ~4,000 kt/mục + 8 aliases đầy đủ) ≈ 32–44 KB/Node + ~500 edges (~30 KB) + 20 categories | **~3.0 – 4.5 MB** | 5 MB |
| **7. Import CSV 100 Node — mức trung bình** | 100 dòng × (`name`, `other_names`, `categories`, `brief`, `description` ~500–1,000 kt); không chứa `sections` và `edges` | **~50 – 150 KB** | 5 MB |
| **8. Import CSV 100 Node — mức dày nội dung** | 100 dòng × (`description` ~4,000–10,000 kt + nhiều alias/category); có escape dấu ngoặc kép CSV | **~500 KB – 1.5 MB** | 5 MB |

### 1.3. Khuyến nghị ngưỡng đặt giới hạn trần & Lý do an toàn RAM (Container 1 GB)

Hệ thống áp dụng kiểm tra kích thước body theo hai tầng ngưỡng rõ ràng, trả về **`413 Payload Too Large`** ngay tại middleware trước khi parse JSON/CSV:

1. **Request JSON thông thường (`KNN_MAX_JSON_BODY_BYTES=524288` — 512 KB):**
   - Bao phủ dư dả (gấp ~2x) ngay cả trường hợp CRUD 1 Node cực dài nhiều section (~250 KB) và gấp >60x một request AI Chat tối đa (~8 KB).
   - Chặn đứng các cuộc tấn công gửi payload phình to vào `/auth/*`, `/repositories`, `/nodes`, `/ai/chat`, `/mcp`.
2. **Endpoint Import hàng loạt (`KNN_MAX_IMPORT_BODY_BYTES=5242880` — 5 MB) cho `/api/v1/repositories/{id}/import/json` và `/import/csv`:**
   - Đủ rộng cho kho 100 Node ở mức cực đại thực tế (~3–4.5 MB) có đầy đủ sections, aliases và ~500 edges, đồng thời giữ dư biên an toàn ~10–40%.
3. **Lý do an toàn RAM trên VPS / Container 1 GB:**
   - Khi Python (`json.loads` / `csv.DictReader`) giải mã một payload **5 MB**, cấu trúc `dict`/`list`/chuỗi Unicode trong bộ nhớ CPython thường phình lên **4x–6x** (~20–30 MB), cộng thêm buffer đọc request của Starlette/Uvicorn (~5–10 MB) → tổng peak khoảng **~30–40 MB cho mỗi request import**.
   - Trong môi trường container API giới hạn **1 GB RAM** (hoặc VPS 1–2 GB chạy chung PostgreSQL + Redis + Caddy + FastAPI), ngay cả khi có 3–4 request import xảy ra song song, lượng RAM đỉnh chỉ tăng thêm ~120–160 MB, hoàn toàn nằm trong vùng an toàn không bị kernel OOM-killer chấm dứt tiến trình.
   - Ngược lại, nếu mở trần tùy tiện lên 50–100 MB, chỉ 2–3 request độc hại đồng thời đã có thể tiêu thụ >1 GB RAM và làm sập toàn bộ dịch vụ API.

---

## Phần 2: Đánh giá `localStorage` vs `HttpOnly Cookie` cho JWT / Refresh Token

### 2.1. Bảng so sánh kiến trúc lưu trữ Token

| Tiêu chí đánh giá | `localStorage` (Bearer Header) | `HttpOnly; Secure; SameSite` Cookie |
|---|---|---|
| **Chống XSS (đánh cắp token qua JS)** | **Yếu hơn:** Nếu có lỗ hổng XSS (ví dụ dùng `innerHTML` với dữ liệu chưa sanitize), script độc có thể đọc trực tiếp `localStorage.getItem(...)` và đánh cắp cả Access lẫn Refresh Token. | **Mạnh hơn:** JavaScript không thể đọc cookie `HttpOnly`, nên XSS không thể trích xuất token mang ra ngoài (dù vẫn có thể gọi API thay mặt user trong lúc trang đang mở). |
| **Chống CSRF (giả mạo request xuyên trang)** | **Miễn nhiễm mặc định:** Trình duyệt không tự đính kèm header `Authorization: Bearer ...` cho request từ site khác. | **Cần phòng vệ chủ động:** Trình duyệt tự gửi cookie; bắt buộc cấu hình `SameSite=Lax` (hoặc `Strict`), kiểm tra `Origin`/`Referer`, hoặc bổ sung CSRF token cho các mutation. |
| **Triển khai Cross-domain (Vercel + VPS)** | **Đơn giản:** Chỉ cần cấu hình CORS `KNN_ALLOWED_ORIGINS` đúng domain Vercel; không vướng chính sách chặn third-party cookie của Safari/Firefox. | **Phức tạp hơn nếu khác site:** Nếu Frontend (`*.vercel.app`) và API (`api.domain.com`) khác eTLD+1, cookie `SameSite=None; Secure` dễ bị trình duyệt chặn (ITP). Cần **Reverse Proxy cùng origin** (Vercel rewrites / Caddy `/api/*`). |
| **Mobile / SPA / MCP UX** | **Rất thuận tiện:** Dễ dùng chung một chuẩn `Authorization: Bearer` cho Web SPA, Mobile App, Swagger và công cụ CLI/integration test. | **Tốt trên Web SPA cùng origin**, nhưng Mobile native / CLI vẫn cần luồng Bearer riêng hoặc adapter chuyển đổi. |
| **Thu hồi phiên (Revocation)** | **Đồng nhất trên Redis:** KNN đã gắn `jti` vào JWT và thu hồi trên Redis khi logout/đổi mật khẩu/khóa tài khoản; client tự xóa `localStorage`. | **Tương đương trên Backend (Redis `jti`)**, nhưng server có thể chủ động xóa cookie bằng `Set-Cookie: ...; Max-Age=0` ngay trong HTTP response logout. |

### 2.2. Khuyến nghị kiến trúc 2 giai đoạn cho KNN

- **Giai đoạn 1 — Hiện tại (MVP & triển khai đầu tiên):**
  - Tiếp tục sử dụng **`localStorage` + `Authorization: Bearer`** để tương thích mượt mà với SPA ES Modules, Vercel/Caddy và các integration test hiện có.
  - Bắt buộc áp dụng **3 lớp bù trừ XSS triệt để**:
    1. **Zero-`innerHTML`** cho mọi dữ liệu từ người dùng/API trên `frontend/app/` (chỉ dùng `textContent`, `createElement`, `replaceChildren`).
    2. **Content-Security-Policy (CSP) chặt** tại Caddy và Vercel (`default-src 'self'`, chặn `object-src 'none'`, `frame-ancestors 'none'`, hạn chế script inline).
    3. **Proxy cùng origin (`/api/*` → Backend)** qua Caddy hoặc Vercel Rewrites để khóa chặt CORS và chuẩn bị sẵn hạ tầng chuyển sang Cookie ở Giai đoạn 2.

- **Giai đoạn 2 — Production mở rộng (khi có domain HTTPS riêng):**
  - Chuyển **Refresh Token** sang cookie `HttpOnly; Secure; SameSite=Lax; Path=/api/v1/auth` (chỉ trình duyệt gửi lên khi gọi `/auth/refresh` và `/auth/logout`).
  - Giữ **Access Token thời hạn ngắn (5–15 phút)** **chỉ trong RAM JavaScript** (biến nội bộ module `api.js`, tuyệt đối không ghi xuống `localStorage` hay `sessionStorage`). Khi F5 tải lại trang, SPA gọi âm thầm `POST /api/v1/auth/refresh` để nhận Access Token mới.
  - Kết hợp kiểm tra header `Origin` khớp `KNN_ALLOWED_ORIGINS` trên endpoint refresh/logout để chống CSRF triệt để.

---

## Phần 3: Chính sách Rate Limit, Security Headers & Swagger `/docs` Hardening

### 3.1. Bảng ngưỡng Rate Limit theo nhóm Endpoint

Rate limit được thực thi tại Backend FastAPI (`security_and_rate_limit_middleware` trong `api_v1.py`, bật qua `KNN_RATE_LIMIT_ENABLED=true`) sử dụng **Redis** làm bộ đếm theo khóa IP nguồn (`X-Forwarded-For` hoặc `request.client.host`) và nhóm endpoint, có cơ chế tự phục hồi TTL và fail-open an toàn nếu Redis tạm gián đoạn:

| Nhóm Endpoint | Đường dẫn áp dụng | Ngưỡng mặc định | Biến cấu hình `.env` | Phản hồi khi vượt ngưỡng |
|---|---|---:|---|---|
| **Auth / OTP nhạy cảm** | `/api/v1/auth/*` (`register`, `login`, `token`, `verify-email`, `forgot-password`, `reset-password`, `change-password/*`, ...) | **45 req / phút / IP** | `KNN_RL_AUTH_PER_MIN` | `429 Too Many Requests` (`code="rate_limited"`) + `Retry-After` |
| **AI Chat** | `/api/v1/repositories/*/ai/*` | **30 req / phút / IP** | `KNN_RL_AI_PER_MIN` | `429 Too Many Requests` (`code="rate_limited"`) + `Retry-After` |
| **Import hàng loạt** | `/api/v1/repositories/*/import/*` | **15 req / phút / IP** | `KNN_RL_IMPORT_PER_MIN` | `429 Too Many Requests` (`code="rate_limited"`) + `Retry-After` |
| **API đọc / ghi thông thường & MCP** | Các route `/api/v1/*` còn lại và `/mcp` | **300 req / phút / IP** | `KNN_RL_GENERAL_PER_MIN` | `429 Too Many Requests` (`code="rate_limited"`) + `Retry-After` |
| **Healthcheck & CORS Preflight** | `/api/v1/health`, phương thức `OPTIONS` | Miễn giới hạn | — | Không chặn Docker/VPS health probe & preflight |

Mọi phản hồi API đi qua rate limiter đều đính kèm header minh bạch để client theo dõi:
- `X-RateLimit-Limit`: tổng hạn mức trong cửa sổ thời gian.
- `X-RateLimit-Remaining`: số lượt còn lại trong cửa sổ hiện tại.
- `Retry-After`: số giây cần chờ trước khi gửi lại (bắt buộc có khi trả `429`).

### 3.2. Danh sách Security Headers theo từng tầng

| Header | FastAPI (`api_v1.py`) | Caddy (`infra/frontend/Caddyfile`) | Vercel (`frontend/app/vercel.json`) | Mục đích bảo vệ |
|---|---|---|---|---|
| `X-Content-Type-Options: nosniff` | Có | Có | Có | Chặn trình duyệt đoán MIME type (MIME sniffing) |
| `X-Frame-Options: DENY` | Có | Có | Có | Chống Clickjacking (nhúng iframe trái phép) |
| `Referrer-Policy: strict-origin-when-cross-origin` | Có | Có | Có | Không rò rỉ đường dẫn/query nhạy cảm qua header `Referer` |
| `Permissions-Policy: camera=(), microphone=(), geolocation=()` | Có | Có | Có | Tắt quyền truy cập phần cứng không sử dụng |
| `Content-Security-Policy` | N/A (API JSON) | Có (`default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: https:; connect-src 'self' https: http:; font-src 'self' data:; object-src 'none'; base-uri 'self'; frame-ancestors 'none'`) | Có (cùng chính sách với Caddy) | Chặn thực thi script/resource trái nguồn (giảm rủi ro XSS) |
| `Strict-Transport-Security` (HSTS) | Bật qua proxy TLS | Tự bật khi chạy HTTPS domain thật | Tự bật trên HTTPS Vercel | Ép trình duyệt luôn kết nối HTTPS |
| `Cache-Control: no-store` | Bật cho `/api/v1/auth/`, `/api/v1/mcp/` và `/mcp` | — | — | Tránh lưu cache phản hồi chứa token/thông tin xác thực |

### 3.3. Quy tắc `KNN_ENV=production` & Swagger `/docs` Hardening

Biến môi trường `KNN_ENV` (`development` | `production`, mặc định `development` cho local) điều khiển chế độ vận hành an toàn của Backend (`backend/src/knn/core/config.py` và `interfaces/http/api_v1.py`):

| Thiết lập | `KNN_ENV=development` (Local) | `KNN_ENV=production` (VPS / Live) | Lý do bảo mật |
|---|---|---|---|
| **Swagger UI (`/docs`, `/redoc`, `/openapi.json`)** | Bật (`enable_docs=True`, trừ khi đặt `KNN_ENABLE_DOCS=false`) | **Tắt mặc định (`enable_docs=False`)** *(trừ khi chủ động mở `KNN_ENABLE_DOCS=true`)* | Không phơi bày sơ đồ toàn bộ endpoint nội bộ & schema cho kẻ tấn công quét tự động |
| **Trả mã OTP thử nghiệm (`dev_otp`)** | Cho phép theo `KNN_DEV_OTP` (mặc định `true`) | **Ép `dev_otp=False` tuyệt đối** (bỏ qua `KNN_DEV_OTP` và ẩn khỏi `/api/v1/health`) | Chống rò rỉ mã OTP đăng ký / đặt lại mật khẩu qua HTTP response trên môi trường thật |
| **Khóa ký JWT (`KNN_JWT_SECRET`)** | Cho phép chuỗi local tự sinh | Bắt buộc chuỗi ngẫu nhiên ≥ 32 bytes (không dùng chuỗi mặc định) | Chống giả mạo chữ ký JWT |
| **CORS (`KNN_ALLOWED_ORIGINS`)** | Cho phép `127.0.0.1` / `localhost` | Chỉ liệt kê đúng domain production HTTPS | Chống trang ngoài gọi API xuyên nguồn trái phép |

---

## Tài liệu liên quan

- [Cấu trúc dự án & Tách luồng Dev / GitHub / VPS](./PROJECT_STRUCTURE.md)
- [Hiện trạng dự án](../development/CURRENT_STATE.md)
- [Sổ tay lệnh vận hành & kiểm thử](../development/COMMANDS.md)
