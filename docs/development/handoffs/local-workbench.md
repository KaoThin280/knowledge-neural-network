# Bàn giao local-workbench

- **Trạng thái & thời điểm cập nhật:** `completed` · `2026-11-26` · Agent nối tiếp & hoàn tất: `Antigravity` (nối tiếp từ phiên `Codex` bị gián đoạn kết nối)
- **Yêu cầu, phạm vi & BR/AC liên quan:** Hoàn thiện giao diện Local Workbench kết nối PostgreSQL 16 thật để kiểm thử CRUD kho và Node (BR-01, BR-02, BR-04..13, BR-16, AC-01..06); giữ kho mẫu `Knowledge Orbit` ở chế độ chỉ đọc.
- **Đã hoàn tất (bằng chứng thực tế):**
  - Backend service & HTTP adapter: `backend/src/knn/modules/workbench.py`, `backend/src/knn/interfaces/http/workbench.py` (Repo CRUD, visibility, Home Node, Node CRUD gồm aliases, ordered sections, nhiều Categories, manual undirected edges, auto-link từ Description chính có ranh giới từ & báo alias mơ hồ, xóa Node chuyển liên kết nguyên tử, hủy liên kết theo node/category/all, kiểm tra optimistic `version` và quota 1 kho / 50 Node).
  - Giao diện Local Workbench: `frontend/workbench/index.html`, `frontend/workbench/style.css`, `frontend/workbench/app.js`.
  - Hạ tầng & phân quyền role DB: `infra/compose.workbench.yaml`, `infra/workbench/Dockerfile`, `scripts/start_workbench.ps1` (cấp quyền bảng `node_aliases`, `node_sections` cho role `knn_workbench`).
  - Bộ test tích hợp HTTP: `backend/tests/integration/workbench_http.py`.
- **Lệnh đã chạy & kết quả thật:**
  - `powershell -ExecutionPolicy Bypass -File scripts/start_workbench.ps1` → `knn-local-db-1` healthy, migration `001_baseline` xác nhận, role `knn_workbench` cấp quyền thành công, `knn-local-workbench-1` chạy tại `http://127.0.0.1:8765`.
  - `py -3 backend/tests/integration/workbench_http.py http://127.0.0.1:8765` → `Ran 3 tests in 1.810s — OK`.
  - `docker compose -f infra/compose.yaml exec -T db sh /knn/tests/test-db.sh` → `Database integration checks passed; test data rolled back.`
- **Đóng task:** Đã cập nhật `docs/development/CURRENT_STATE.md`, `docs/development/CHANGELOG.md`, `docs/api/README.md` và xác minh bằng `check_docs.py`.
