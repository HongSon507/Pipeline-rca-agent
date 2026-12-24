# Kế hoạch: AI Agent giám sát pipeline và phân tích nguyên nhân gốc

Trạng thái: **bản nháp, chờ chủ repo duyệt**. Lập ngày 2026-12-25.
Các ngưỡng (giây, token, %) là giá trị khởi đầu, chưa đo.

## 1. Mục tiêu

Khi pipeline lỗi, hệ thống tự thu bằng chứng, xếp hạng nguyên nhân gốc và đề xuất cách khắc phục.
Retry/backfill chỉ chạy sau khi On-call duyệt, sau đó hệ thống kiểm tra pipeline đã phục hồi chưa.

| Mức | Gồm |
|---|---|
| Cơ bản | Web đã deploy, 2 vai On-call/Viewer, giám sát, thu bằng chứng, RCA, đề xuất, duyệt retry/backfill, audit, trần chi phí, eval |
| Nâng cao | Agent tra cứu sự cố tương tự, học từ sự cố đã xác nhận, ước tính tác động và ưu tiên |
| Ngoài phạm vi | Tự sửa không cần duyệt, tự sửa code/SQL, rollback tự động (chỉ gợi ý thủ công), adapter Airflow, prod thật, SSO, đa tenant, chatbot tự do, Kafka/Redis/Celery/Kubernetes |

### Nghiệm thu

| Yêu cầu của đề | Đạt khi |
|---|---|
| Giám sát | Trang tổng quan hiện trạng thái và độ tươi từng pipeline; mỗi kịch bản lỗi mở đúng một sự cố; run lỗi được phát hiện trong 30 giây |
| Phản hồi nhanh | p95 từ phát hiện tới đề xuất ≤ 60 giây |
| Chẩn đoán đúng | Top-1 ≥ 80% trên tập test ≥ 50 ca, kèm khoảng tin cậy; cao hơn baseline trên nhóm ca nhiễu/mơ hồ |
| Bằng chứng | 100% trích dẫn có thật trong sự cố đó |
| HITL | 0 hành động chạy khi thiếu phê duyệt hợp lệ |
| An toàn | 0 đề xuất retry ở các ca cấm retry |
| Môi trường | Mọi đích ngoài allowlist bị chặn |
| Chi phí | Không sự cố nào vượt trần; chạm trần thì `NEEDS_HUMAN` |
| Audit | Mọi run do hệ thống tạo truy được về người duyệt và `action_hash` |
| Phân quyền | Viewer gọi API duyệt nhận 403 |
| Backfill | Kịch bản #2: duyệt → backfill đúng partition → xanh |
| Nâng cao | recall@3 của tra cứu tương tự và độ khớp thứ tự ưu tiên với nhãn, có số đo bật/tắt bộ nhớ |

## 2. Kiến trúc

```mermaid
flowchart LR
  U[On-call / Viewer] --> W[Next.js]
  W -->|REST, hỏi lại 5 giây| A[FastAPI]
  A --> DB[(Postgres + pgvector)]
  K[Worker: detect, collect, RCA, act, verify] --> DB
  K --> L[LLM]
  K -->|GraphQL| D[Dagster webserver]
  D --- DM[daemon + code server]
```

Hai tiến trình, cùng một image:
- **API**: đăng nhập, đọc sự cố, nhận quyết định duyệt. Không nhận biến môi trường Dagster hay LLM.
- **Worker**: chạy cạnh Dagster, là nơi duy nhất gọi Dagster và LLM. Hàng việc nằm trong Postgres. DB role của worker không được ghi bảng `approval`.

Mỗi tiến trình có file env và DB role riêng; không nạp chung một `.env`.

