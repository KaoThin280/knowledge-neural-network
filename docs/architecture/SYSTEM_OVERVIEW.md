# Kiến trúc mục tiêu

Frontend triển khai riêng, truy cập HTTPS API. Backend Python dạng Modular Monolith cung cấp HTTP và MCP, dùng chung application services và PostgreSQL trên VPS. Module sở hữu luật và persistence của mình. AI sử dụng tool có quyền theo repo và proposal khi cần ghi. UI dựng nhiều góc nhìn từ cùng snapshot.

Xem [đặc tả §13](../product/sources/knowledge_neural_network_specification.md) cho sơ đồ và phân rã module. [CURRENT_STATE](../development/CURRENT_STATE.md) cho biết thành phần nào đã có code, entry point hoặc test.

Trên VPS 2 vCPU / 4 GB, PostgreSQL chạy trong container riêng. Dự kiến đóng gói API và MCP trong một container backend. Xem [ngân sách tài nguyên](../operations/DEPLOYMENT.md) và [runbook PostgreSQL](../../backend/migrations/README.md).
