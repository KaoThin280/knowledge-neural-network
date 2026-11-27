# Bàn giao mvp-baseline-v1

- **Trạng thái & thời điểm cập nhật:** `completed` · `2026-11-26 14:35` · Agent hoàn tất: `Antigravity`
- **Yêu cầu, phạm vi & BR/AC liên quan:** Dựng MVP Baseline theo phương án A: FastAPI Modular Monolith `/api/v1`, JWT + OAuth2 (Password Bearer + Google OAuth2), Email OTP (`KNN_DEV_OTP`), Redis 7 cache (community/snapshot + JWT `jti` revocation + rate-limit), 4 module (`identity`, `repositories`, `knowledge_graph`, `administration`), và giao diện Knowledge Orbit 2D/3D (`frontend/app/`).
- **Đã hoàn tất (bằng chứng thực tế):**
  - Cấu hình & Docker: `.env.example`, `.env` (tự sinh local, đã gitignore), `infra/compose.app.yaml`, `infra/api/{Dockerfile,requirements.txt}`, `scripts/start_app.ps1`.
  - Lõi & Hạ tầng: `backend/src/knn/core/{config,errors,normalization,security}.py`, `backend/src/knn/infrastructure/{database/pool,cache/redis_cache}.py`.
  - 4 Modules & FastAPI: `backend/src/knn/modules/{identity,repositories,knowledge_graph,administration}/service.py`, `backend/src/knn/interfaces/http/api_v1.py`.
  - Frontend Baseline 2D/3D: `frontend/app/{index.html,styles.css,api.js,graph.js,app.js}`.
  - Integration Tests: `backend/tests/integration/api_v1_test.py`.
- **Lệnh đã chạy & kết quả thật:**
  - `powershell -ExecutionPolicy Bypass -File scripts/start_app.ps1` → Đạt (`knn-local-db-1`, `knn-local-redis-1`, `knn-local-api-1` đều `Healthy`, chạy tại `http://127.0.0.1:8000`).
  - `py -3 backend/tests/integration/api_v1_test.py http://127.0.0.1:8000` → Đạt (`Ran 4 tests in 1.973s — OK`).
- **Đóng task:** Đã cập nhật `CURRENT_STATE.md`, `CHANGELOG.md`, `docs/api/README.md` và xác minh `check_docs.py`.
