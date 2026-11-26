# Knowledge Neural Network

> **Mẹo mở workspace cho Agent:** Mở trực tiếp thư mục `knowledge-neural-network/` này trong **Codex**, **Claude Code** hoặc **Antigravity** để tự động nạp quy tắc (`AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `.agents/rules/`), bộ **10 skill** (`.agents/skills/`) và 5 subagent vai trò (`.claude/agents/`).

## Điểm khởi đầu cho mọi phiên phát triển

1. Đọc [AGENTS.md](AGENTS.md) (hoặc [CLAUDE.md](CLAUDE.md) / [GEMINI.md](GEMINI.md)).
2. Đọc [CURRENT_STATE.md](docs/development/CURRENT_STATE.md) để nắm cấu trúc code và trạng thái thực tế.
3. Tra mục liên quan trong [đặc tả gốc v1.1](docs/product/sources/knowledge_neural_network_specification.md) và [BUSINESS_RULES.md](docs/product/BUSINESS_RULES.md).

## Chạy thử & Kiểm tra nhanh

- **Khởi chạy PostgreSQL 16 + Local Workbench (`http://127.0.0.1:8765`):**
  ```powershell
  powershell -ExecutionPolicy Bypass -File scripts/start_workbench.ps1
  ```
- **Chạy kiểm thử tích hợp Workbench HTTP:**
  ```powershell
  py -3 backend/tests/integration/workbench_http.py http://127.0.0.1:8765
  ```
- **Chạy kiểm thử tích hợp PostgreSQL & migration:** xem [backend/migrations/README.md](backend/migrations/README.md).
- **Kiểm tra toàn bộ liên kết Markdown & header skill:**
  ```powershell
  py -3 scripts/check_docs.py
  ```
- **Khảo sát prototype đồ thị 2D/3D độc lập:** mở [knowledge_orbit_unified_home_node.html](docs/prototype/knowledge_orbit_unified_home_node.html) trên trình duyệt.
- **Tiếp diễn công việc bị gián đoạn (hết usage / mất kết nối):** xem `.agents/prompts/continue-work.md` hoặc yêu cầu agent dùng skill `resume-task` với file handoff tương ứng trong `docs/development/handoffs/`.
