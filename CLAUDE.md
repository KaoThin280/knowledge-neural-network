# Claude Code Instructions — Knowledge Neural Network

Đọc và tuân thủ đầy đủ [AGENTS.md](AGENTS.md) (quy tắc chung dùng chung với Codex và Antigravity).

## Nạp ngữ cảnh đầu phiên

1. [CURRENT_STATE.md](docs/development/CURRENT_STATE.md)
2. [PROJECT_SPEC.md](docs/product/PROJECT_SPEC.md) và các mục liên quan trong [knowledge_neural_network_specification.md](docs/product/sources/knowledge_neural_network_specification.md)
3. Checkpoint đang mở trong `docs/development/handoffs/` (nếu tiếp tục công việc bị gián đoạn)

## Giao tiếp, chú thích và bảo mật

- **Trả lời người dùng:** Tiếng Việt, ngắn gọn.
- **Chú thích code:** Tiếng Anh, chỉ cho logic quan trọng hoặc tham số cấu hình (`configurable`).
- **Bảo mật thực dụng:** Giữ chặt quyền sở hữu, cách ly `private`, parameterized SQL, sanitize Markdown, proposal approval cho AI/MCP, không lộ secret; tránh thủ tục quá rườm rà khi dev MVP/local.

## Skills và Subagents cho Claude Code

- **Skills dùng chung:** Tất cả quy trình chi tiết nằm tại `.agents/skills/<skill-name>/SKILL.md` (xem bảng định tuyến trong [AGENTS.md](AGENTS.md)). Luôn đọc file `SKILL.md` tương ứng trước khi thực hiện công việc thuộc mảng đó.
- **Subagents chuyên vai trò:** Khai báo tại `.claude/agents/`:
  - `db-architect` — PostgreSQL, migration, ràng buộc dữ liệu, seed.
  - `backend-api-dev` — Modular Monolith services và REST API.
  - `mcp-engineer` — MCP tools, scope theo repo, proposal & approval.
  - `frontend-ui-dev` — Giao diện Graph 2D/3D và Local Workbench.
  - `qa-doc-reviewer` — Kiểm thử tích hợp, review thực dụng, đồng bộ `CURRENT_STATE.md` & `CHANGELOG.md`.
- **Tiếp diễn khi hết usage:** Với task dài, tạo và cập nhật checkpoint tại `docs/development/handoffs/<task-id>.md` theo `.agents/skills/resume-task/SKILL.md` sau mỗi mốc quan trọng để phiên sau (Claude, Codex hoặc Antigravity) tiếp tục không mất tiến độ.
- **Bắt buộc khi xong task:** Cập nhật [CURRENT_STATE.md](docs/development/CURRENT_STATE.md), [CHANGELOG.md](docs/development/CHANGELOG.md), chạy kiểm tra và báo cáo tiếng Việt kèm hướng dẫn kiểm thử.
