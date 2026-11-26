# Hiện trạng dự án · 26/11/2026

> Tài liệu này kết hợp với [đặc tả gốc v1.1](../product/sources/knowledge_neural_network_specification.md) là điểm khởi đầu bắt buộc cho mọi phiên chat phát triển (Codex, Claude Code, Antigravity).

## 1. Thành phần có thể dùng ngay

- **PostgreSQL 16 (Docker):** Container `knn-local-db-1` (giới hạn `1 CPU / 1280 MiB`, không mở cổng ra host, volume bền vững `knn-local_postgres_data`), đã áp dụng `001_baseline` (22 bảng nghiệp vụ) và nạp kho mẫu `Knowledge Orbit` (`is_sample = true`, `public`, 49 Node, 82 Edge, 8 Category, Home Node `Python`).
- **Local Workbench (`http://127.0.0.1:8765`):** Container `knn-local-workbench-1` (Flask + Gunicorn + `psycopg`) kết nối trực tiếp PostgreSQL thật để kiểm thử CRUD kho & Node (aliases, sections, nhiều Categories, manual edges, auto-link, xóa Node chuyển liên kết, hủy liên kết hàng loạt, Home Node, optimistic `version`, quota 1 kho / 50 Node) và xem kho mẫu `Knowledge Orbit` chỉ đọc.
- **Prototype 2D/3D độc lập:** [knowledge_orbit_unified_home_node.html](../prototype/knowledge_orbit_unified_home_node.html) dùng `localStorage` để tham chiếu trải nghiệm đồ thị 2D/3D.
- **Hệ thống Agent & Skill đa nền tảng:** Đồng bộ cho **Codex** (`AGENTS.md`), **Claude Code** (`CLAUDE.md`, `.claude/agents/*.md`) và **Antigravity** (`GEMINI.md`, `.agents/rules/knn-core.md`), dùng chung **10 skill** trong `.agents/skills/` (kể cả `orchestrate-work` và `resume-task` chống gián đoạn giới hạn usage).

## 2. Bản đồ cấu trúc mã nguồn & trạng thái

| Vị trí từ gốc `knowledge-neural-network/` | Trách nhiệm và trạng thái hiện tại |
|---|---|
| `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `.agents/`, `.claude/` | Quy tắc đa nền tảng (tiếng Việt giao tiếp, tiếng Anh comment logic quan trọng/configurable, bảo mật thực dụng), 10 skill dùng chung, 5 mẫu subagent vai trò và template handoff. |
| `backend/migrations/`, `backend/seeds/` | `001_baseline.sql` (22 bảng), runner `apply.sh`, seed `knowledge_orbit.py` đã xác minh trên PostgreSQL 16. |
| `backend/src/knn/modules/workbench.py` | Service giao dịch cho Local Workbench (Repo/Node CRUD, aliases, sections, categories, manual & auto edges, reconnect delete, bulk unlink, quota & optimistic locking). |
| `backend/src/knn/interfaces/http/workbench.py` | HTTP adapter cục bộ (`127.0.0.1:8765`) phục vụ UI workbench và `/api/repos*`. |
| `backend/src/knn/modules/{identity,repositories,knowledge_graph,community,ai,mcp_access,import_export,administration}/` | Thư mục đích cho các module Modular Monolith `/api/v1` và MCP (đang ở giai đoạn scaffold; sẽ tách dần logic từ workbench và xây mới theo từng feature). |
| `backend/src/knn/interfaces/mcp/` | Điểm vào dự kiến cho MCP adapter dùng chung application services (chưa có code). |
| `frontend/workbench/` | Giao diện web kiểm thử CRUD (`index.html`, `style.css`, `app.js`) kết nối Local Workbench HTTP API. |
| `frontend/src/` | Scaffold cho ứng dụng SPA chính tích hợp đồ thị 2D/3D và API `/api/v1` (chưa có code). |
| `backend/tests/integration/` | `test-db.sh` (kiểm thử PostgreSQL/migration trong DB tạm) và `workbench_http.py` (kiểm thử end-to-end HTTP Workbench). |
| `infra/`, `scripts/` | `compose.yaml` (PostgreSQL), `compose.workbench.yaml` + `start_workbench.ps1` (khởi chạy DB + Workbench), `check_docs.py` (kiểm tra link Markdown và header skill). `check_architecture.py` còn là placeholder. |
| `docs/` | Đặc tả gốc v1.1, `BUSINESS_RULES.md`, `GLOSSARY.md`, `DATA_MODEL.md`, `MODULE_BOUNDARIES.md`, `SECURITY_MODEL.md`, `CODING_STANDARDS.md`, `ERROR_HANDLING.md`, `TESTING.md`, `docs/api/README.md`, hồ sơ module, `CHANGELOG.md` và `handoffs/`. |

## 3. Luồng phát triển & vận hành hiện hành

- **Kiến trúc mục tiêu:** Frontend riêng → HTTPS `/api/v1` và External LLM → HTTPS MCP → Application Services trong Modular Monolith → PostgreSQL 16 trên VPS.
- **Workflow phát triển bằng Agent:** Người dùng đưa yêu cầu → Coordinator phân tích BR/AC & lập checkpoint (`resume-task`) nếu dài → điều phối agent chuyên trách (`orchestrate-work`) → kiểm thử thật → cập nhật `CURRENT_STATE.md` & `CHANGELOG.md` (`maintain-docs`) → báo cáo ngắn bằng tiếng Việt kèm hướng dẫn kiểm thử.

## 4. Kết quả kiểm tra gần nhất (26/11/2026)

| Lệnh chạy (từ `knowledge-neural-network/`) | Kết quả thật |
|---|---|
| `powershell -ExecutionPolicy Bypass -File scripts/start_workbench.ps1` | Đạt — `knn-local-db-1` healthy, `knn-local-workbench-1` chạy tại `http://127.0.0.1:8765`. |
| `py -3 backend/tests/integration/workbench_http.py http://127.0.0.1:8765` | Đạt — 3/3 test suite (static assets, Knowledge Orbit read-only, toàn bộ vòng đời CRUD + auto-link + reconnect + bulk unlink + version 409 + quota 1 kho & 50 Node). |
| `docker compose -f infra/compose.yaml exec -T db sh /knn/tests/test-db.sh` | Đạt — migration chạy lặp 2 lần, kiểm tra ràng buộc & rollback DB tạm thành công. |
| `py -3 scripts/check_docs.py` | Đạt — kiểm tra toàn bộ liên kết Markdown cục bộ và frontmatter 10 skill không lỗi. |

## 5. Điểm chưa triển khai (tiếp theo)

- Tách và xây dựng các module production `/api/v1` (FastAPI): `identity` (email + password + OTP), `repositories`, `knowledge_graph`, `community` (public list + vote), `import_export`, `ai`, `mcp_access` (MCP tools + proposal/approval) và `administration`.
- Nối giao diện đồ thị 2D/3D (Knowledge Orbit) vào backend `/api/v1` trong `frontend/src/`.
