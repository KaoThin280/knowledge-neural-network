# Changelog

Mỗi mục ghi nhận ngày, phạm vi task/BR-AC, thay đổi quan sát được, module/hợp đồng liên quan, lệnh kiểm tra đã chạy + kết quả thật và điểm còn mở.

## 2026-11-26 · Đồng bộ tài liệu, chuẩn hóa Agent/Skill đa nền tảng và hoàn thiện Local Workbench

- **Đồng bộ tài liệu Markdown theo Baseline v1.1:**
  - Cập nhật `knowledge-sphere/{README,PROJECT_OVERVIEW,SRS}.md` từ bản thảo Knowledge Sphere cũ sang đồng bộ với `knowledge_neural_network_specification.md` v1.1 (Guest xem public, quota 1 kho / 50 Node ở backend, nhiều Category, Edge vô hướng, AI/MCP trong phạm vi, PostgreSQL trên VPS).
  - Hoàn thiện các tài liệu lõi trong `docs/`: `BUSINESS_RULES.md`, `GLOSSARY.md`, `MODULE_BOUNDARIES.md`, `SECURITY_MODEL.md` (bảo mật thực dụng, không quá strict), `CODING_STANDARDS.md`, `ERROR_HANDLING.md`, `TESTING.md`, `docs/api/README.md`, `docs/modules/knowledge_graph/README.md`.
- **Hệ thống Agent & Skill nhất quán cho Codex, Claude Code và Antigravity:**
  - Tạo `CLAUDE.md`, `GEMINI.md`, `.agents/rules/knn-core.md`, 5 vai trò subagent tại `.claude/agents/{db-architect,backend-api-dev,mcp-engineer,frontend-ui-dev,qa-doc-reviewer}.md`, và cập nhật `AGENTS.md`, `backend/AGENTS.md`, `frontend/AGENTS.md`.
  - Bổ sung 2 skill mới (`orchestrate-work`, `frontend-ui`) và nâng cấp chuẩn hóa toàn bộ 10 skill trong `.agents/skills/` (đặc biệt `resume-task` cho kịch bản gián đoạn usage / chuyển đổi giữa Codex ↔ Claude ↔ Antigravity).
- **Tiếp diễn và hoàn thiện Local Workbench (từ handoff `local-workbench` của Codex):**
  - Mở rộng `backend/src/knn/modules/workbench.py`, `backend/src/knn/interfaces/http/workbench.py` và `scripts/start_workbench.ps1` hỗ trợ đầy đủ Repo CRUD, Node CRUD (aliases, ordered sections, nhiều Categories, manual edges), `POST /api/repos/{rid}/nodes/{nid}/auto-link` (ranh giới từ, giữ cạnh thủ công, báo alias mơ hồ), xóa Node chuyển liên kết (`reconnect_to`, tự cập nhật Home Node), và `POST /api/repos/{rid}/unlink` (node/category/all).
  - Viết hoàn chỉnh `frontend/workbench/app.js` cùng cập nhật `index.html`, `style.css`.
  - Hoàn thiện bộ test tích hợp `backend/tests/integration/workbench_http.py` và đóng `docs/development/handoffs/local-workbench.md`.
- **Kiểm tra đã chạy (từ `knowledge-neural-network/`):**
  - `powershell -ExecutionPolicy Bypass -File scripts/start_workbench.ps1` → Đạt (`knn-local-db-1` healthy, `knn-local-workbench-1` chạy tại `http://127.0.0.1:8765`).
  - `py -3 backend/tests/integration/workbench_http.py http://127.0.0.1:8765` → Đạt (`Ran 3 tests in 1.810s — OK`).
  - `docker compose -f infra/compose.yaml exec -T db sh /knn/tests/test-db.sh` → Đạt (`Database integration checks passed; test data rolled back.`).
  - `py -3 scripts/check_docs.py` → Đạt (kiểm tra liên kết Markdown cục bộ và 10 skill).
- **Điểm còn mở:** Chưa triển khai production `/api/v1` (FastAPI), Auth OTP, MCP server và SPA 2D/3D trong `frontend/src/`.

## 2026-11-26 · Nạp kho mẫu Knowledge Orbit

- Từ database chưa có user/kho/Node, tạo kho mẫu public với 49 Node, 82 Edge và 8 Category lấy từ HTML. Giữ màu, tóm tắt, mô tả tiếng Việt, Node độc lập và Home Node Python. Script seed đối chiếu dữ liệu trước khi commit và làm mới thống kê quản trị.

## 2026-11-26 · Xác minh sau gián đoạn

- Khởi động lại container với volume cũ. Đối chiếu SHA-256 của revision `001_baseline` trong `knn` với migration trên đĩa, hai giá trị trùng khớp. Chạy lại `test-db.sh` thành công trên database tạm. Hoàn tất bàn giao tại repo Desktop.

## 2026-11-25 · Database foundation

- Áp dụng `001_baseline` với 22 bảng nghiệp vụ, quan hệ graph cùng repo và thống kê quản trị ngày UTC. Cập nhật đặc tả gốc lên v1.1 với quota ở backend, ngoại lệ số kho cho `system_admin` và cờ `is_sample`.
- Thêm Docker Compose cho DB, volume bền vững và giới hạn tài nguyên. Docker Desktop báo healthy, 1 CPU / 1280 MiB, không publish cổng 5432 ra host.
- Chạy `test-db.sh` trên PostgreSQL 16.16, áp migration hai lần, kiểm tra ràng buộc, cascade, rollback và refresh snapshot. Đã kiểm tra `pg_dump`/`pg_restore` vào DB riêng rồi chạy lại test thành công. Chưa benchmark tải trên VPS hay triển khai API/MCP.

## 2026-11-25 · Chuẩn bị bộ phát triển

- Đối chiếu Word, đặc tả v1.0 và HTML. Đồng bộ README, tổng quan và SRS của prototype về quota, Category, Edge, phạm vi AI/MCP và triển khai PostgreSQL trên VPS.
- Hợp nhất chỉ dẫn agent, lập bản đồ scaffold và quy định cập nhật hiện trạng cùng changelog sau mỗi task.
- Bổ sung hướng dẫn migration, hợp đồng backend/MCP và checkpoint tiếp diễn theo task. Chưa triển khai dịch vụ nghiệp vụ.
- Kiểm tra bộ tài liệu ngày 25/11/2026 bằng `python scripts/check_docs.py` (99 Markdown và 8 skill).