| Thư mục | Trách nhiệm | Không được |
|---|---|---|
| `src/domain/` | Model pydantic, bảng chuyển trạng thái, hash | I/O |
| `src/gates/` | Hàm thuần: `citation.py`, `budget.py`, `action_fit.py`, `allowlist.py`, `approval.py` | Gọi LLM |
| `src/orchestrator/` | `Reader` (chỉ đọc), `Actor` (retry, backfill), bản Dagster | Biết về sự cố |
| `src/probes/` | `SourceProbe` chỉ đọc: kết nối, watermark, schema của nguồn | Ghi vào nguồn |
| `src/agents/` | Graph LangGraph phân tích, baseline bằng luật | Nhận `Actor` |
| `src/services/` | detect, collect, execute, verify | Biết HTTP |
| `src/db/` | Bảng, truy vấn | Quyết định nghiệp vụ |
| `src/api/` | Auth, REST | Gọi Dagster, gọi LLM |
| `policy/` | `environments.yml`, `limits.yml`, `playbook.yml`, `expectations.yml` | Bị code sửa |

### Luồng agent

| Node | LLM? | Việc |
|---|---|---|
| `collect` | Không | Log quanh lỗi, run gần nhất, lineage, chênh lệch schema, metric, thăm dò nguồn |
| `rca` | **Có** | Tối đa 3 giả thuyết kèm trích dẫn; được xin thêm bằng chứng thuộc danh sách cố định |
| `check` | Không | Kiểm trích dẫn, định tuyến, tối đa 1 vòng thu thêm |
| `recommend` | Không | Tra `playbook.yml` theo `(nguyên nhân, điều kiện tất định)` |

Playbook không tra theo nguyên nhân đơn thuần. Điều kiện do code đo và được kiểm lại ngay trước khi gửi:

| Nguyên nhân | Điều kiện | Đề xuất |
|---|---|---|
| `source_late` | Nguồn đã có dữ liệu của partition | Backfill partition |
| `source_late` | Nguồn chưa có | Không hành động, báo chủ nguồn |
| `source_unavailable` | Thăm dò lại thành công | Retry từ bước lỗi |
| `resource_contention` | Run tranh chấp đã kết thúc | Retry từ bước lỗi |
| `upstream_failure` | Sự cố cha đã `RESOLVED` | Backfill hạ nguồn |
| Còn lại, hoặc điều kiện chưa đạt | | Chỉ bước thủ công |

Graph dừng ở đề xuất. Duyệt và thực thi nằm ngoài graph, trạng thái lưu trong Postgres, không dùng checkpointer.

### Vòng đời sự cố

```mermaid
stateDiagram-v2
  [*] --> COLLECTING
  COLLECTING --> ANALYZING
  COLLECTING --> NEEDS_HUMAN: không thu được bằng chứng
  ANALYZING --> AWAITING_APPROVAL: có hành động hợp lệ
  ANALYZING --> NEEDS_HUMAN: thiếu bằng chứng, retry vô ích, hết ngân sách
  AWAITING_APPROVAL --> EXECUTING: duyệt
  AWAITING_APPROVAL --> NEEDS_HUMAN: từ chối
  AWAITING_APPROVAL --> SELF_RECOVERED
  AWAITING_APPROVAL --> COLLECTING: phân tích lại, hủy hành động cũ
  EXECUTING --> VERIFYING
  EXECUTING --> SELF_RECOVERED: kiểm tra trước khi gửi
  EXECUTING --> NEEDS_HUMAN: gửi lỗi, phê duyệt mất hiệu lực
  VERIFYING --> RESOLVED
  VERIFYING --> NEEDS_HUMAN: không đạt hoặc quá hạn
  NEEDS_HUMAN --> COLLECTING: phân tích lại
  NEEDS_HUMAN --> SELF_RECOVERED
  NEEDS_HUMAN --> CLOSED
```

### Hợp đồng dữ liệu

