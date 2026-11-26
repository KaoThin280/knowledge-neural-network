# Kiểm thử tích hợp PostgreSQL

Từ gốc dự án với container DB đang chạy:

```powershell
docker compose -f infra/compose.yaml exec -T db sh /knn/tests/test-db.sh
```

Script tạo database riêng, áp dụng baseline hai lần, chạy [các assertion](database.sql) rồi dọn database thử. Kiểm tra cả trường hợp DB cho phép nhiều kho/user và Node thứ 51 để chứng minh quota còn điều chỉnh được ở tầng ứng dụng. [Hướng dẫn dựng DB](../../migrations/README.md).
