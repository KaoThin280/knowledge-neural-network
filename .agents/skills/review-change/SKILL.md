---
name: review-change
description: Rà soát code và thay đổi trên KNN về đúng nghiệp vụ BR/AC, ranh giới Modular Monolith, toàn vẹn dữ liệu, kiểm thử và bảo mật mức thực dụng.
---

# Rà soát thay đổi (Pragmatic Code Review)

## Tiêu chí ưu tiên (từ cao xuống thấp)

1. **Đúng nghiệp vụ (BR/AC):** Quota 1 kho/user thường & 50 Node/kho có khóa hàng `FOR UPDATE`, Edge vô hướng chuẩn hóa `node_a_id < node_b_id`, auto-link giữ cạnh thủ công, xóa reconnect nguyên tử, Home Node vs Current Node tách biệt.
2. **Ranh giới kiến trúc:** HTTP và MCP gọi chung application services; không nhét luật nghiệp vụ hay SQL rải rác vào router/UI.
3. **Toàn vẹn dữ liệu & đồng thời:** Có kiểm tra `version` trả `409 Conflict`, transaction bao trọn thao tác nhiều bảng, không để lại dữ liệu nửa vời khi lỗi.
4. **Bảo mật thực dụng (không quá strict):** Chặn sửa kho người khác, không rò rỉ kho `private`, parameterized SQL, không chèn HTML thô gây XSS, không lộ secret trong Git/log, AI/MCP ghi qua proposal + approval. **Không** bắt bẻ những yêu cầu bảo mật nặng không cần thiết ở giai đoạn MVP/local.
5. **Quy chuẩn & Tài liệu:** Comment tiếng Anh chỉ ở phần quan trọng/configurable; `CURRENT_STATE.md` và `CHANGELOG.md` khớp thực tế; bằng chứng test là thật.

## Kết quả bàn giao (Tiếng Việt)

- Liệt kê vấn đề theo mức độ (`Cao` / `Trung bình` / `Thấp`) kèm đường dẫn file, dòng code và gợi ý sửa cụ thể.
- Nêu rõ phần nào đã được kiểm chứng bằng test và phần nào chưa chạy test.
