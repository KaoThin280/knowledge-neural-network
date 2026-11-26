---
name: orchestrate-work
description: Điều phối yêu cầu phát triển trên KNN bằng cách chọn skill/agent phù hợp, chia việc không chồng lấn, tích hợp kiểm thử và chốt CURRENT_STATE cùng CHANGELOG.
---

# Điều phối công việc đa agent (Orchestrator)

Dùng skill này khi người dùng đưa một yêu cầu phát triển tính năng, sửa lỗi lớn hoặc công việc chạm từ 2 mảng trở lên (DB, Backend API, MCP, Frontend, Docs/QA).

## 1. Phân tích & Lập kế hoạch ngắn

1. Đọc `docs/development/CURRENT_STATE.md` và mục liên quan trong `docs/product/sources/knowledge_neural_network_specification.md`.
2. Xác định rõ: mục tiêu quan sát được, mã `BR`/`AC` liên quan, module sở hữu và danh sách file dự kiến tác động.
3. Nếu task nhiều bước hoặc có nguy cơ chạm giới hạn usage/mất kết nối, lập ngay file checkpoint `docs/development/handoffs/<task-id>.md` theo `resume-task` **trước khi chỉnh sửa file đầu tiên**.

## 2. Chọn vai trò & Phân công không chồng lấn

- **DB (`database-migration` / `db-architect`):** Schema PostgreSQL, migration 3 chữ số, seed, test DB.
- **Backend (`backend-api` / `backend-api-dev`):** Use case trong `modules/`, HTTP adapter mỏng, transaction/quota/version.
- **MCP (`mcp-tool` / `mcp-engineer`):** Tool schema, repo scope, proposal/approval và parity với HTTP.
- **Frontend (`frontend-ui` / `frontend-ui-dev`):** UI/Workbench, đồ thị 2D/3D, tiêu thụ API.
- **Debug / Review / Docs (`debug-issue`, `review-change`, `maintain-docs` / `qa-doc-reviewer`):** Tái hiện lỗi, rà soát thực dụng, chạy test tích hợp và đồng bộ tài liệu.

**Nguyên tắc điều phối trên từng nền tảng:**
- **Codex / Claude Code / Antigravity:** Khi có subagent, mỗi subagent nhận rõ: mục tiêu con, tập file được phép sửa (không trùng nhau), hợp đồng API/DB đã chốt, và lệnh kiểm tra phải chạy trước khi bàn giao.
- Với task nhỏ hoặc chỉ 1 mảng, 1 agent đảm nhiệm trực tiếp nhưng vẫn tuân theo thứ tự: **Chốt hợp đồng → DB → Service → Adapter (HTTP/MCP) → UI → Test → Docs**.

## 3. Tích hợp & Nghiệm thu bắt buộc

1. Gộp kết quả từ các agent, giải quyết phần giao nhau nếu có thay đổi hợp đồng.
2. Chạy bộ kiểm tra thực tế (ít nhất `check_docs.py` + test thuộc mảng đã sửa).
3. Cập nhật `docs/development/CURRENT_STATE.md` và `docs/development/CHANGELOG.md` theo `maintain-docs`.
4. Đóng checkpoint (`completed`) nếu đã hoàn tất toàn bộ tiêu chí.
5. Trả lời người dùng bằng **tiếng Việt** gồm 3 phần ngắn: (a) Quá trình & kết quả thay đổi, (b) Cách kiểm tra trực tiếp, (c) Lệnh chạy kiểm thử (kèm thư mục chạy) và phần chưa kiểm tra (nếu có).