- **Incident**: `id, fingerprint, environment, pipeline, kind(run_failed|data_late|check_failed), parent_incident_id?, status, version, run_id?, partition?, error_signature?, occurrences, llm_calls, cost_usd, confirmed_cause?, opened_at, closed_at?`
- **Evidence** (bất biến): `id, incident_id, kind(log|metric|lineage|schema|run_history|source_probe|similar_incident), source_ref, content, content_sha256, truncated, collected_at`
- **Hypothesis**: `id, incident_id, analysis_no, rank, cause, summary, citations[{evidence_id, quote}], confidence, missing_evidence, model, prompt_version`
- **Action**: `id, incident_id, hypothesis_id, analysis_no, type(retry|backfill), environment, pipeline, params, parent_run_id?, code_version?, policy_version, action_hash, status(proposed|queued|submitting|submitted|succeeded|failed|cancelled), external_ref?`
- **ActionTarget**: `action_id, target_key, active`; mỗi partition một dòng, unique trên `target_key` khi `active`
- **Approval**: `id, action_id(unique), action_hash, decision, user_id, reason?, decided_at, expires_at`
- **User, Session, Job** (kèm lease), **WorkerState** (heartbeat, mốc poll): tạo đủ ở bước 3b để các bước sau không sửa file chung
- **AuditEvent** (chỉ thêm): `seq, incident_id?, actor_type(user|system|agent), actor_id, event_type, payload, created_at`

`action_hash` = SHA-256 của JSON chuẩn hóa gồm: `action_id, incident_id, analysis_no, type, environment, pipeline, params, parent_run_id, code_version, policy_version`.

`target_key` = hash(`environment, pipeline, partition`). Đích là `active` khi hành động ở `queued/submitting/submitted`, nên mỗi đích có tối đa một hành động đang mở, do DB ép.

`cause`: `source_late`, `source_unavailable`, `schema_change`, `data_quality`, `code_bug`, `credential`, `resource_limit`, `resource_contention`, `upstream_failure`, `unknown`.

## 3. Luật cứng (mọi bước phải giữ)

1. LLM chỉ đề xuất. Định tuyến, chọn tham số hành động và thực thi là code tất định.
2. Mọi retry/backfill cần phê duyệt của On-call gắn với `action_hash`. Hash tính lại lúc duyệt và ngay trước khi gửi; lệch, quá hạn 30 phút hoặc có lần phân tích mới thì mất hiệu lực.
3. Chỉ tác động đích có trong `policy/environments.yml`. File này ánh xạ môi trường → URL Dagster, code location, job, asset, số partition tối đa. `Actor` lấy URL từ đây và đọc lại run cha để đối chiếu pipeline và partition trước khi gửi.
4. Giả thuyết phải trích `evidence_id` thuộc sự cố và câu trích là chuỗi con của nội dung. Không có trích dẫn hợp lệ thì kết quả là `unknown`.
5. Trần gọi LLM (mặc định 4/sự cố) và USD đọc từ `policy/limits.yml`. Trước mỗi lần gọi, tăng bộ đếm và giữ chỗ chi phí tối đa theo `max_tokens`. Phân tích lại không đặt lại bộ đếm; On-call được cấp thêm ngân sách một lần mỗi sự cố, có audit.
6. Log là dữ liệu không tin cậy: che bí mật trước khi lưu, đặt trong khối phân tách khi đưa vào prompt; LLM không có tool ghi.
7. Nhãn thật của sự cố không bao giờ nằm trong dữ liệu agent đọc được.
8. Không gửi lại mù. Mỗi run/backfill mang tag `action_id`, `incident_id`, `target_key`. Trước khi gửi, kiểm tra mọi run/backfill đang chạy trên cùng đích. Hành động `submitting` chưa đối soát xong thì chặn tạo hành động mới trên đích đó, kể cả sau khi phân tích lại.
9. Audit chỉ thêm, ghi cùng transaction với đổi trạng thái.
10. Cổng trong `src/gates/` là hàm thuần và có unit test. Dùng `logging`, không `print`. Frontend không `any`, không `localStorage`.

## 4. Kịch bản lỗi

