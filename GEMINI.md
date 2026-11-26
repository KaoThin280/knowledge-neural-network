# Antigravity Instructions — Knowledge Neural Network

Tuân thủ [AGENTS.md](AGENTS.md) và bộ rule tại [.agents/rules/knn-core.md](.agents/rules/knn-core.md).

## Cách Antigravity làm việc trên repo này

1. **Tự động nạp skills:** Antigravity đọc trực tiếp các skill trong `.agents/skills/*/SKILL.md` (dùng chung 100% với Codex và Claude). Trước mỗi mảng việc (DB, Backend API, MCP, Frontend, Resume), đọc `SKILL.md` tương ứng.
2. **Điều phối subagent:** Với task nhiều mảng độc lập (ví dụ DB + Backend + Frontend hoặc phân tích song song), dùng `invoke_subagent` (hoặc phân tách rõ vai trò theo `.claude/agents/*.md` làm mẫu prompt) sao cho mỗi subagent sở hữu một tập file không chồng lấn.
3. **Checkpoint chống gián đoạn usage:** Trước khi sửa file ở task dài hoặc trước lệnh tốn thời gian, ghi checkpoint tại `docs/development/handoffs/<task-id>.md` theo `resume-task` để bất kỳ phiên nào (Antigravity, Codex, Claude) đều nối tiếp được.
4. **Hoàn tất task:** Luôn cập nhật [CURRENT_STATE.md](docs/development/CURRENT_STATE.md), [CHANGELOG.md](docs/development/CHANGELOG.md), chạy `python scripts/check_docs.py` (hoặc `py -3`) cùng test liên quan, rồi báo cáo ngắn gọn bằng tiếng Việt kèm hướng dẫn kiểm thử.
