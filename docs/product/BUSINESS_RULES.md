# Quy tắc nghiệp vụ cốt lõi (Business Rules)

Nguồn chuẩn: [Đặc tả v1.1 §4](sources/knowledge_neural_network_specification.md). Dưới đây là bản tóm tắt thực hành để các agent đối chiếu nhanh khi thiết kế DB, Backend API, MCP và UI.

## 1. Quyền sở hữu và Quota

- **BR-01 (Quota kho):** Tài khoản thường tối đa **1 repository** (cấu hình tập trung ở backend, không hardcode unique `owner_id` trong DB). Tài khoản `system_admin` được miễn quota số kho để quản lý kho mẫu (`is_sample`).
- **BR-02 (Quota Node):** Tối đa **100 Node/repository** (đã nâng từ 50 theo cấu hình tập trung `KNN_NODE_QUOTA`), kiểm tra trong transaction có khóa hàng repository trên mọi đường ghi (HTTP, import, AI, MCP).
- **BR-03 (Mặc định private):** Kho mới tạo luôn là `private`; chuyển từ `public` sang `private` chặn quyền đọc của người khác ngay ở request tiếp theo.
- **BR-16 (Public chỉ đọc):** Kho công khai của người khác là read-only; AI/MCP trên kho đó chỉ được dùng tool đọc.

## 2. Node, Category và Edge

- **BR-04 & BR-05 (Cấu trúc Node):** `name` bắt buộc khác rỗng sau chuẩn hóa; `description` chính có mặt nhưng được phép là chuỗi rỗng; `other_names`, `categories` (N-N), `brief`, `sub_descriptions` đều tùy chọn.
- **BR-06 (Chuẩn hóa & duy nhất):** Chuẩn hóa bằng `trim` + Unicode NFC + `casefold`. Tên chính duy nhất trong phạm vi repository. Alias có thể lặp văn bản; khi mơ hồ phải hỏi người dùng chọn đích, không đoán ngầm.
- **BR-07 (Edge vô hướng):** Lưu theo cặp chuẩn hóa `node_a_id < node_b_id`, duy nhất trong cùng kho; cấm self-loop và cấm cạnh xuyên kho.
- **BR-08, BR-09, BR-10 (Auto-link):** Chỉ quét **Description chính** theo chuẩn hóa Unicode & ranh giới từ; mặc định chỉ đề xuất/thêm liên kết mới; **không bao giờ tự xóa** liên kết thủ công.
- **BR-11 & BR-12 (Xóa nâng cao):** Xóa Node chuyển liên kết yêu cầu chủ kho chọn **Node đích** rõ ràng (không suy ra "Node cha" cố định) và chạy trong 1 transaction. Hủy liên kết theo Category xóa các cạnh có ít nhất 1 đầu thuộc Category đó (có preview/xác nhận).
- **BR-13 (Home Node):** Nếu xóa Node đang là Home Node, cập nhật lại theo lựa chọn người dùng hoặc Node còn lại ổn định; kho rỗng thì `home_node_id = NULL`.

## 3. Bình chọn, AI/MCP và Tính nhất quán

- **BR-14 & BR-15 (Vote):** Tối đa 1 vote/user/repository (`+1` hoặc `-1`), cho phép đổi/rút, cấm tự vote kho mình. Tỷ lệ ủng hộ = `upvotes / (upvotes + downvotes) * 100%`.
- **BR-17 (AI/MCP Approval):** AI và MCP không tự commit thao tác ghi khi chưa có phê duyệt cụ thể của chủ kho cho proposal tương ứng.
- **BR-18, BR-19, BR-20 (Toàn vẹn & Nguồn sự thật):** Thay đổi nhiều bước phải nguyên tử (atomic); 2D và 3D dùng chung snapshot dữ liệu; **PostgreSQL** là nguồn dữ liệu chuẩn (không dùng `localStorage` làm dữ liệu tài khoản).
