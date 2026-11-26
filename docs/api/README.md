# Hợp đồng REST và MCP

Nguồn chuẩn nghiệp vụ: [Đặc tả v1.1 §10, §14](../product/sources/knowledge_neural_network_specification.md) và [ERROR_HANDLING.md](../engineering/ERROR_HANDLING.md).

## 1. Local Workbench API (Đang hoạt động tại `http://127.0.0.1:8765`)

Adapter cục bộ tại `backend/src/knn/interfaces/http/workbench.py` gọi `backend/src/knn/modules/workbench.py`. Chỉ chấp nhận request từ `localhost`/`127.0.0.1`, mọi response đều gắn header `X-Request-ID`.

| Method | Path | Chức năng | Ghi chú contract |
|---|---|---|---|
| `GET` | `/` , `/app.js`, `/style.css` | Giao diện Local Workbench | Phục vụ file tĩnh từ `frontend/workbench/` |
| `GET` | `/api/repos` | Danh sách kho (kho của tài khoản thử + kho `public`) | Trả `editable`, `is_sample`, `node_count`, `version` |
| `POST` | `/api/repos` | Tạo kho mới | Body `{name, description?, visibility?}`; trả `409` nếu vượt quota 1 kho (BR-01) |
| `GET` | `/api/repos/{rid}` | Chi tiết kho kèm danh sách `nodes` đầy đủ | Gồm `aliases`, `sections`, `categories`, `neighbors`, `version` |
| `PUT` | `/api/repos/{rid}` | Sửa tên, mô tả, `visibility`, `home_node_id` | Bắt buộc `version` (trả `409` nếu cũ); kho mẫu trả `403` |
| `DELETE` | `/api/repos/{rid}` | Xóa kho | Bắt buộc `version` |
| `POST` | `/api/repos/{rid}/nodes` | Tạo Node mới | Hỗ trợ `name`, `aliases`, `categories`, `brief`, `description`, `sections`, `neighbors`, `auto_link`; chặn trùng tên & vượt 50 Node (`409`) |
| `PUT` | `/api/repos/{rid}/nodes/{nid}` | Cập nhật Node và liên kết | Bắt buộc `version`; hỗ trợ `auto_link: true` |
| `DELETE` | `/api/repos/{rid}/nodes/{nid}` | Xóa Node (có tùy chọn chuyển liên kết) | Body `{version, reconnect_to?}`; chạy 1 transaction và tự cập nhật `home_node_id` |
| `POST` | `/api/repos/{rid}/nodes/{nid}/auto-link` | Quét `description` chính để bổ sung liên kết tự động | Giữ nguyên cạnh thủ công; trả `{node, added_neighbors, ambiguous_links}` |
| `POST` | `/api/repos/{rid}/unlink` | Hủy liên kết theo phạm vi | Body `{scope: "node", node_id}` hoặc `{scope: "category", category}` hoặc `{scope: "all"}` |

## 2. Production REST `/api/v1` & MCP Tools (Dự kiến — chưa đăng ký router/server)

Khi triển khai API chính thức và MCP:
- REST `/api/v1` tổ chức theo các nhóm `/auth`, `/users/me`, `/repositories`, `/nodes`, `/categories`, `/edges`, `/community`, `/votes`, `/ai`, `/imports`, `/exports`.
- MCP server/adapter trong `backend/src/knn/interfaces/mcp/` gọi chung application services với REST.
- Tool đọc (`list_repositories`, `get_repository`, `search_nodes`, `get_node`, `get_neighbors`, `get_graph_context`) kiểm tra `user + repository + scope` mỗi lần gọi; tool ghi tạo `change_proposals` kèm `base_versions` và chỉ commit sau khi chủ kho duyệt (BR-17).
