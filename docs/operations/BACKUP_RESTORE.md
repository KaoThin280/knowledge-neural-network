# Sao lưu và kiểm tra phục hồi

Trên máy phát triển đã kiểm tra dump database knn với PostgreSQL 16.16, restore vào database tạm, rồi chạy bộ integration test thành công. Đây là bài kiểm tra round-trip cục bộ. Lịch backup ngoài VPS và RPO/RTO cần cấu hình khi triển khai.

Trong shell của container DB (`docker compose -f infra/compose.yaml exec db sh`), có thể kiểm tra lại bằng các lệnh sau. Chạy với database phát triển. Tệp trong /tmp chỉ phục vụ phép thử.

```sh
set -eu
restore_db="knn_restore_test_$$"
dump=$(mktemp)
createdb -U postgres "$restore_db"
trap 'dropdb -U postgres "$restore_db"; rm -f "$dump"' EXIT
pg_dump -Fc -U postgres knn -f "$dump"
pg_restore --exit-on-error -U postgres -d "$restore_db" "$dump"
psql -X -U postgres -d "$restore_db" -v ON_ERROR_STOP=1 -f /knn/tests/database.sql
exit
```

Vận hành thật cần giữ bản dump ngoài VPS, kiểm tra quyền truy cập, retention và diễn tập phục hồi từ chính bản ngoài máy.
