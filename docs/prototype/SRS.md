# Yêu cầu và nghiệm thu

Theo [đặc tả v1.1](../product/sources/knowledge_neural_network_specification.md), §18 chứa toàn văn các UC và AC. Dùng mã ở đó trong task, test và changelog. Bảng này chỉ ra đường kiểm tra thích hợp.

| Phạm vi | Tiêu chí | Kiểm tra đại diện |
|---|---|---|
| Kho, quota | AC-01–02 | Qua backend, hai yêu cầu cùng thêm Node thứ 50 chỉ được ghi một lần. Tài khoản thường tạo kho thứ hai bị từ chối. Tài khoản hệ thống tạo được hai kho mẫu. Ở mức SQL, kiểm tra nhiều kho cùng owner và hơn 50 Node vẫn lưu được. |
| Nội dung và Edge | AC-03–06 | Round-trip alias, sections và nhiều Category. Thử cạnh ngược, tự nối, xuyên kho, alias mơ hồ và rollback khi reconnect lỗi. |
| Graph UI | AC-07 | Chọn tâm khác, chuyển từ 3D sang 2D, mở lại kho. Đối chiếu Home Node và tập Edge. |
| Community | AC-08–10 | Hai tài khoản và một Guest. Kiểm tra direct read sau public → private, đổi/rút vote và từ chối tự vote. |
| AI và MCP | AC-11 | Thử đọc với scope hợp lệ, thu hồi scope, từ chối proposal, duyệt proposal đã cũ. Đối chiếu dữ liệu trước/sau. |
| Import/export | AC-12 | JSON có version, mapping CSV/XLSX, Edge thiếu đích hoặc vượt quota phải rollback toàn bộ. |
| Vận hành | AC-13–14 | Kiểm tra kết nối DB nội bộ, secret phía server, khôi phục backup ngoài VPS vào môi trường thử. |

Đăng ký, OTP, hồ sơ và đánh giá ứng dụng theo §5. Admin và audit theo §16. Các mục tiêu hiệu năng ở §15 cần số đo khi có hệ thống chạy được.
