# PostgreSQL 16 · migration và kiểm thử

Chạy các lệnh dưới đây từ thư mục có AGENTS.md gốc. Máy phát triển cần Docker Compose và Docker Engine ở chế độ Linux containers.

## Khởi tạo

Lần đầu trên **máy mới**, tạo file mật khẩu cục bộ với PowerShell. File nằm trong .gitignore. Giữ file này khi tái sử dụng volume. PostgreSQL chỉ đọc mật khẩu khởi tạo khi volume rỗng.

```powershell
if (!(Test-Path infra/.db-password)) {
    $bytes = New-Object byte[] 32
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    $rng.GetBytes($bytes)
    $rng.Dispose()
    [IO.File]::WriteAllText((Join-Path (Resolve-Path infra) '.db-password'), [Convert]::ToBase64String($bytes))
}
docker compose -f infra/compose.yaml up -d --wait db
docker compose -f infra/compose.yaml exec -T db sh /knn/migrations/apply.sh
```

Database phát triển là `knn`. Dùng `docker compose -f infra/compose.yaml exec db psql -U postgres -d knn` để kiểm tra trực tiếp. Compose giữ volume bền vững và chỉ cho truy cập cổng DB qua mạng Docker. Tài khoản postgres phục vụ bootstrap/migration cục bộ. Khi triển khai API/MCP, cấp role ứng dụng riêng với quyền trên dữ liệu cần dùng.

## Kiểm tra

```powershell
docker compose -f infra/compose.yaml exec -T db sh /knn/tests/test-db.sh
docker compose -f infra/compose.yaml exec -T db psql -U postgres -d knn -c 'TABLE schema_migrations'
```

Test tạo database tạm riêng, chạy migration hai lần, kiểm tra dữ liệu trong transaction rồi dọn database tạm. Lệnh `docker compose -f infra/compose.yaml stop db` dừng DB và giữ volume.

## Quy ước migration

Tên file SQL dùng số thứ tự ba chữ số và tên ngắn. Runner áp dụng theo tên, khóa theo transaction, ghi checksum cùng transaction với DDL. Giữ nguyên revision đã áp dụng và thêm migration tiếp theo nếu cần chỉnh sửa. Baseline dành cho database mới. Với dữ liệu thật, sao lưu và thử phục hồi vào database riêng trước khi nâng cấp. Khôi phục bằng bản backup đã kiểm chứng hoặc forward migration phù hợp.

## Ngân sách ban đầu

Trong VPS 2 vCPU/4 GiB, Compose giới hạn DB ở 1 CPU và 1280 MiB, 40 connection, shared_buffers 256 MiB và work_mem 4 MiB mỗi phép sort/hash. Container ứng dụng dự kiến dùng chung cho API và MCP, trần 0,75 CPU và 1280 MiB. Phần còn lại dành cho hệ điều hành, Docker, proxy và đỉnh tải. Đây là cấu hình khởi điểm; cần đo tải thực tế và giới hạn tổng pool của mọi worker trước khi triển khai.
