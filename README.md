# Pipeline RCA Agent

Agent giám sát pipeline dữ liệu: khi có lỗi thì thu thập log, metric và lineage, phân tích nguyên nhân gốc, đề xuất
cách khắc phục, và chỉ retry/backfill sau khi kỹ sư duyệt.

Đặc tả: [docs/SPEC.md](docs/SPEC.md). Kế hoạch xây: [plans/pipeline-rca-agent.md](plans/pipeline-rca-agent.md).

## Hiện trạng

Mới có khung: `src/` là FastAPI với `/health`, `web/` là một trang Next.js trống. Chưa có agent.

## Chạy

Giao diện (Node 24), mở <http://localhost:3000>:

```bash
cd web
npm ci
npm run dev
```

Backend (Python 3.11), Swagger ở <http://localhost:8000/docs>:

```bash
python3.11 -m venv .venv            # Windows: py -3.11 -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                 # chưa cần điền OPENAI_API_KEY
uvicorn src.main:app --reload --port 8000
```

Hoặc chạy backend bằng Docker: `docker compose up --build` (cũng cần file `.env`).

## Kiểm thử

```bash
pytest tests/
ruff check src/ tests/
cd web && npm run typecheck && npm run build
```

## Cấu trúc

```
src/       Backend FastAPI
tests/     Test backend
web/       Giao diện Next.js
scripts/   setup.sh
```

## License

[MIT](LICENSE)
