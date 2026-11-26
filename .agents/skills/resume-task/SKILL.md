---
name: resume-task
description: Lưu checkpoint định kỳ và khôi phục chính xác task KNN sau khi đạt giới hạn usage, mất kết nối, mở chat mới hoặc bàn giao giữa Codex, Claude và Antigravity.
---

# Checkpoint & Tiếp diễn khi gián đoạn (Usage Limit / Chuyển Agent)

Skill này đảm bảo mọi công việc dài có thể dừng đột ngột (hết usage, rớt mạng, đổi công cụ giữa **Codex ↔ Claude ↔ Antigravity**) mà phiên tiếp theo vẫn nối tiếp chính xác, không làm lại từ đầu và không làm hỏng dữ liệu.

## 1. Chủ động ghi Checkpoint trong lúc làm

- **Khi nào tạo:** Ngay khi bắt đầu task gồm từ 3 bước trở lên hoặc chạm nhiều file, tạo `docs/development/handoffs/<task-id>.md` theo mẫu `.agents/templates/HANDOFF_TEMPLATE.md` với trạng thái `active`.
- **Nhịp cập nhật bắt buộc (chống mất tiến độ đột ngột):**
  1. Trước khi viết/sửa loạt file lớn đầu tiên (ghi rõ hợp đồng đã chốt và danh sách file dự kiến).
  2. Sau mỗi mốc đã hoàn thành (ví dụ: xong migration, xong service backend, xong UI, xong test).
  3. Trước khi chạy lệnh lâu hoặc có side effect (Docker build, migration, seed, import).
- **Thông tin tối thiểu trong checkpoint:**
  - `Trạng thái` (`active` / `blocked` / `completed`) + ngày giờ cập nhật + agent vừa làm.
  - Danh sách file **đã hoàn chỉnh**, file **đang dở / còn thiếu**, và hợp đồng API/DB đang dùng.
  - Trạng thái thực tế của Docker/PostgreSQL/migration/seed (đã chạy hay chưa, lệnh xác minh).
  - **Bước tiếp theo cụ thể** (1–3 đầu việc rõ ràng để phiên sau bắt tay làm ngay).

## 2. Quy trình khôi phục khi bắt đầu phiên mới (hoặc chuyển agent)

1. **Nạp ngữ cảnh tối thiểu:** Đọc yêu cầu mới nhất của người dùng → `docs/development/CURRENT_STATE.md` → file checkpoint tương ứng trong `docs/development/handoffs/`.
2. **Đối chiếu với sự thật trên đĩa (không tin mù vào checkpoint):**
   - Nếu thư mục có Git: chạy `git status -sb`, `git diff --stat`, kiểm tra file chưa track.
   - Nếu chưa dùng Git: liệt kê các file nhắc trong checkpoint, đọc nội dung thực tế để xác định file nào đã xong, file nào viết dở hoặc chưa tồn tại (ví dụ `index.html` gọi `app.js` nhưng `app.js` chưa có).
3. **Xác minh side effect trước khi chạy lại:**
   - Với PostgreSQL / Docker: kiểm tra container đang chạy, bảng `schema_migrations`, dữ liệu đã seed hay chưa trước khi chạy lại migration/seed.
   - Giữ nguyên thay đổi hợp lệ người dùng hoặc agent trước đã làm; chỉ sửa phần thiếu hoặc sai hợp đồng.
4. **Nếu không có checkpoint:** Dựng lại trạng thái từ `CURRENT_STATE.md`, `CHANGELOG.md`, các file code/test hiện có, rồi ghi ngay checkpoint mới kèm các giả định cần kiểm tra.

## 3. Thực thi tiếp và Đóng Checkpoint

- Thực hiện từ bước chưa hoàn tất đầu tiên trong checkpoint, giữ nhịp cập nhật checkpoint nếu task còn dài.
- Khi tất cả tiêu chí nghiệm thu đạt:
  1. Cập nhật `docs/development/CURRENT_STATE.md` và `docs/development/CHANGELOG.md`.
  2. Đổi trạng thái checkpoint sang `completed`, ghi rõ ngày hoàn tất và bằng chứng kiểm thử cuối.
  3. Báo cáo ngắn cho người dùng bằng tiếng Việt những gì đã nối tiếp được từ phiên trước và kết quả cuối cùng.
