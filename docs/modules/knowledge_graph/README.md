# Module `knowledge_graph`

**Trạng thái:** Đã có bản chạy thử đầy đủ trên PostgreSQL thật trong **Local Workbench** (`backend/src/knn/modules/workbench.py`); chưa tách thành module production cho `/api/v1` và MCP.

## Trách nhiệm
Quản lý Node, `node_aliases`, `node_sections` có thứ tự, `categories` (N-N), `edges` vô hướng (`node_a_id < node_b_id`), `home_node_id`, auto-link theo chuẩn hóa Unicode & ranh giới từ, xóa Node chuyển liên kết (`reconnect_to`) và hủy liên kết hàng loạt.

## Ràng buộc & Bất biến nghiệp vụ
- Tham chiếu `BR-02`, `BR-04..13` trong [BUSINESS_RULES.md](../../product/BUSINESS_RULES.md) và [DATA_MODEL.md](../../architecture/DATA_MODEL.md).
- Chuẩn hóa tên/alias bằng Unicode NFC + `trim` + `casefold`.
- Kiểm tra quota 50 Node/kho sau khi khóa hàng repository (`SELECT ... FOR UPDATE OF r`) trong cùng transaction.
- Auto-link chỉ quét `description` chính, bảo vệ liên kết thủ công, báo danh sách ứng viên khi alias mơ hồ.

## Kiểm thử đã chạy
- `backend/tests/integration/workbench_http.py` đã xác minh CRUD Node, aliases, sections, multi-categories, manual/auto edges, reconnect delete, bulk unlink, version conflict `409` và quota 50 Node trên PostgreSQL 16 thật.

## Bước tiếp theo
Tách logic đồ thị khỏi `workbench.py` vào `backend/src/knn/modules/knowledge_graph/` để phục vụ đồng thời FastAPI `/api/v1`, AI Agent nội bộ và MCP tools.
