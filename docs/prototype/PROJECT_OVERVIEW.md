# Từ Knowledge Orbit đến Knowledge Neural Network

Người học viết lại khái niệm bằng lời của mình trong một Node, gắn alias và nhiều Category, rồi nối các khái niệm liên quan bằng Edge vô hướng. Node độc lập và nhiều cụm rời đều hợp lệ. 2D và 3D nhìn vào cùng một graph. Chọn Current Node thay đổi góc nhìn trong phiên. Đặt Home Node mới thay đổi điểm mở mặc định của kho.

Prototype minh họa các thao tác này bằng canvas và localStorage. Trong ứng dụng, trình duyệt lấy snapshot và gửi lệnh tới HTTP API. Backend quyết định quyền, quota và transaction. MCP và AI gọi cùng lớp nghiệp vụ. PostgreSQL đặt cùng VPS với backend và MCP, frontend triển khai riêng.

## Những quyết định thay cho bản Knowledge Sphere

| Chủ đề | Quyết định dùng khi phát triển |
|---|---|
| Kho và nội dung | Backend áp quota 1 kho/tài khoản thường và 50 Node/kho. Tài khoản hệ thống có thể sở hữu nhiều kho mẫu. Tên chính duy nhất sau chuẩn hóa trong kho. Description chính có thể rỗng. |
| Phân loại | Một Node có thể có nhiều Category trong kho. |
| Gợi ý liên kết | Chỉ quét Description chính, khớp tên hoặc alias theo chuẩn hóa Unicode và ranh giới từ. Yêu cầu chọn đích khi mơ hồ, giữ cạnh thủ công. |
| Xóa và nối lại | Chủ kho chọn Node nhận ở bước preview. Áp dụng thay đổi trong một transaction. |
| Cộng đồng | Chủ kho chủ động public. Guest xem. Người khác đăng nhập có thể vote hoặc hỏi AI trong quyền đọc. |
| Hạ tầng | Modular Monolith và PostgreSQL trên VPS. Supabase trong bản thảo cũ chỉ là phương án lịch sử. |
| Phạm vi | AI, MCP và import/export thuộc đặc tả hiện hành. Nhiều kho cho tài khoản thường, cộng tác và fork/merge nâng cao thuộc hướng mở rộng §17. |

[Hai nguồn sản phẩm](../product/PROJECT_SPEC.md) · [Bản đồ code hiện tại](../development/CURRENT_STATE.md)
Trong HTML, autoLink dùng includes trên tên hiển thị và thêm cạnh trực tiếp. Khi triển khai production, dùng BR-08–10 cho matcher, alias mơ hồ và bảo toàn liên kết thủ công.
