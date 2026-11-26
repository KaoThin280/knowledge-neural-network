# Ranh giới Module (Module Boundaries)

Backend áp dụng kiến trúc **Modular Monolith** trong `backend/src/knn/` (xem [SYSTEM_OVERVIEW.md](SYSTEM_OVERVIEW.md) và [Đặc tả v1.1 §13](../product/sources/knowledge_neural_network_specification.md)).

## 1. Cấu trúc lớp trong Backend

```text
backend/src/knn/
  interfaces/        # Thin adapters: http/, mcp/ — parse input, resolve actor, call module service, map errors
  modules/           # Business modules (each owns its rules, use cases, and persistence queries)
    identity/        # Users, sessions, email OTP, roles
    repositories/    # Repo CRUD, visibility, ownership, quota policy, Home Node
    knowledge_graph/ # Nodes, aliases, sections, categories, undirected edges, auto-link, reconnect
    community/       # Public listing, search/filter, repository votes, app reviews
    import_export/   # JSON/CSV/XLSX parsing, validation, atomic import/export
    ai/              # AI conversations, graph context retrieval, change proposals
    mcp_access/      # MCP client authorizations, scoped tool dispatch, proposal approval
    administration/  # Reports, moderation, admin_statistics snapshots
  core/              # Shared config, error base types, normalization helpers, transaction helpers
  infrastructure/    # DB pool/session, email sender, LLM client, structured logging
  bootstrap/         # App wiring, dependency injection, route & MCP registration
```

## 2. Quy tắc phụ thuộc (Dependency Rules)

1. **Adapters gọi Application Services:** `interfaces/http/` và `interfaces/mcp/` chỉ parse payload, xác thực danh tính, gọi use case của module và chuyển đổi response/error. Không viết logic nghiệp vụ hay SQL trực tiếp trong router/MCP handler.
2. **Dùng chung luật nghiệp vụ:** HTTP, AI nội bộ và MCP phải gọi cùng application services để đảm bảo parity về quyền, quota, version và transaction.
3. **Ranh giới dữ liệu giữa các module:** Mỗi module sở hữu các bảng PostgreSQL nêu trong [DATA_MODEL.md](DATA_MODEL.md). Module khác cần đọc hoặc thao tác phải đi qua contract/service công khai của module sở hữu, không truy vấn chéo trực tiếp bảng nội bộ (ngoại lệ có kiểm soát: truy vấn tổng hợp read-only của `administration`/`community` được ghi rõ trong hồ sơ module).
4. **Tách trình bày khỏi nghiệp vụ:** Tọa độ kéo thả 2D/3D, trạng thái trôi nổi và `view_mode` là presentation preferences (`user_view_preferences`), không thuộc dữ liệu lõi của `knowledge_graph`.
5. **Local Workbench hiện tại:** `backend/src/knn/modules/workbench.py` và `backend/src/knn/interfaces/http/workbench.py` là lát cắt cục bộ để test nhanh CRUD trên PostgreSQL thật trước khi tách đầy đủ vào `repositories/` và `knowledge_graph/`. Khi nâng lên `/api/v1`, chuyển dần logic về các module đích thay vì nhân đôi.
