# VSF Pipeline — AI Agent Giám Sát & Phân Tích Nguyên Nhân Gốc (RCA)

Agent giám sát pipeline dữ liệu: khi có lỗi hoặc dữ liệu trễ, hệ thống tự thu thập bằng chứng (log, metric, lineage, schema diff), phân tích nguyên nhân gốc có trích dẫn nguyên văn, đề xuất cách khắc phục theo playbook, và **chỉ retry/backfill sau khi kỹ sư On-call phê duyệt** gắn với `action_hash`.

Đặc tả đầy đủ: [docs/SPEC.md](docs/SPEC.md) · Kế hoạch: [plans/pipeline-rca-agent.md](plans/pipeline-rca-agent.md) · ADR Dagster: [docs/adr/001-dagster.md](docs/adr/001-dagster.md).

## Kiến trúc

- **Backend API (`src/main.py`, `src/api/`, `src/auth/`)**: FastAPI, xác thực Argon2 + session DB (cookie `HttpOnly`/`SameSite`), phân quyền `on_call` / `viewer`, kiểm tra CSRF Origin. Không giữ khóa LLM hay kết nối Dagster.
- **Worker (`src/worker.py`)**: Phát hiện lỗi, thu bằng chứng (đã che bí mật), chạy graph LangGraph RCA (`collect -> rca -> check -> recommend`), thực thi qua `OrchestratorActor` sau khi qua đủ cổng an toàn, kiểm chứng phục hồi.
- **Chính sách (`policy/`)**: `environments.yml`, `limits.yml`, `playbook.yml`, `expectations.yml` — do con người quản lý qua git.
- **Giao diện (`web/`)**: Next.js 16 + React 19 (Precision Light Ops), proxy cùng origin tới API, Light/Dark theme qua SSR cookie (không `localStorage`/`sessionStorage`), bảng đáp ứng mobile, log viewer văn bản thuần có highlight trích dẫn, sơ đồ Asset Lineage SVG, Schema Diff, hộp duyệt HITL dùng `<dialog>`.

## Chạy cục bộ nhanh (không cần OpenAI key hay Docker)

```bash
# 1. Cài đặt & migration DB
py -3.11 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m alembic upgrade head

# 2. Chạy demo trọn vẹn Scenario #3 & #4 với --fake-llm
.venv\Scripts\python.exe scripts/demo.py --fake-llm

# 3. Seed dữ liệu mẫu phong phú cho giao diện Web
.venv\Scripts\python.exe scripts/demo.py --seed-ui

# 4. Chạy Backend API (http://127.0.0.1:8000/docs)
.venv\Scripts\python.exe -m uvicorn src.main:app --reload --port 8000

# 5. Chạy Frontend Next.js (http://localhost:3000)
cd web
npm ci
npm run dev
```

Tài khoản mẫu khi chạy `--seed-ui`:
- On-call: `oncall@vsf.local` / `OnCall!2026`
- Viewer: `viewer@vsf.local` / `Viewer!2026`

## Chạy với Docker Compose (Postgres + pgvector + Dagster + API + Worker + Web)

```bash
cp .env.example .env
docker compose up --build
```

## Kiểm thử

```bash
.venv\Scripts\python.exe -m pytest tests -v
.venv\Scripts\python.exe -m ruff check src tests
cd web && npm run typecheck && npm run build && npx playwright test
```

## License

[MIT](LICENSE)
