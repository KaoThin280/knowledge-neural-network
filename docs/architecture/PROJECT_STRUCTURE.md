# Cấu trúc Dự án & Phân loại Triển khai (Project Structure)

Tài liệu này phân tách toàn bộ thư mục `knowledge-neural-network/` thành **3 nhóm rõ ràng** để tránh nhầm lẫn giữa công cụ phát triển cục bộ, mã nguồn đẩy lên GitHub và thành phần triển khai chạy thật (Production).

---

## Bảng tóm tắt nhanh (3 Nhóm)

| Nhóm | Mục đích | Thành phần chính | Có lên GitHub? | Có chạy Production? |
| :--- | :--- | :--- | :---: | :---: |
| **1. Dev & Kiểm thử cục bộ** | Demo UI, test tự động, kiểm tra docs/kiến trúc, cấu hình AI agent | `docs/prototype/`, `.agents/`, `.claude/`, `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `backend/tests/`, `frontend/tests/`, `scripts/check_docs.py`, `scripts/check_architecture.py` | Có | **KHÔNG** |
| **2. Kho mã nguồn GitHub** | Lưu trữ source code, CI/CD, tài liệu kiến trúc & quy trình | Toàn bộ `knowledge-neural-network/` **trừ** các file bí mật trong `.gitignore` (`.env`, `infra/.*-password`, cache build) | **Có** | Tùy thành phần |
| **3. Deploy Production** | Chạy ứng dụng thật cho người dùng cuối | **VPS:** `backend/src/knn/` (API + MCP), `backend/migrations/`, `infra/compose.yaml` + `infra/compose.app.yaml` + Reverse Proxy HTTPS (Caddy)<br>**Frontend Host:** `frontend/app/` (Caddy `:3000` ở local hoặc Vercel qua `frontend/app/vercel.json`) | Có | **CÓ** |

---

## 1. Công cụ Dev & Kiểm thử cục bộ (KHÔNG chạy production trên VPS)

Các thành phần này chỉ phục vụ phát triển, kiểm thử trên máy cá nhân hoặc hỗ trợ AI Agent — **tuyệt đối không mở public hay chạy trên VPS production**:

- **Prototype tĩnh (`docs/prototype/`):** Các file HTML demo giao diện ban đầu để minh họa ý tưởng đồ thị, không kết nối backend thật.
- **Agent Harness (cấu hình trợ lý lập trình AI):**
  - `.agents/`, `.claude/` — rules, skills, prompts, templates cho coding agents.
  - `AGENTS.md`, `CLAUDE.md`, `GEMINI.md` (và các `AGENTS.md` con) — hướng dẫn ngữ cảnh cho AI khi phát triển repo.
- **Kiểm thử & kiểm tra chất lượng cục bộ:**
  - `backend/tests/`, `frontend/tests/` — unit/integration tests (`api_v1_test.py`, `full_backend_test.py`, `security_hardening_test.py`, `test-db.sh`).
  - `scripts/check_docs.py`, `scripts/check_architecture.py`, `scripts/verify.sh` — script kiểm tra tài liệu và kiến trúc trước khi commit/PR.

*(Ghi chú: Công cụ Local Workbench cũ đã được gỡ bỏ hoàn toàn khỏi dự án; Backend hiện chỉ còn thuần API `/api/v1`, MCP `/mcp`, PostgreSQL và Redis.)*

---

## 2. Đưa lên GitHub (Source + CI/CD + Docs)

Khi push lên GitHub, đẩy **toàn bộ** `knowledge-neural-network/` bao gồm:

- Mã nguồn backend (`backend/`), frontend (`frontend/`), hạ tầng Docker (`infra/`), scripts (`scripts/`), tài liệu (`docs/`), cấu hình CI/CD (`.github/`), `Makefile`, `pyproject.toml`, `README.md`, `.env.example`.
- **KHÔNG BAO GIỜ commit secrets** — đã được chặn sẵn trong `.gitignore`:
  - `.env`, `.env.local`
  - `infra/.db-password`, `infra/.workbench-password`, `infra/.app-db-password`
  - Thư mục tạm/build: `__pycache__/`, `.venv/`, `.pytest_cache/`, `node_modules/`, `dist/`, `.next/`.

---

## 3. Deploy chạy thật (Production Host)

Kiến trúc production tách rõ **Backend + Database trên VPS** và **Frontend tĩnh** (có thể đặt trên Vercel / Cloudflare Pages hoặc phục vụ chung trên VPS).

### A. VPS (Docker — Backend API, MCP, PostgreSQL, Redis)

Chỉ triển khai các thành phần sau trên VPS:

- **Ứng dụng Backend (`backend/src/knn/`):**
  - FastAPI thuần headless phục vụ REST API tại `/api/v1/*` và MCP endpoint tại `/mcp` (không phục vụ file tĩnh UI).
- **Database Schema (`backend/migrations/`):** Các file SQL khởi tạo và migration cho PostgreSQL.
- **Docker Compose:**
  - `infra/compose.yaml` — dịch vụ **PostgreSQL 16**.
  - `infra/compose.app.yaml` — dịch vụ **Redis 7** (cache/session/rate-limit) + **KNN API** (`infra/api/Dockerfile`, cổng `8000`) + **Frontend Caddy** (`infra/frontend/Caddyfile`, cổng `3000` ở local).
  - Tạo file `.env` (đặt `KNN_ENV=production`, `KNN_DEV_OTP=false`) và password thực tế trực tiếp trên VPS (không lấy từ Git).
- **Reverse Proxy HTTPS (Caddy):**
  - Đứng trước container API để tự động cấp/gia hạn chứng chỉ TLS/HTTPS, chuyển tiếp `/api/v1/*` và `/mcp` vào container API (tham khảo `infra/proxy/README.md`).

### B. Frontend Host (Vercel / Cloudflare Pages hoặc Caddy trên VPS)

- **Thư mục deploy:** chỉ cần `frontend/app/` (HTML/CSS/ES Modules thuần dùng đường dẫn tương đối `./`, đã có sẵn `frontend/app/vercel.json` kèm CSP & Security Headers, không cần bước bundler).
- **Cấu hình kết nối API khi tách host (ví dụ Vercel):**
  - Trong `frontend/app/index.html`, điền domain API trên VPS vào thẻ meta:
    ```html
    <meta name="knn-api-base" content="https://api.your-domain.com" />
    ```
  - File `frontend/app/api.js` tự động đọc `window.KNN_API_BASE` hoặc `<meta name="knn-api-base">` và ghép prefix cho mọi request `/api/*` và `/mcp`.
  - Khi chạy cùng domain (Docker/VPS chung reverse proxy), giữ nguyên `content=""` để dùng same-origin mặc định.
  - Khi tách domain, đặt `KNN_ALLOWED_ORIGINS` trên VPS thành origin HTTPS của frontend. Callback Google OAuth hiện chuyển về `/#oauth=...` trên origin API, nên cần chỉnh đích trả về frontend nếu dùng Google login khác domain.
