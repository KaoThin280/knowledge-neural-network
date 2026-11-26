# Database foundation · completed · 25/11/2026

Đã áp dụng 001_baseline vào knn trên Docker Desktop, chạy test trên DB tạm, chạy lại migration và kiểm tra phục hồi pg_dump vào DB riêng. Container knn-local-db-1 healthy với volume knn-local_postgres_data. Tài khoản và kho phục vụ test chỉ có trong transaction đã rollback.

Các bước tái kiểm tra ở [runbook](../../../backend/migrations/README.md). Khi tiếp tục phát triển backend, bắt đầu từ policy quota trong [DATA_MODEL](../../architecture/DATA_MODEL.md). Xem revision đã áp dụng trước khi tạo migration tiếp theo.

26/11/2026 — Đã xác minh lại volume, checksum revision, giới hạn container và bộ integration test sau khi tiếp diễn.