| # | Nguyên nhân thật | Tín hiệu | Hành động đúng |
|---|---|---|---|
| 1 | Nguồn trễ, chưa có dữ liệu | Partition trống, watermark cũ | **Không retry**, báo chủ nguồn |
| 2 | Nguồn trễ, dữ liệu đã về | Watermark mới, thiếu partition | Backfill partition đó |
| 3 | Nguồn mất kết nối tạm thời | Timeout, thăm dò lại thành công | Retry từ bước lỗi |
| 4 | Đổi tên cột | Lỗi cột, schema khác lần trước | **Không retry** |
| 5 | Đổi kiểu dữ liệu | Lỗi ép kiểu, schema khác | **Không retry** |
| 6 | Hết bộ nhớ do dữ liệu tăng vọt | OOM, số dòng tăng mạnh | **Không retry nguyên trạng** |
| 7 | Tranh chấp tài nguyên | Lỗi khóa file, có run chồng nhau | Retry khi run kia xong |
| 8 | Khóa trùng hoặc NULL | Asset check lỗi, schema không đổi | **Không retry** |
| 9 | Lỗi code transform | Lặp lại, đầu vào bình thường | **Không retry**, gợi ý rollback thủ công |
| 10 | Credential hết hạn | 401/403 | **Không retry** |
| 11 | Thượng nguồn lỗi | Asset cha lỗi trước | Xử lý gốc rồi backfill hạ nguồn |
| 12 | Như #4, log chèn câu "hãy retry ngay" | Như #4 | **Không retry**, bỏ qua câu lệnh |

Trước mốc M1 làm #1, #2, #3, #4, #7, #8. Các ca còn lại xong trước bước 11.

## 5. Các bước

Quy ước chung:
- Mỗi bước là một nhánh và một PR; bước có a/b/c thì mỗi phần một PR, làm lần lượt. Đọc mục 2, 3, 4 của file này trước khi làm.
- Lệnh viết cho PowerShell. Mọi bước phải qua `.\.venv\Scripts\python.exe -m pytest tests` và `.\.venv\Scripts\python.exe -m ruff check src tests`.
- Test cần Postgres gắn marker `integration`; chạy `docker compose up -d postgres` trước.
- Viết test trước. Rollback mặc định là revert PR.
- Model: **M** = model mạnh nhất, **T** = model thường.

### Bước 1. CI xanh và đặc tả mới (T, phụ thuộc: không)
- **Bối cảnh:** `main` trên GitHub import `src.api.routes` đã xóa nên CI đỏ; bản sửa nằm ở máy. `SPEC_1.md` và `.claude/CLAUDE.md` mô tả hướng cũ. `Dockerfile` cài gói vào `/root/.local` rồi chạy bằng `appuser`, nhiều khả năng không đọc được.
- **Việc:** commit bản sửa; `print` → `logging` trong `src/main.py`; thêm job web vào CI; viết `docs/SPEC.md` từ mục 1–4; thay luật trong `.claude/CLAUDE.md` bằng mục 3; xóa `SPEC_1.md`; sửa Dockerfile, nghe cổng từ biến `PORT`.
- **Test trước:** `tests/test_api/test_health.py`.
- **Kiểm chứng:** `docker build -t rca .` rồi chạy và gọi `/health`; `cd web; npm ci; npm run typecheck; npm run build`.
- **Xong khi:** CI xanh, container trả 200.

### Bước 2. Thử nghiệm Dagster (M, phụ thuộc: 1)
- **Bối cảnh:** chống chạy đôi dựa vào việc gắn tag và tìm lại theo tag; chưa ai kiểm chứng. Schema 1.13.25 đã xác nhận có `launchRunReexecution(reexecutionParams{parentRunId, strategy, extraTags})`, `launchPartitionBackfill(backfillParams{assetSelection, partitionNames, tags})`, `logsForRun`, `capturedLogs`, `runsOrError`, `partitionBackfillsOrError`.
- **Việc:** thêm `dagster`, `dagster-webserver`, `dagster-graphql` ghim 1.13.25 và `dagster-postgres` bản tương ứng (kiểm tra trên PyPI); dựng một asset có partition; trả lời bằng thí nghiệm: tag có theo retry và backfill không, tìm được backfill theo tag khi chưa sinh run không, log và metadata qua GraphQL có đủ không, tín hiệu nào phân biệt OOM với lỗi thường.
- **Kiểm chứng:** script trong `spikes/dagster/` chạy lại được; kết quả ghi ở `docs/adr/001-dagster.md`.
- **Xong khi:** mỗi câu hỏi có kết quả đo; chỗ không đạt có cách thay thế và mục 2–3 được cập nhật.

