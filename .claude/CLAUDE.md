# CLAUDE.md — VSF Pipeline RCA Agent

File này Claude Code đọc mỗi phiên. Đặc tả đầy đủ nằm ở [`docs/SPEC.md`](../docs/SPEC.md) và kế hoạch ở [`plans/pipeline-rca-agent.md`](../plans/pipeline-rca-agent.md).

## Dự án là gì

AI Agent giám sát pipeline dữ liệu và phân tích nguyên nhân gốc (RCA). Khi pipeline lỗi hoặc dữ liệu trễ, hệ thống tự thu thập bằng chứng (đã che bí mật), xếp hạng tối đa 3 giả thuyết kèm trích dẫn nguyên văn, tra `policy/playbook.yml` để đề xuất cách khắc phục, và **chỉ retry/backfill sau khi On-call duyệt** gắn với `action_hash`. Sau đó hệ thống kiểm chứng pipeline đã phục hồi.

## Mười luật cứng — không được vi phạm

1. **LLM chỉ đề xuất.** Định tuyến, chọn tham số hành động và thực thi là code tất định.
2. **Mọi retry/backfill cần phê duyệt của On-call gắn với `action_hash`.** Hash tính lại lúc duyệt và ngay trước khi gửi; lệch, quá hạn 30 phút hoặc có lần phân tích mới thì mất hiệu lực.
3. **Chỉ tác động môi trường, pipeline và số partition có trong `policy/environments.yml`.**
4. **Giả thuyết phải trích `evidence_id` thuộc sự cố và câu trích là chuỗi con nguyên văn của nội dung.** Không có trích dẫn hợp lệ thì kết quả là `unknown`.
5. **Trần gọi LLM (mặc định 4/sự cố) và USD ($0.25/sự cố, $5.00/ngày) đọc từ `policy/limits.yml`; bộ đếm tăng trước khi gọi.**
6. **Log là dữ liệu không tin cậy:** che bí mật trước khi lưu, đặt trong khối phân tách (`<<<UNTRUSTED_EVIDENCE_START>>>...<<<UNTRUSTED_EVIDENCE_END>>>`) khi đưa vào prompt; LLM không có tool ghi.
7. **Nhãn thật của sự cố không bao giờ nằm trong dữ liệu agent đọc được.**
8. **Không gửi lại mù:** tìm hành động theo tag (`vsf_action_id`) trước khi gửi; không chắc thì chuyển `NEEDS_HUMAN`.
9. **Audit chỉ thêm (`append-only`), ghi cùng transaction với đổi trạng thái.** Có trigger chặn UPDATE/DELETE ở tầng DB.
10. **Cổng trong `src/gates/` là hàm thuần và có unit test.** Dùng `logging`, không `print`. Frontend TypeScript không `any`, không `localStorage`/`sessionStorage`, không `dangerouslySetInnerHTML`.

## Ranh giới module

- `src/domain/`: Model pydantic bất biến, bảng chuyển trạng thái, canonical SHA-256 hash, loader policy. Không I/O mạng/DB.
- `src/gates/`: Hàm thuần kiểm allowlist, trích dẫn, ngân sách, khuyến nghị, phê duyệt. Không gọi LLM.
- `src/orchestrator/`: `OrchestratorReader` (chỉ đọc), `OrchestratorActor` (retry/backfill), client Dagster GraphQL. Không biết về sự cố.
- `src/agents/`: Graph LangGraph phân tích 4 node (`collect -> rca -> check -> recommend`). Không nhận `Actor`, không dùng checkpointer.
- `src/services/`: detect, collect, redact, execute, verify, llm, fake_llm. Không biết HTTP.
- `src/db/`: SQLAlchemy 2.0 ORM, Alembic migration, repository transaction. Không chứa quyết định nghiệp vụ.
- `src/api/` & `src/auth/`: FastAPI REST, Argon2, session DB + cookie HttpOnly/SameSite, CSRF Origin check, RBAC. **Không gọi Dagster, không gọi LLM.**
- `policy/`: `environments.yml`, `limits.yml`, `playbook.yml`, `expectations.yml`. Không bị code sửa.

## Lệnh kiểm chứng

```bash
.venv\Scripts\python.exe -m pytest tests -v
.venv\Scripts\python.exe -m ruff check src tests
.venv\Scripts\python.exe scripts/demo.py --fake-llm
cd web && npm run typecheck && npm run build && npx playwright test
```

## Những gì KHÔNG làm

- Không sửa `policy/*.yml` bằng code ứng dụng.
- Không thêm thư viện ngoài danh sách đã được chủ repo duyệt.
- Không dùng `localStorage`/`sessionStorage` hoặc `dangerouslySetInnerHTML` ở frontend.
- Không tự ý retry ở các ca cấm retry (`source_late`, `schema_change`, `data_quality`, `code_bug`, `credential`, `resource_limit`, `unknown`).
- Không đoán ý khi LLM trả sai định dạng — đánh lỗi schema và dừng/quay lại trong phạm vi trần ngân sách.
