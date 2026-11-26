# Bảng thuật ngữ (Glossary)

Nguồn chuẩn: [Đặc tả v1.1 §2](sources/knowledge_neural_network_specification.md).

| Thuật ngữ | Định nghĩa thống nhất trong mã nguồn và tài liệu |
|---|---|
| **Repository (`repo`)** | Kho tri thức thuộc một `owner_id`, chứa metadata, `nodes`, `categories`, `edges` và `home_node_id`. |
| **Sample Repository** | Kho mẫu gắn cờ `is_sample = true` do `system_admin` sở hữu; chỉ hiển thị ở Community khi `visibility = 'public'`. |
| **Node** | Đơn vị kiến thức gồm `id` (UUID), `name`, `other_names` (aliases), `categories`, `brief`, `description` chính (Markdown), `sub_descriptions` (sections có thứ tự), `version`. |
| **Category** | Nhãn phân loại do người dùng đặt trong phạm vi một kho (quan hệ N-N với Node, tối đa 1 primary category). |
| **Edge / Link** | Liên kết vô hướng giữa 2 Node cùng kho (`node_a_id < node_b_id`), lưu `source` (`manual`, `auto`, `ai`, `import`). |
| **Home Node** | Node mặc định làm tâm khi mở kho, lưu bền vững trên `repositories.home_node_id`. |
| **Current Node** | Node đang được chọn làm tâm trong phiên xem UI; không tự ghi đè Home Node. |
| **Connected Component** | Cụm các Node có thể đi tới nhau qua Edge; một kho hợp lệ khi có nhiều cụm rời hoặc Node độc lập. |
| **Change Proposal** | Bản nháp thay đổi do AI hoặc MCP đề xuất kèm diff và `base_versions`, chờ chủ kho duyệt trước khi commit. |
| **Local Workbench** | Giao diện và HTTP adapter cục bộ (`127.0.0.1`) phục vụ kiểm thử trực tiếp CRUD kho/Node trên PostgreSQL thật trong giai đoạn phát triển. |