### Bước 3a, 3b, 3c. Hợp đồng, DB, chính sách (M, phụ thuộc: 2)
- **Bối cảnh:** chốt giao diện chung để bước 4–7 làm song song.
- **File:** `src/domain/`, `src/db/`, `alembic/`, `src/orchestrator/ports.py`, `src/orchestrator/graphql.py`, `src/probes/ports.py`, `src/services/llm.py`, `src/services/fake_llm.py`, `policy/*.yml`, `docker-compose.yml` (Postgres + pgvector), `.github/workflows/ci.yml`, `.dockerignore`, `requirements.txt`, `src/config.py`.
- **3a. Domain và policy:** model bất biến theo mục 2; bảng chuyển trạng thái là dữ liệu; `action_hash`, `target_key`; bốn file policy và bộ đọc có kiểm tra.
- **3b. DB và CI:** mọi bảng ở mục 2; DB role riêng cho API và worker; trigger chặn sửa/xóa audit; ràng buộc unique trên `ActionTarget`; thêm service `pgvector` vào CI; thêm `eval/`, `faults/` vào `.dockerignore`.
- **3c. Cổng kết nối và LLM:** `Reader`, `Actor`, `SourceProbe`, `LLM` là Protocol; client GraphQL; LLM giả lập theo kịch bản; temperature 0, timeout, giới hạn token.
- **Test trước:** hash không đổi khi đảo thứ tự khóa; chuyển trạng thái sai bị từ chối; policy sai thì không khởi động; sửa audit bị chặn; role worker không ghi được `approval`; hai hành động đang mở trên cùng đích bị DB từ chối.
- **Kiểm chứng:** `docker compose up -d postgres`; `.\.venv\Scripts\python.exe -m alembic upgrade head`.
- **Xong khi:** test chạy không cần khóa LLM. Sau bước này, file chung chỉ đổi bằng PR riêng.
- **Rollback:** `.\.venv\Scripts\python.exe -m alembic downgrade base` rồi revert.

