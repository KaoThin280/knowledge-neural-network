# Chiến lược Kiểm thử (Testing)

## 1. Các tầng kiểm thử theo giai đoạn

| Tầng | Phạm vi & Công cụ | Lệnh chạy chuẩn (từ `knowledge-neural-network/`) |
|---|---|---|
| Docs & Skills | Kiểm tra toàn bộ link Markdown cục bộ và frontmatter skill | `python scripts/check_docs.py` (hoặc `py -3 scripts/check_docs.py`) |
| Database Integration | Chạy migration lặp 2 lần, kiểm tra ràng buộc graph, cascade, rollback, `refresh_admin_statistics()` trên PostgreSQL thật trong DB tạm | `docker compose -f infra/compose.yaml exec -T db sh /knn/tests/test-db.sh` |
| Workbench HTTP Integration | Kiểm tra end-to-end CRUD kho/Node/alias/section/category/edge/auto-link/reconnect/quota/version qua HTTP thật | Chạy `backend/tests/integration/workbench_http.py` hướng vào instance workbench |
| Backend Unit & Contract (khi có `/api/v1` & MCP) | Unit test matcher/auto-link, quota đồng thời, quyền owner vs non-owner, MCP proposal/approval parity | `pytest` (sẽ cấu hình trong `pyproject.toml` khi triển khai module `/api/v1`) |
| Frontend / UI | Kiểm tra flow CRUD, chuyển 2D/3D, xử lý conflict 409, responsive | Kiểm thử thủ công qua trình duyệt hoặc E2E khi dựng SPA chính |

## 2. Nguyên tắc báo cáo kết quả kiểm thử

- Luôn ghi rõ **thư mục chạy**, **lệnh chính xác** và **kết quả thật** trong báo cáo hoàn tất và `CHANGELOG.md`.
- Nếu có phần chưa chạy được (ví dụ môi trường chưa mở Docker hoặc chưa cài package), nêu rõ phần chưa chạy thay vì suy đoán đạt.
- Mọi kiểm thử ghi dữ liệu vào PostgreSQL thật phải tự dọn dữ liệu test (rollback hoặc xóa tài nguyên test) để không làm bẩn kho mẫu Knowledge Orbit.
