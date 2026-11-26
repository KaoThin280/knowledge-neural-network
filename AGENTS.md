# Quy tắc làm việc trên Knowledge Neural Network (Codex / Claude / Antigravity)

> **Quy tắc giao tiếp & code:**
> - **Giao tiếp với người dùng và tài liệu dự án:** Tiếng Việt, ngắn gọn, đi thẳng vào kết quả.
> - **Chú thích trong code:** Tiếng Anh, **chỉ chú thích** các đoạn logic quan trọng (khóa transaction, bất biến graph, xử lý đồng thời) hoặc các tham số/cấu hình có thể tùy chỉnh (`configurable`). Không comment thừa.
> - **Bảo mật thực dụng (không quá strict):** Luôn giữ ranh giới quyền sở hữu, cách ly kho `private`, SQL có tham số, sanitize Markdown chống XSS, duyệt proposal trước khi AI/MCP ghi, không commit/log secret; nhưng không bày vẽ thủ tục bảo mật rườm rà làm chậm tiến độ phát triển MVP và kiểm thử cục bộ.

## 1. Tài liệu cần nạp khi bắt đầu phiên mới

1. [CURRENT_STATE.md](docs/development/CURRENT_STATE.md) — cấu trúc code, workflow, dịch vụ đang chạy và những gì đã kiểm chứng.
2. [PROJECT_SPEC.md](docs/product/PROJECT_SPEC.md) và các mục liên quan trong [đặc tả v1.1](docs/product/sources/knowledge_neural_network_specification.md).
3. `AGENTS.md` tại thư mục con bị tác động (`backend/AGENTS.md`, `frontend/AGENTS.md`) và hồ sơ module tại `docs/modules/`.
4. Nếu đang tiếp tục công việc bị gián đoạn (hết usage / mất kết nối), đọc ngay checkpoint trong `docs/development/handoffs/` theo skill `resume-task`.

## 2. Workflow chuẩn cho mọi yêu cầu phát triển

1. **Nhận & phân tích yêu cầu:** Chuyển yêu cầu thành mục tiêu kiểm chứng được, xác định BR/AC liên quan, module sở hữu và phạm vi file. Với task nhiều bước hoặc dễ bị gián đoạn usage, tạo checkpoint trong `docs/development/handoffs/<task-id>.md` theo `resume-task` **trước khi sửa file đầu tiên**.
2. **Chọn & điều phối agent:** Dùng skill `orchestrate-work` để chọn vai trò phù hợp theo bảng bên dưới. Khi môi trường hỗ trợ subagent (Codex subagents, Claude `.claude/agents/`, Antigravity `invoke_subagent`), phân công rõ từng phần việc không chồng lấn file; task nhỏ có thể do 1 agent kiêm nhiệm nhưng vẫn giữ cùng trình tự.
3. **Thống nhất hợp đồng trước khi sửa song song:** Agent DB, Backend API, MCP và Frontend phải chốt schema dữ liệu, quyền, `version` và mã lỗi trước khi code song song. Mọi thay đổi hợp đồng phải báo lại cho bên phụ thuộc.
4. **Kiểm thử & tích hợp:** Chạy kiểm tra thực tế (docs, DB migration/test, HTTP/MCP/UI test). Không báo "đạt" cho kiểm tra chưa chạy.
5. **Cập nhật tài liệu bắt buộc sau mỗi task:**
   - Cập nhật [CURRENT_STATE.md](docs/development/CURRENT_STATE.md) phản ánh chính xác cấu trúc code, entry point, workflow và trạng thái kiểm thử mới nhất.
   - Thêm mục mới vào [CHANGELOG.md](docs/development/CHANGELOG.md) ghi nhận rõ ngày, thay đổi, module/hợp đồng liên quan và kết quả kiểm tra.
   - Cập nhật `docs/api/`, `docs/modules/`, `docs/architecture/DATA_MODEL.md` nếu có thay đổi hợp đồng hoặc schema.
   - Đóng checkpoint handoff (`completed`) khi đã nghiệm thu xong.
6. **Báo cáo hoàn tất (Tiếng Việt):** Tóm tắt ngắn quá trình & kết quả, file đã thay đổi, **cách kiểm tra** và **hướng dẫn chạy kiểm thử** (kèm thư mục chạy và lệnh cụ thể).

## 3. Bảng định tuyến Skill (`.agents/skills/`)

| Loại công việc / Vai trò | Skill chính | Ghi chú vai trò |
|---|---|---|
| Điều phối đa agent, chia việc, tích hợp | `orchestrate-work` | Luôn dùng cho yêu cầu gồm từ 2 mảng trở lên |
| Triển khai feature xuyên module | `implement-feature` | Gắn chặt BR/AC và test nghiệm thu |
| PostgreSQL, schema, migration, backfill | `database-migration` | Chạy test trên DB tạm, giữ quota ở backend |
| Use case backend & REST API | `backend-api` | Modular Monolith, transaction, optimistic `version` |
| MCP tool, scope theo repo, proposal/approval | `mcp-tool` | Gọi chung application service với REST |
| Giao diện web, Graph 2D/3D, Local Workbench | `frontend-ui` | Tách presentation khỏi domain data |
| Tái hiện và sửa lỗi | `debug-issue` | Tách giả thuyết và nguyên nhân gốc, thêm regression test |
| Rà soát chất lượng & kiến trúc | `review-change` | Kiểm tra ranh giới module, quyền, toàn vẹn dữ liệu |
| Đồng bộ tài liệu & trạng thái dự án | `maintain-docs` | Chốt `CURRENT_STATE.md`, `CHANGELOG.md`, `check_docs.py` |
| Checkpoint & tiếp diễn khi hết usage / ngắt phiên | `resume-task` | Hoạt động xuyên suốt giữa Codex, Claude và Antigravity |

## 4. Ràng buộc an toàn khi thao tác

- Giữ thay đổi gọn trong phạm vi task và có thể hoàn tác.
- Hỏi xác nhận người dùng trước khi xóa dữ liệu bền vững, chạy `git push` hoặc deploy thật.
- Xem thêm chi tiết kỹ thuật tại [CODING_STANDARDS.md](docs/engineering/CODING_STANDARDS.md), [MODULE_BOUNDARIES.md](docs/architecture/MODULE_BOUNDARIES.md) và [SECURITY_MODEL.md](docs/architecture/SECURITY_MODEL.md).