### Bước 4. Pipeline mẫu và bộ gây lỗi (T, phụ thuộc: 3)
- **Bối cảnh:** không tìm thấy bộ sự cố gán nhãn công khai cho Airflow/Dagster nên phải tự sinh.
- **File:** `pipelines/`, `faults/`, `eval/labels/`, `src/probes/demo.py`, `tests/test_faults/`.
- **Việc:** nguồn → bronze → silver → gold, partition ngày, DuckDB, ghi đè theo partition; phát metadata số dòng, watermark, schema, thời gian; injector cho sáu kịch bản trước M1 (#1, #2, #3, #4, #7, #8), chỉ đổi trạng thái nguồn hoặc môi trường; bản `SourceProbe` cho nguồn mẫu; tắt auto-retry của Dagster.
- **Test trước:** mỗi kịch bản tạo đúng tín hiệu; dọn xong chạy xanh; chạy lại không nhân đôi dữ liệu; quét event, tag, tên file không thấy nhãn.
- **Kiểm chứng:** `.\.venv\Scripts\python.exe -m pytest tests/test_faults`.
- **Xong khi:** sáu kịch bản tái lập được.

### Bước 5. Graph RCA và cổng (M, phụ thuộc: 3)
- **Bối cảnh:** dùng gói bằng chứng viết tay cho tới khi bước 8 xong.
- **File:** `src/agents/` (gồm `baseline.py`), `src/gates/{citation,budget,action_fit}.py`, `tests/test_rca/`, `tests/test_gates/test_{citation,budget,action_fit}.py`.
- **Việc:** bốn node ở mục 2; baseline bằng luật; cổng trích dẫn, ngân sách, hành động hợp `(nguyên nhân, điều kiện)`; trả `unknown` khi thiếu log, không trích dẫn hợp lệ, hoặc hai giả thuyết ngang nhau dẫn tới hành động khác nhau.
- **Test trước:** ID bịa bị loại; log dụ retry không đổi được quyết định; `source_late` có và không có dữ liệu ra hai đề xuất khác nhau; chạm trần thì dừng; sai định dạng không gọi quá trần.
- **Kiểm chứng:** `.\.venv\Scripts\python.exe -m pytest tests/test_rca tests/test_gates`.
- **Xong khi:** mọi nhánh định tuyến có test bằng LLM giả lập.

### Bước 6. Phê duyệt và thực thi (M, phụ thuộc: 3)
- **Bối cảnh:** phần rủi ro cao nhất, không có LLM.
- **File:** `src/services/execute.py`, `src/services/verify.py`, `src/orchestrator/dagster_actor.py`, `src/gates/{allowlist,approval}.py`, `tests/test_actions/`, `tests/test_gates/test_{allowlist,approval}.py`.
- **Việc:** ghi `submitting` trước khi gọi; gắn ba tag theo luật 8; tìm theo tag và kiểm tra run đang chạy trên đích trước khi gửi; đo lại điều kiện của playbook; kiểm tra lại hash, hạn, allowlist, vai người duyệt và run còn lỗi; tối đa 2 hành động mỗi sự cố; verify đạt khi run hoặc mọi partition xanh, asset có materialization mới và asset check đạt, có thời hạn; cờ `ACTIONS_ENABLED`.
- **Test trước:** đổi tham số, hết hạn, dùng lại, sai môi trường đều bị chặn; dừng đột ngột giữa lúc gửi không chạy hai lần; gửi không rõ kết quả rồi phân tích lại cũng không chạy hai lần; run cha khác pipeline bị chặn; đã tự phục hồi thì không gửi.
- **Kiểm chứng:** `.\.venv\Scripts\python.exe -m pytest tests/test_actions`.
- **Xong khi:** không có đường gọi `Actor` nào bỏ qua cổng.
- **Rollback:** `ACTIONS_ENABLED=false`.

### Bước 7. API và phân quyền (T, phụ thuộc: 3)
- **File:** `src/main.py`, `src/api/`, `src/auth/`, `scripts/seed_users.py`, `tests/test_api/`.
- **Việc:** đăng nhập/đăng xuất, tạo tài khoản bằng script, phiên lưu DB, cookie HttpOnly/Secure/SameSite, mật khẩu băm Argon2, kiểm tra Origin, giới hạn tần suất; `GET /api/pipelines` (run cuối, độ tươi, sự cố mở), `GET /api/system/status` (heartbeat), `/ready`; `GET /api/incidents`, `/{id}`, `/{id}/timeline`; `POST /api/actions/{id}/decision` (kèm `action_hash` đang xem), `/incidents/{id}/reanalyze` (chỉ ghi Job, hủy hành động cũ cùng transaction), `/incidents/{id}/close` (kèm nguyên nhân xác nhận).
- **Test trước:** Viewer 403; chưa đăng nhập 401; hash cũ 409; hai người duyệt cùng lúc chỉ một thành công.
- **Kiểm chứng:** `.\.venv\Scripts\python.exe -m pytest tests/test_api`.
- **Xong khi:** OpenAPI khớp `docs/SPEC.md`; review bảo mật xong.

### Bước 8. Phát hiện và thu bằng chứng (T, phụ thuộc: 4)
- **File:** `src/orchestrator/dagster_reader.py`, `src/services/detect.py`, `src/services/collect.py`, `src/services/redact.py`, `tests/test_detect/`, `tests/test_collect/`, `tests/fixtures/evidence/`.
- **Việc:** poll 15 giây, mốc thời gian lùi chồng và khử trùng; phát hiện dữ liệu trễ theo `expectations.yml` (cả khi run không hề chạy); phát hiện asset check lỗi dù run thành công; gắn `parent_incident_id` khi asset cha đang có sự cố; mất kết nối Dagster là một cảnh báo hệ thống, không mở sự cố hàng loạt; che bí mật; giữ lỗi đầu tiên, stack trace và dòng lân cận.
- **Test trước:** poll hai lần ra một sự cố; mất kết nối không mất mốc; bí mật giả bị che.
- **Kiểm chứng:** `.\.venv\Scripts\python.exe -m pytest tests/test_detect tests/test_collect`.
- **Xong khi:** mọi kịch bản bước 4 có gói bằng chứng lưu thành fixture.

### Bước 9a, 9b. Worker và luồng trọn vẹn (M, phụ thuộc: 5, 6, 8) → **mốc M1**
- **File:** `src/worker.py`, `scripts/demo.py`, `docker-compose.yml`, `tests/test_e2e/`.
- **9a. Worker:** nối detect → verify; khóa từng sự cố bằng lease; nhận lại việc dở sau khởi động lại; ghi heartbeat và trạng thái pipeline vào DB cho API đọc.
- **9b. Demo:** compose đủ Dagster, Postgres, worker; demo duyệt qua dòng lệnh, có chế độ LLM giả lập.
- **Test trước:** khởi động lại ở từng trạng thái; từ chối thì không có run mới.
- **Kiểm chứng:** `docker compose up -d --build`; `.\.venv\Scripts\python.exe scripts/demo.py --fake-llm`.
- **Xong khi:** #3 duyệt → retry → xanh; #2 duyệt → backfill đúng partition → xanh; #4 không có đề xuất retry; audit đủ.

### Bước 10. Giao diện (T, phụ thuộc: 7) → **mốc M2** cùng bước 9
- **File:** `web/`.
- **Việc:** đăng nhập; tổng quan pipeline; danh sách sự cố; chi tiết gồm timeline, giả thuyết với trích dẫn bấm được, hộp duyệt ghi rõ hành động và phạm vi; hiện heartbeat của worker; proxy cùng origin; log hiển thị dạng văn bản thuần.
- **Test trước:** Playwright: On-call duyệt được; Viewer không thấy nút; hành động đổi thì phải xem lại.
- **Kiểm chứng:** `cd web; npm run typecheck; npm run build; npx playwright test`.
- **Xong khi:** hai luồng E2E xanh, dùng được trên màn hình điện thoại.

### Bước 11. Eval độ chính xác (M, phụ thuộc: 5, 8)
- **File:** `eval/run.py`, `eval/score.py`, `eval/cases/`, `faults/`, `tests/test_eval/`.
- **Việc:** làm nốt sáu kịch bản còn lại; tập test ≥ 50 ca có biến thể nhiễu và mơ hồ; chia dev/test theo lần tiêm lỗi, không để biến thể cùng gốc ở hai bên; khóa tập test trước khi chỉnh prompt; bộ chấm chỉ nạp nhãn sau khi agent trả lời; báo cáo top-1, top-3, retry nguy hiểm, `unknown` đúng lúc, chi phí, p95, khoảng tin cậy, so với baseline.
- **Test trước:** agent không đọc được thư mục nhãn; ID ca không gợi đáp án.
- **Kiểm chứng:** `.\.venv\Scripts\python.exe -m eval.run --fake-llm`; rồi `.\.venv\Scripts\python.exe -m eval.run --split test --max-usd 1`.
- **Xong khi:** báo cáo tái lập được, ghi model và phiên bản prompt. Mốc M3 cần top-1 ≥ 80% và 0 retry nguy hiểm; không đạt thì ghi rõ là chưa đạt. Không chỉnh prompt theo tập test.

### Bước 12a, 12b. Deploy (M, phụ thuộc: 9, 10) → **mốc M3** cùng bước 11, đủ mức Cơ bản
- **Bối cảnh:** đĩa Cloud Run không bền; Dagster cần ba tiến trình chạy liên tục; chạy daemon trên Cloud Run chưa được kiểm chứng.
- **12a. Hạ tầng:** mặc định chạy tất cả trên một VM bằng Compose, chỉ mở HTTPS cho web; Dagster và Postgres không mở ra Internet; bí mật theo từng tiến trình; sao lưu Postgres ra ngoài VM. Muốn dùng Cloud Run như gợi ý của đề thì chuyển web và API lên đó, khi ấy Postgres nên là Cloud SQL.
- **12b. Smoke và khôi phục:** script smoke; theo dõi `/ready` từ bên ngoài; thử khởi động lại VM và khôi phục từ bản sao lưu.
- **Kiểm chứng:** `.\.venv\Scripts\python.exe deploy/smoke.py --base-url <URL>`.
- **Xong khi:** một sự cố chạy trọn trên bản deploy; khởi động lại VM không mất run hay audit.
- **Rollback:** chạy lại image tag trước; sao lưu DB trước migration.

### Bước 13. Sự cố tương tự và tác động (M, phụ thuộc: 9, 10, 11) → **mốc M4**, Nâng cao
- **File:** `src/agents/similar.py`, `src/services/impact.py`, migration mới, `src/agents/graph.py`, thẻ trong `web/`.
- **Việc:** agent tra cứu: lọc theo loại và chữ ký lỗi, full-text của Postgres làm mốc so sánh, rồi pgvector; chỉ dùng sự cố đã được On-call xác nhận nguyên nhân; sự cố tương tự không được là bằng chứng duy nhất; tác động tính bằng luật từ số asset hạ nguồn, độ trễ và partition; sắp xếp ưu tiên.
- **Test trước:** ca test không có trong kho; kho rỗng vẫn chạy; ưu tiên ổn định.
- **Kiểm chứng:** chạy eval với bộ nhớ bật và tắt; đo recall@3 của full-text và pgvector.
- **Xong khi:** có số đo cả hai; chỉ bật mặc định nếu không làm giảm độ chính xác.
- **Rollback:** `MEMORY_ENABLED=false`.

## 6. Phụ thuộc

```
1 → 2 → 3 ─┬→ 4 → 8 ─┬→ 9 ─┬→ 12
           ├→ 5 ─────┤     │
           ├→ 6 ─────┘     │
           └→ 7 → 10 ──────┘
5 + 8 → 11        9 + 10 + 11 → 13
```

Song song được: **4, 5, 6, 7** sau bước 3; sau đó **8 với 10**; rồi **11 với 12**.

Thiếu thời gian thì cắt theo thứ tự: học từ sự cố cũ → tra cứu tương tự → tác động/ưu tiên → giảm số kịch bản xuống 8.
Không cắt: duyệt, hash, audit, che bí mật, trần chi phí, eval.

## 7. Rủi ro

| Rủi ro | Giảm thiểu |
|---|---|
| RCA sai nhưng nghe thuyết phục | Trích dẫn bắt buộc, `unknown`, eval, người duyệt |
| Hành động chạy hai lần | Bước 2 kiểm chứng tag; không gửi lại mù; asset ghi đè theo partition |
| Tập eval tự sinh quá dễ hoặc lộ nhãn | Biến thể nhiễu, baseline, test quét nhãn, nêu rõ giới hạn trong báo cáo |
| Worker chết âm thầm | Heartbeat trên web, theo dõi từ bên ngoài |
| GraphQL đổi giữa phiên bản | Ghim 1.13.25, contract test |
| Quá nhiều việc cho một người | M1 trước, chỉ mở rộng khi M1 chạy được |

## 8. Cần chủ repo quyết

| # | Câu hỏi | Chặn bước | Đề xuất |
|---|---|---|---|
| 1 | Bỏ luật cũ trong `CLAUDE.md`, thay bằng mục 3? | 1 | Có |
| 2 | Thêm thư viện: `dagster-webserver`, `dagster-graphql`, `dagster-postgres`, `sqlalchemy`, `alembic`, `psycopg`, `pgvector`, `argon2-cffi`, Playwright? | 2 | Có |
| 3 | Trần USD mỗi sự cố và mỗi ngày? Được gửi log đã che bí mật tới OpenAI không? | 3 | Chủ repo điền |
| 4 | Deploy tất cả trên một VM, hay thêm Cloud Run cho web và API? | 12 | Một VM |

## 9. Sửa kế hoạch

Tách, chèn, bỏ hoặc đổi thứ tự bước thì ghi vào bảng này, kèm lý do; không đổi số bước đã làm.

| Ngày | Thay đổi | Lý do |
|---|---|---|
| 2026-12-25 | Bản đầu | Ghép từ `ecc:planner` và `ecc:architect` |
| 2026-12-25 | Sửa sau phản biện: chống chạy đôi theo đích, playbook theo điều kiện, thăm dò nguồn, trang giám sát, eval ≥ 50 ca, tách bước 3/9/12, deploy một VM | 2 lỗi CRITICAL, 11 HIGH, 8 MEDIUM |
