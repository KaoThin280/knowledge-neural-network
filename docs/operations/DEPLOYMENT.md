# Triển khai trên VPS 2 vCPU và 4 GB RAM

| Thành phần | CPU tối đa | RAM tối đa | Vòng đời |
|---|---:|---:|---|
| PostgreSQL | 1,00 vCPU | 1280 MiB | Container riêng và named volume cho dữ liệu. Chỉ thành phần nội bộ truy cập DB. |
| Backend API + MCP | 0,75 vCPU | 1280 MiB | Ngân sách dự kiến cho một container dùng chung code và application services, triển khai khi có entry point backend. |

Tổng trần container là 1,75 CPU và 2560 MiB. Phần dung lượng còn lại của VPS dành cho hệ điều hành, Docker, reverse proxy và backup. Frontend được host riêng. Đây là ngân sách khởi đầu; cần đo RSS, swap, số kết nối, p95 truy vấn và thời gian backup với workload thật trước khi điều chỉnh.

Xem [Compose cho PostgreSQL](../../infra/compose.yaml) và [runbook migration, kiểm thử](../../backend/migrations/README.md). Khi cập nhật production, tạo backup ngoài VPS, kiểm tra restore trên database riêng rồi mới lên lịch migration. Dữ liệu nằm trên volume qua các lần tạo lại container.
