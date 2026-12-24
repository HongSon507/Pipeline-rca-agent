# VSF Pipeline

Control plane sinh pipeline ELT từ yêu cầu tiếng Việt: agent đề xuất spec, code tất định render và kiểm tra,
người duyệt rồi mới deploy. Đặc tả hệ thống đích nằm ở [SPEC_1.md](SPEC_1.md).

## Hiện trạng

- `web/`: giao diện prototype, dữ liệu mô phỏng, chưa nối backend.
- `src/`: khung backend FastAPI + LangGraph, mới có agent mẫu.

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
cp .env.example .env                 # agent mẫu chưa gọi LLM nên chưa cần OPENAI_API_KEY
uvicorn src.main:app --reload --port 8000
```

Hoặc chạy backend bằng Docker: `docker compose up --build` (cũng cần file `.env`).

## Kiểm thử

```bash
pytest tests/
ruff check src/ tests/
cd web && npm run typecheck && npm test && npm run build
```

## Cấu trúc

```
src/       Backend: agents/, api/, models/, services/
tests/     Test backend
web/       Giao diện Next.js
docs/      Sơ đồ kiến trúc
scripts/   setup.sh
```

## License

[MIT](LICENSE)
