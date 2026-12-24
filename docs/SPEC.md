# Đặc tả: AI Agent giám sát pipeline và phân tích nguyên nhân gốc

Các ngưỡng (giây, token, %) là giá trị khởi đầu, chưa đo. Thứ tự xây nằm ở
[plans/pipeline-rca-agent.md](../plans/pipeline-rca-agent.md).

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
| Chi phí | Không sự cố nào vượt 0.25 USD, không ngày nào vượt 5 USD; chạm trần thì `NEEDS_HUMAN` |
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

## 3. Luật cứng

Mười luật nằm ở [.claude/CLAUDE.md](../.claude/CLAUDE.md); đó là bản duy nhất. Số luật nhắc trong tài liệu này theo bản đó.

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
