---
name: debug-issue
description: Điều tra, tái hiện và sửa lỗi trên KNN dựa trên bằng chứng log/test thực tế, đồng thời bổ sung test hồi quy và ghi chú khắc phục.
---

# Điều tra và sửa lỗi (Debugging)

## Quy trình

1. **Thu thập triệu chứng:** Ghi rõ bước tái hiện, môi trường (Docker/local/browser), HTTP status, `X-Request-ID`, log server hoặc lỗi console (loại bỏ secret/password nếu có).
2. **Tách giả thuyết khỏi nguyên nhân gốc:** Kiểm tra trực tiếp file, truy vấn DB hoặc response thực tế trước khi sửa; không sửa mò nhiều chỗ cùng lúc.
3. **Bổ sung test tái hiện (khi khả thi):** Viết test thất bại trước khi sửa để chứng minh lỗi đã bị bắt.
4. **Sửa đúng nguyên nhân gốc & xác minh:** Sửa tối thiểu trong phạm vi ảnh hưởng, chạy lại test hồi quy cùng các test liên quan.
5. **Ghi nhận kiến thức tái sử dụng:** Cập nhật `TROUBLESHOOTING.md` (của module hoặc `docs/operations/TROUBLESHOOTING.md`) nếu lỗi dễ gặp lại, đồng thời cập nhật `CHANGELOG.md` và `CURRENT_STATE.md`.

## Kết quả bàn giao (Tiếng Việt)

- Nguyên nhân gốc đã xác nhận, phần đã sửa, lệnh kiểm chứng và kết quả thật.
