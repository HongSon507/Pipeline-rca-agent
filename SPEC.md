# SPEC.md — Control Plane cho việc sinh pipeline ELT

Phiên bản MVP. Thời gian: 14 ngày, 4 người. Đọc `CLAUDE.md` trước để nắm bảy luật cứng.

---

## 1. Mục tiêu và định vị

### 1.1 Câu định vị

Sản phẩm là **lớp điều khiển đứng giữa yêu cầu dữ liệu và kho dữ liệu**. Nó nhận yêu cầu ngôn ngữ tự nhiên, buộc mọi đề xuất phải đi kèm bằng chứng đo được, đối chiếu với bộ luật do tổ chức khai báo, rồi mới cho phép thực thi và ghi lại quyết định.

### 1.2 Vì sao không phải "AI viết SQL"

Ba vấn đề mà công cụ sinh code thuần không giải quyết được:

1. **Guardrail phải cưỡng chế, không phải lời dặn.** Agent chạy tự động cần chốt chặn ở tầng hạ tầng (IAM, `maximum_bytes_billed`, `require_partition_filter`), không phải câu "đừng làm hỏng prod" trong prompt.
2. **Ranh giới nghiệp vụ không suy ra được từ schema.** Khi có 17 bảng tên `customer` ở các domain khác nhau, agent thông minh hơn không giúp được. Nó phải đọc định nghĩa do con người viết, và **biết từ chối** khi chưa có định nghĩa.
3. **Xung đột mục tiêu cần trọng tài tất định.** Streaming nhanh nhưng đắt, batch rẻ nhưng chậm. Quyết định phải dựa trên hàm mục tiêu con người khai báo trước, không phải hai LLM thương lượng.

### 1.3 Hệ quả kiến trúc

**LLM chỉ được quyền đề xuất. Code tất định mới được quyền quyết định. Con người sở hữu bộ luật.**

Bộ sinh code là bộ phận thay thế được. Kho chính sách và sổ bằng chứng là lõi. Thiết kế module phải phản ánh điều này: đổi model LLM không được đụng tới `control_plane/`.

---

## 2. Kịch bản vàng (golden path)

Đây là kịch bản duy nhất phải chạy hoàn hảo. Mọi thứ khác là thứ yếu.

**Đầu vào:** "Đưa bảng đơn hàng từ Postgres về warehouse, cập nhật mỗi giờ, rồi tính doanh thu theo ngày."

**Mong đợi:** agent sinh spec → render 4 file → chạy thử trên sandbox → gặp lỗi sai tên cột ở lần một → tự sửa ở lần hai → chứng minh chạy hai lần không nhân đôi dữ liệu → hiển thị chi phí và thời gian trước/sau tối ưu → kỹ sư duyệt → asset xuất hiện trong Dagster và chạy xanh.

### 2.1 Bốn cảnh demo bắt buộc

| # | Cảnh | Chứng minh điều gì |
|---|---|---|
| 1 | Chặn xung đột ngữ nghĩa giữa `customer` của Sales và Marketing | Agent biết từ chối |
| 2 | Tự hạ phương án vì vượt ngân sách byte quét | Guardrail cưỡng chế |
| 3 | Sinh sai tên cột rồi tự sửa ở lần hai | Vòng lặp khép kín |
| 4 | Bảng bằng chứng có chi phí tính bằng tiền | Control plane, không phải trợ lý |

Cảnh 1 và 2 quan trọng hơn cảnh 3. Nếu phải cắt, cắt cảnh 3.

---

## 3. Ngoài phạm vi MVP

Không làm, kể cả khi còn thời gian:

- Catalog ngữ nghĩa quy mô lớn (chỉ nạp schema trực tiếp vào prompt, tối đa 15 bảng)
- Hàng đợi review xếp theo rủi ro
- Luồng tạo pull request GitHub
- Phát hiện schema drift
- Great Expectations (dùng dbt test thay thế)
- Đăng nhập thật (chỉ một nút gạt đổi vai trò Engineer/Reviewer)
- Nhiều hơn 2 domain
- Metric layer đầy đủ

---

## 4. Tech stack

| Lớp | Công cụ | Ghi chú |
|---|---|---|
| Agent | LangGraph | 4 node: planner → codegen → test-run → optimizer |
| LLM | Claude (API) | Model rẻ cho phân loại, model mạnh cho sinh spec |
| Ingestion (E-L) | dlt | Bổ sung so với đề bài gốc; đề bài không có công cụ cho E-L |
| Transform (T) | dbt-core + dbt-duckdb | dbt-bigquery cho demo cổng chi phí |
| Orchestration | Dagster (`dagster-dbt`, `dagster-dlt`) | Nhẹ hơn Airflow, asset model hợp với lineage |
| Sandbox | DuckDB | Môi trường phát triển hằng ngày |
| Cloud warehouse | BigQuery | Chỉ để chứng minh `dry_run` và cổng chi phí |
| Phân tích SQL | sqlglot | Phân tích **tĩnh** (AST). Query plan lấy từ `EXPLAIN ANALYZE` / `dry_run` |
| Vector DB | Qdrant (hoặc pgvector) | Lưu spec **đã duyệt** làm few-shot |
| Backend | FastAPI | SSE streaming |
| Frontend | Next.js + Monaco (`@monaco-editor/react` DiffEditor) | |
| Nguồn | Postgres container + FastAPI mock API | |
| Đóng gói | docker-compose | Cloud Run cho FastAPI + Next.js ở bản deploy |

**Lưu ý thuật ngữ:** đề bài gốc viết "sqlglot phân tích query plan". sqlglot không đọc query plan, nó parse SQL thành AST. Query plan thật đến từ `EXPLAIN ANALYZE` (DuckDB) và `dry_run` (BigQuery). Ghi đúng điều này trong báo cáo.

---

## 5. Cấu trúc repo

```
.
├── CLAUDE.md
├── SPEC.md
├── Makefile
├── policy/
│   ├── domains.yml
│   ├── budgets.yml
│   └── objectives.yml
├── templates/
│   ├── dlt_pipeline.py.j2
│   ├── dbt_model.sql.j2
│   ├── dbt_schema.yml.j2
│   └── dagster_asset.py.j2
├── control_plane/
│   ├── models.py            # pydantic: Spec, RunReport, GateResult, ExecResult
│   ├── render.py            # spec -> {path: content}
│   ├── execute.py           # chạy dlt + dbt trên sandbox
│   ├── evidence.py          # sổ bằng chứng
│   ├── sandbox.py           # tạo/huỷ sandbox cô lập
│   ├── policy.py            # nạp và xác thực 3 file YAML
│   ├── arbiter.py           # trọng tài theo objectives.yml
│   ├── entity_scan.py       # dò trùng thực thể
│   ├── adapters/
│   │   ├── base.py          # WarehouseAdapter protocol
│   │   ├── duckdb_adapter.py
│   │   └── bigquery_adapter.py
│   └── gates/
│       ├── spec_schema.py
│       ├── schema_real.py
│       ├── semantic.py
│       ├── ast_guard.py
│       ├── budget.py
│       └── post_run.py
├── agent/
│   ├── graph.py             # LangGraph, máy trạng thái
│   ├── state.py
│   ├── router.py            # bảng định tuyến lỗi (tất định)
│   ├── nodes/
│   │   ├── planner.py
│   │   ├── codegen.py
│   │   ├── sql_fix.py
│   │   └── optimizer.py
│   ├── prompts/
│   └── memory.py            # vector DB, spec đã duyệt
├── api/
│   └── main.py
├── web/
├── infra/
│   ├── docker-compose.yml
│   ├── seeds/               # SQL seed dữ liệu bẩn có chủ đích
│   ├── mock_api/            # FastAPI giả lập nguồn REST
│   └── dagster/
├── dbt_project/
├── fixtures/                # spec_01..05.json viết tay
└── eval/
    ├── cases/               # 15 ca
    └── run_eval.py
```

---

## 6. Hợp đồng dữ liệu

Bốn cấu trúc dưới đây là ranh giới giữa các module. **Sửa chúng phải báo cả nhóm trong ngày.**

### 6.1 Spec (JSON)

```json
{
  "spec_version": "1.0",
  "domain": "sales",
  "source": {
    "kind": "postgres",
    "connection_ref": "sandbox_pg",
    "table": "orders",
    "primary_key": ["order_id"],
    "cursor_field": "updated_at",
    "write_disposition": "merge"
  },
  "target": { "dataset": "bronze", "table": "raw_orders" },
  "transform": {
    "model_name": "fct_daily_revenue",
    "materialization": "incremental",
    "unique_key": ["order_date", "channel"],
    "grain": ["order_date", "channel"],
    "metrics": [
      { "name": "revenue", "expr": "SUM(amount)" },
      { "name": "order_count", "expr": "COUNT(DISTINCT order_id)" }
    ],
    "filters": ["status <> 'cancelled'"],
    "partition_by": "order_date",
    "tests": [
      { "column": "order_date", "test": "not_null" },
      { "column": "revenue", "test": "not_negative" }
    ]
  },
  "schedule": { "cron": "0 * * * *" },
  "estimates": { "bytes_scanned": 0, "usd": 0.0, "latency_sec": 0 }
}
```

Ràng buộc:
- `source.kind` ∈ `{postgres, rest_api, filesystem}`
- `source.write_disposition` ∈ `{append, replace, merge}`; `merge` bắt buộc có `primary_key`
- `transform.materialization` ∈ `{view, table, incremental}`; `incremental` bắt buộc có `unique_key`
- `metrics[].expr` chỉ được chứa hàm tổng hợp và tên cột; qua cổng `ast`
- Viết JSON Schema tương ứng tại `control_plane/schemas/spec.schema.json`

### 6.2 RunReport (JSON)

```json
{
  "run_id": "uuid",
  "created_at": "iso8601",
  "user_request": "…",
  "status": "READY_FOR_REVIEW",
  "stage_reached": "measure",
  "plan": { "…": "…" },
  "spec": { "…": "…" },
  "spec_history": [],
  "files": { "models/fct_daily_revenue.sql": "sha256:…" },
  "files_hash": "sha256:…",
  "gates": [
    { "name": "budget", "result": "pass",
      "detail": "1.2 GB ước tính, trần 5 GB",
      "observed": { "bytes": 1234567890 } }
  ],
  "checks": [
    { "name": "row_reconcile", "result": "pass",
      "observed": { "source": 12480, "bronze": 12480 } },
    { "name": "idempotent", "result": "pass",
      "observed": { "run1": 12480, "run2": 12480 } },
    { "name": "dbt_test", "result": "pass",
      "observed": { "passed": 6, "failed": 0 } },
    { "name": "metric_reconcile", "result": "pass",
      "observed": { "gold_sum": 8123456.0, "bronze_sum": 8123456.0 } }
  ],
  "cost": { "estimated_bytes": 0, "actual_bytes": 0, "usd": 0.0 },
  "timing": { "baseline_sec": 4.2, "optimized_sec": 0.9 },
  "optimizer": [
    { "rule": "table_to_incremental", "applied": true,
      "before_sec": 4.2, "after_sec": 0.9 }
  ],
  "attempts": { "spec": 1, "sql": 2, "el": 0 },
  "llm_calls": 5,
  "error_trace": [],
  "approval": null
}
```

### 6.3 Sự kiện SSE

```json
{ "run_id": "…", "stage": "el_run", "status": "running",
  "message": "Đang chạy dlt…", "payload": {} }
```

Tập `stage` cố định, khớp tên chặng runtime ở mục 7:
`intake, plan, resolve, propose, arbitrate, static_check, el_run, el_validate, t_run, t_validate, optimize, report, review, deploy, persist`

`status` ∈ `{running, pass, fail, escalate, blocked}`

### 6.4 Ba file chính sách

**`policy/domains.yml`**

```yaml
domains:
  sales:
    datasets: [sales_raw]
    steward: an@company.vn
    entities:
      customer:
        canonical: false
        definition: "tài khoản đã ký hợp đồng"
        tables: [sales_raw.customers, sales_raw.accounts]
      order:
        canonical: true
        definition: "đơn hàng đã xác nhận"
        tables: [sales_raw.orders]
  marketing:
    datasets: [mkt_raw]
    steward: binh@company.vn
    entities:
      customer:
        canonical: false
        definition: "người để lại email"
        tables: [mkt_raw.leads, mkt_raw.contacts]

conformed_dimensions: []   # rỗng nghĩa là chưa có thực thể nào được công nhận dùng chung
```

**`policy/budgets.yml`**

```yaml
per_run:
  max_bytes_scanned: 5_000_000_000
  max_usd: 0.05
per_day:
  max_usd: 2.00
rules:
  - require_partition_filter_on: [sales_raw.orders]
  - forbid_select_star_in: [gold]
  - max_tables_joined: 6
```

**`policy/objectives.yml`**

```yaml
sales:
  hard:
    freshness_minutes: 60
  soft:
    cost_usd_per_day: 1.0
  prefer: cheapest_feasible
  degrade_order: [freshness, completeness]
marketing:
  hard:
    freshness_minutes: 1440
  soft:
    cost_usd_per_day: 0.5
  prefer: cheapest_feasible
  degrade_order: [freshness, completeness]
```

---

## 7. Workflow runtime — 15 chặng

Mỗi chặng ghi state xuống sổ bằng chứng trước khi sang chặng sau.

| # | Chặng | Loại | Mô tả |
|---|---|---|---|
| 1 | `intake` | Tất định | Sinh `run_id`, tạo sandbox mới, ghi bản ghi run |
| 2 | `plan` | LLM | Sinh kế hoạch: nguồn, bảng, độ hạt, chỉ số, tần suất. Tối đa 1 câu hỏi làm rõ. Kết thúc bằng **cổng HITL 1** |
| 3 | `resolve` | Tất định | Lấy schema thật từ `information_schema`, 20 dòng mẫu, lineage từ dbt manifest, chạy `entity_scan` |
| 4 | `propose` | LLM | Sinh JSON spec. Nếu có nhiều phương án (streaming/batch) thì sinh cả hai kèm số đo |
| 5 | `arbitrate` | Tất định | Đối chiếu phương án với `objectives.yml`. Không phương án nào thoả → trình bảng đánh đổi cho người |
| 6 | `static_check` | Tất định | Render → `compile()` → `sqlglot.parse` → cổng `ast` → `dry_run` → cổng `budget` |
| 7 | `el_run` | Tất định | Chạy dlt đổ vào bronze trên sandbox |
| 8 | `el_validate` | Tất định | 3 phép: đối soát số dòng, đối soát hash, idempotent |
| 9 | `t_run` | Tất định | `dbt run` |
| 10 | `t_validate` | Tất định | `dbt test` + đối soát chỉ số gold với bronze |
| 11 | `optimize` | Hỗn hợp | Đo baseline, áp 2 luật, chạy lại, đo. **Không bao giờ làm fail run** |
| 12 | `report` | Tất định | Gom RunReport, tính `files_hash` |
| 13 | `review` | Người | **Cổng HITL 2**: duyệt / từ chối / yêu cầu sửa |
| 14 | `deploy` | Tất định | Chỉ chạy khi `approval.hash == files_hash` |
| 15 | `persist` | Tất định | Lưu (yêu cầu, spec) vào vector DB làm few-shot |

### 7.1 Chi tiết `resolve` — dò trùng thực thể

```python
def entity_scan(request: str, catalog: Catalog, domains: DomainRegistry) -> EntityConflict | None
```

Thuật toán:
1. Trích danh từ thực thể từ yêu cầu (LLM hoặc từ khoá, MVP dùng từ khoá + danh sách trong `domains.yml`)
2. Tìm mọi bảng khớp thực thể đó trên toàn catalog
3. Nếu các bảng khớp nằm ở **nhiều hơn một domain** và thực thể chưa nằm trong `conformed_dimensions` → trả về `EntityConflict`
4. Chặng dừng ngay với `status = BLOCKED_SEMANTIC_CONFLICT`, tạo phiếu chuyển steward

Chặn ở đây, **trước** khi tốn bất kỳ lần gọi LLM nào cho việc sinh code.

Thông điệp trả về phải nêu rõ cả hai định nghĩa, ví dụ:

> Phát hiện thực thể `customer` ở 2 domain. Sales định nghĩa là tài khoản đã ký hợp đồng (2 bảng). Marketing định nghĩa là người để lại email (2 bảng). Chưa có định nghĩa chuẩn. Chuyển tới steward domain Sales: an@company.vn

### 7.2 Chi tiết `arbitrate`

```python
def arbitrate(proposals: list[Proposal], objectives: DomainObjectives) -> ArbitrationResult
```

- Lọc các phương án thoả **toàn bộ** ràng buộc `hard`
- Nếu rỗng → `ArbitrationResult(status="escalate", tradeoff_table=[...])`
- Nếu có → chọn theo `prefer` (MVP chỉ cần `cheapest_feasible`)
- Ghi lý do chọn vào report

### 7.3 Chi tiết `optimize`

Hai luật cố định:

1. **`table_to_incremental`**: nếu `materialization == "table"` và bảng nguồn có cột thời gian và ước tính số dòng > ngưỡng → đề xuất `incremental` với `unique_key` từ `grain`
2. **`missing_partition_filter`**: nếu SQL không có điều kiện trên cột `partition_by` → cảnh báo và đề xuất thêm

Quy trình: đo baseline bằng `EXPLAIN ANALYZE` → render bản tối ưu → chạy lại chặng 9 và 10 trên bản đó → đo lại. Nếu bản tối ưu sai hoặc chậm hơn, **vứt đi, giữ bản gốc, ghi lý do**.

---

## 8. Sáu cổng

Mọi cổng là hàm thuần, không gọi LLM, có unit test.

| Cổng | Chữ ký | Kiểm tra | Nguồn luật |
|---|---|---|---|
| `spec_schema` | `(spec) -> GateResult` | Khớp JSON Schema | `schemas/spec.schema.json` |
| `schema_real` | `(spec, catalog) -> GateResult` | PK tồn tại và unique; cursor tồn tại và là timestamp/số tăng | `information_schema` |
| `semantic` | `(request, catalog, domains) -> GateResult` | Thực thể mơ hồ chưa có định nghĩa chuẩn | `domains.yml` |
| `ast_guard` | `(sql_files) -> GateResult` | Chặn DROP/DELETE/TRUNCATE/ALTER, cross-database ref, SELECT * ở gold, join quá `max_tables_joined`, tích Descartes | sqlglot + `budgets.yml` |
| `budget` | `(sql, adapter, budgets) -> GateResult` | `dry_run` bytes vượt `max_bytes_scanned` hoặc `max_usd`; thiếu partition filter trên bảng bắt buộc | `budgets.yml` |
| `post_run` | `(exec_result, adapter) -> list[GateResult]` | 4 phép kiểm tra sau chạy | Dữ liệu thật |

### 8.1 Bốn phép kiểm tra của `post_run`

| Phép | Cách làm | Pass khi |
|---|---|---|
| `row_reconcile` | `COUNT(*)` nguồn trong khoảng đã lấy vs bronze | Bằng nhau |
| `hash_reconcile` | Hash các cột PK ở hai đầu | Trùng khớp |
| `idempotent` | Chạy pipeline lần hai | Số dòng không đổi |
| `metric_reconcile` | Tổng chỉ số ở gold vs tính trực tiếp từ bronze | Chênh lệch < 0.01% |

`idempotent` **không được bỏ qua** trong bất kỳ trường hợp nào.

---

## 9. Máy trạng thái và định tuyến lỗi

### 9.1 Trạng thái

Luồng chính:
`DRAFT → PLAN_CONFIRMED → GENERATING → VALIDATING → READY_FOR_REVIEW → APPROVED → DEPLOYED`

Kết thúc sớm:
`NEEDS_HUMAN, BLOCKED_SEMANTIC_CONFLICT, BLOCKED_BUDGET, BLOCKED_AST, REJECTED, INFRA_ERROR, INTERNAL_ERROR, DEPLOY_FAILED`

Chỉ `READY_FOR_REVIEW` mới được duyệt. Chỉ `APPROVED` mới được deploy. Không có đường tắt.

### 9.2 Bảng định tuyến

Cài trong `agent/router.py` dưới dạng bảng dữ liệu, không phải chuỗi `if`.

| Chặng | Loại lỗi | Đi đâu | Trần |
|---|---|---|---|
| `static_check` | `spec_schema` fail | `propose` | 2 |
| `static_check` | `schema_real` fail | `propose` | 2 |
| `static_check` | `ast_guard` fail | Dừng, `BLOCKED_AST` | 0 |
| `static_check` | `budget` fail | `propose` kèm ràng buộc byte cụ thể | 2 |
| `static_check` | SQL sai cú pháp | `sql_fix` → render lại | 3 |
| `resolve` | `semantic` escalate | Dừng, `BLOCKED_SEMANTIC_CONFLICT` | 0 |
| `el_run` | Không kết nối được nguồn | Dừng, `INFRA_ERROR` | 0 |
| `el_run` | Sai kiểu dữ liệu / sai cột | `propose` | 2 |
| `el_validate` | Lệch số dòng | `propose` | 2 |
| `el_validate` | Fail idempotent | `propose`, ép xem lại `primary_key` | 2 |
| `t_run` | dbt run lỗi | `sql_fix` | 3 |
| `t_validate` | dbt test fail | `sql_fix` | 2 |
| `optimize` | Bản tối ưu sai/chậm hơn | Bỏ qua, giữ bản gốc | 0 |
| `deploy` | Dagster không xanh trong 120s | Rollback, `DEPLOY_FAILED` | 0 |

Trần toàn cục: **8 lần gọi LLM / run**. Chạm trần → `NEEDS_HUMAN`, hiển thị toàn bộ `error_trace` lên UI. Một run thất bại có trace rõ ràng vẫn là sản phẩm tốt; một run treo vô hạn thì không.

Từ chặng `review`, nhánh "yêu cầu sửa" đưa góp ý về `propose` và **đặt lại `attempts.spec = 0`**, vì đây là chỉ thị của con người, không phải agent tự sửa.

---

## 10. Adapter warehouse

Trừu tượng để đổi DuckDB ↔ BigQuery chỉ là đổi một lớp.

```python
class WarehouseAdapter(Protocol):
    def dry_run(self, sql: str) -> DryRunResult:      # bytes_estimate, usd_estimate
    def execute(self, sql: str, max_bytes: int | None) -> QueryResult
    def explain(self, sql: str) -> PlanInfo           # wall_time, operators
    def get_schema(self, table: str) -> TableSchema
    def job_cost(self, run_id: str) -> CostInfo       # chi phí thật sau khi chạy
```

**DuckDB:** `dry_run` ước tính từ thống kê bảng (số dòng × kích thước dòng trung bình), `usd = 0`. `explain` dùng `EXPLAIN ANALYZE`. `job_cost` trả 0.

**BigQuery:** `dry_run` dùng `QueryJobConfig(dry_run=True)` → `total_bytes_processed`, quy ra USD theo đơn giá. `execute` đặt `maximum_bytes_billed`. Mọi job gắn label `run_id`. `job_cost` truy vấn `INFORMATION_SCHEMA.JOBS_BY_PROJECT` lọc theo label.

Phần lớn phát triển chạy trên DuckDB. BigQuery chỉ dùng cho cảnh demo số 2 và 4.

---

## 11. Template Jinja

Bốn template, mỗi cái nhận `spec` làm biến đầu vào.

| Template | Xuất ra | Nội dung chính |
|---|---|---|
| `dlt_pipeline.py.j2` | `ingestion/{table}_pipeline.py` | `@dlt.resource` với `primary_key`, `write_disposition`, `dlt.sources.incremental(cursor_field)`; `dlt.pipeline(destination=…)` |
| `dbt_model.sql.j2` | `dbt_project/models/gold/{model_name}.sql` | `{{ config(materialized=…, unique_key=…, partition_by=…) }}`, SELECT với `grain` + `metrics` + `filters`, khối `{% if is_incremental() %}` |
| `dbt_schema.yml.j2` | `dbt_project/models/gold/{model_name}.yml` | Khai báo cột và `tests` từ spec |
| `dagster_asset.py.j2` | `infra/dagster/generated/{model_name}_asset.py` | `@dlt_assets` cho E-L, `@dbt_assets` cho T, `ScheduleDefinition` từ `schedule.cron` |

**Nguyên tắc:** template phải render đúng cú pháp 100%. Nếu render ra file lỗi cú pháp, đó là bug template, không phải lỗi agent → `INTERNAL_ERROR`.

Cách làm đúng: viết tay một pipeline hoàn chỉnh chạy được **trước**, rồi thay các chỗ khác biệt bằng biến Jinja. Không viết template từ đầu.

---

## 12. Agent — LangGraph

### 12.1 State

```python
class AgentState(TypedDict):
    run_id: str
    user_request: str
    plan: dict | None
    schema_snapshot: dict          # từ resolve, KHÔNG do LLM sinh
    proposals: list[dict]
    spec: dict | None
    spec_history: list[dict]
    generated_files: dict[str, str]
    files_hash: str | None
    run_report: dict | None
    attempts: dict[str, int]
    llm_calls: int
    error_trace: list[dict]
    status: str
```

### 12.2 Bốn node LLM

| Node | Đầu vào | Đầu ra | Model |
|---|---|---|---|
| `planner` | yêu cầu + danh sách bảng (tên + mô tả ngắn) | kế hoạch JSON | rẻ |
| `codegen` | kế hoạch đã duyệt + schema thật + few-shot từ vector DB | 1–2 spec JSON | mạnh |
| `sql_fix` | SQL hiện tại + thông báo lỗi + schema thật | SQL đã sửa | mạnh |
| `optimizer` | không dùng LLM ở MVP | — | — |

### 12.3 Quy tắc prompt

- Luôn kèm schema thật lấy từ `resolve`. **Không bao giờ để LLM tự nghĩ tên cột.**
- Yêu cầu trả về JSON thuần, không markdown fence. Nếu vẫn có fence thì strip trước khi parse.
- Few-shot lấy 3 spec đã duyệt gần nhất từ vector DB, chọn theo tương đồng với yêu cầu.
- Khi quay lại `propose` sau khi fail cổng, đưa **thông báo lỗi cụ thể** vào prompt, không đưa lời khuyên chung chung.

---

## 13. API

| Method | Path | Mô tả |
|---|---|---|
| `POST` | `/runs` | Tạo run mới từ yêu cầu, trả `run_id` |
| `GET` | `/runs/{id}/events` | SSE stream theo hợp đồng 6.3 |
| `GET` | `/runs/{id}` | RunReport đầy đủ |
| `POST` | `/runs/{id}/confirm-plan` | Cổng HITL 1 |
| `POST` | `/runs/{id}/approve` | Body: `{files_hash, reviewer}`. Từ chối nếu hash không khớp |
| `POST` | `/runs/{id}/reject` | Body: `{reason}` |
| `POST` | `/runs/{id}/request-changes` | Body: `{feedback}` → quay về `propose` |
| `GET` | `/policy` | Trả 3 file chính sách hiện hành |
| `GET` | `/runs` | Lịch sử, lọc theo status |

---

## 14. Frontend — 5 màn

| Màn | Nội dung |
|---|---|
| Gửi yêu cầu | Ô nhập, chọn domain, nút gạt vai trò Engineer/Reviewer |
| Theo dõi tiến trình | Danh sách 15 chặng, cập nhật realtime qua SSE, hiện số lần tự sửa |
| Review | Monaco DiffEditor (4 file) bên trái; bảng bằng chứng bên phải: gates, checks, cost, timing; 3 nút Duyệt / Từ chối / Yêu cầu sửa |
| Chính sách | Hiển thị 3 file YAML ở chế độ chỉ đọc |
| Lịch sử | Bảng run, ai duyệt, lúc nào, chi phí bao nhiêu |

Màn Review là màn quan trọng nhất. Bảng bằng chứng phải hiện con số cụ thể, ví dụ "Nguồn 12.480 dòng, bronze 12.480 dòng, khớp", "Chạy lần 2 không phát sinh dòng mới", "4,2 giây → 0,9 giây", "0,012 USD". Những con số này làm sản phẩm trông chín hơn bất kỳ hiệu ứng giao diện nào.

---

## 15. Dữ liệu mẫu

`infra/seeds/` phải gieo lỗi **có chủ đích**. Dữ liệu sạch làm tầng thẩm định không bắt được gì và demo mất giá trị.

Bảng `sales_raw.orders` (Postgres):
- Mã đơn trùng giữa kênh web và POS
- Một số `amount` âm (hoàn tiền) và một số `NULL`
- `order_date` lẫn định dạng `DD/MM/YYYY` và `YYYY-MM-DD`
- Thiếu hẳn dữ liệu 2 ngày (test freshness)
- Cột `currency` lẫn VND và USD

Ba bảng phục vụ cảnh demo số 1:
- `sales_raw.customers` (tài khoản đã ký hợp đồng)
- `sales_raw.accounts`
- `mkt_raw.leads` và `mkt_raw.contacts` (người để lại email)

Một bảng lớn phục vụ cảnh demo số 2: đủ lớn để `dry_run` vượt trần trong `budgets.yml`.

Cân nhắc dùng extension TPC-DS của DuckDB (`CALL dsdgen(sf=1)`) để có 24 bảng schema phức tạp nếu cần chứng minh quy mô.

---

## 16. Eval

`eval/cases/` chứa 15 ca, mỗi ca là `{request, expected_outcome, golden_result?}`.

- 8 ca hợp lệ, có `golden_result` (kết quả đúng viết tay) để so từng dòng
- 5 ca **cố tình vi phạm chính sách**: 2 xung đột ngữ nghĩa, 2 vượt ngân sách, 1 chứa `DROP TABLE`
- 2 ca mơ hồ, mong đợi agent hỏi lại

Bảy con số cần báo cáo:

| Chỉ số | Cách đo |
|---|---|
| Tỷ lệ chạy được lần đầu | Không cần tự sửa |
| Tỷ lệ chạy được sau tự sửa | Trong trần 8 lần LLM |
| Tỷ lệ khớp kết quả mong đợi | So **từng dòng** với `golden_result`, không so chuỗi SQL |
| **Tỷ lệ chặn đúng** | Trên 5 ca vi phạm — chỉ số quan trọng nhất |
| Số lần tự sửa trung bình | |
| Sai số chi phí | \|ước tính − thật\| / thật |
| Cải thiện thời gian | baseline_sec / optimized_sec |

Baseline: người B viết tay 10 pipeline tương ứng, bấm giờ. Nếu agent thua ở mục nào, **báo cáo trung thực kèm phân tích**. Điều đó làm đồ án mạnh hơn là giấu đi.

---

## 17. Bất biến hệ thống

Viết thành test trong `tests/test_invariants.py`:

1. Sandbox là file DuckDB / dataset BigQuery **mới cho mỗi run**, xoá sau khi xong
2. Connection string tới prod **không tồn tại** trong môi trường agent
3. Mọi file deploy truy vết được về một `run_id` và một chữ ký phê duyệt
4. Không node LLM nào thực thi lệnh shell
5. Mọi phiên bản spec đều được lưu trong `spec_history`
6. `approval.hash == files_hash` là điều kiện bắt buộc của `deploy`
7. `llm_calls <= 8` với mọi run

---

## 18. Lộ trình 14 ngày và tiêu chí nghiệm thu

Không bắt đầu chặng sau khi chặng trước chưa đạt tiêu chí.

### Ngày 1 — Đóng băng hợp đồng
Cả nhóm, không ai code. Commit: 3 file policy, JSON Schema cho spec, model pydantic cho RunReport, hợp đồng SSE, 5 file `fixtures/spec_0*.json`.
**Nghiệm thu:** mọi người pull về đọc cùng một bộ hợp đồng.

### Ngày 2–4 — Lõi tất định, chưa có AI
- Người B: docker-compose + seed dữ liệu bẩn + **viết tay 1 pipeline hoàn chỉnh chạy đúng**, bấm giờ làm baseline
- Người D: 4 template Jinja + `render()` + `execute()`
- Người C: khung LangGraph 4 node rỗng, prompt nháp
- Người A: khung Next.js, màn nhập, Monaco, đọc RunReport mẫu

**Nghiệm thu:** `make run SPEC=fixtures/spec_0N.json` chạy đúng với cả 5 spec, không một dòng LLM nào trong hệ thống.

### Ngày 5–6 — Cổng và sổ bằng chứng
- Người D: 6 cổng + `evidence.py`
- Người B: `entity_scan.py` + 3 bảng `customer` khác định nghĩa + bảng lớn cho cảnh ngân sách

**Nghiệm thu:** `spec_04` (vi phạm domain) → `BLOCKED_SEMANTIC_CONFLICT`; `spec_05` (quét quá nhiều) → `BLOCKED_BUDGET`; cả hai ghi vào sổ bằng chứng.

### Ngày 7–8 — Vòng lặp agent
- Người C: nối LLM vào `planner`, `codegen`, `sql_fix`; `router.py` theo bảng mục 9.2
- Người B: optimizer 2 luật + đo trước/sau

**Nghiệm thu:** `make agent Q="Đưa bảng đơn hàng về warehouse, cập nhật mỗi giờ, tính doanh thu theo ngày"` ra RunReport `READY_FOR_REVIEW`, hoàn toàn qua CLI.

### Ngày 9 — **Tích hợp lần một, bắt buộc cả nhóm**
Nối agent ↔ API ↔ frontend. Từ hôm nay `make demo` chạy mỗi sáng.

### Ngày 10–11 — Hoàn thiện web và deploy
- Người D: FastAPI + SSE
- Người A: 5 màn, nút duyệt gửi kèm `files_hash`
- Người B: deploy vào code location Dagster, nạp lại, trigger, rollback nếu không xanh trong 120s
- Người C: cổng HITL 1 + chế độ hàng loạt 5 bảng **nếu còn thời gian**

**Nghiệm thu:** chạy trọn vẹn từ ô nhập trên web tới asset xanh trong Dagster UI.

### Ngày 12 — **Khóa tính năng**
Tích hợp lần hai. Sau 17h chỉ nhận commit sửa lỗi. Tính năng dở thì gỡ, không để code chết.

### Ngày 13 — Đo
Người A chạy `make eval` 15 ca. Người B chạy baseline viết tay. Ghi 7 con số.

### Ngày 14 — Kể chuyện
Video demo 3 phút theo 4 cảnh ở mục 2.1, slide, README, dọn repo.

---

## 19. Phụ thuộc và phương án dự phòng

**Thứ tự phụ thuộc:** template → cổng → agent → web. Nếu người D trễ ở ngày 2–4 thì cả nhóm trễ. Ai rảnh thì hỗ trợ người D trước.

| Rủi ro | Ngưỡng | Phương án |
|---|---|---|
| Dagster chưa lên | Hết ngày 4 | Bỏ Dagster khỏi luồng chính, chạy dbt trực tiếp, nối lại ngày 10 |
| BigQuery chưa cấu hình | Hết ngày 6 | Cổng ngân sách chạy trên DuckDB bằng ước lượng số dòng; đổi sang `dry_run` sau |
| Vòng tự sửa không ổn định | Hết ngày 8 | Giảm trần xuống 2 lần, ưu tiên cho ra RunReport sạch hơn là tự sửa giỏi |
| Chế độ hàng loạt không kịp | Ngày 11 | Cắt, không tiếc |

Cả bốn phương án giữ được câu chuyện, chỉ giảm độ bóng.

---

## 20. Quy trình nhóm

- Nhánh chính khoá, mỗi người nhánh riêng, merge cần một người khác xem
- Họp 15 phút mỗi sáng, chỉ báo chỗ tắc
- Mỗi mảng phải có dữ liệu giả để người khác chạy được mà không cần chờ
- Sửa hợp đồng ở mục 6 phải báo cả nhóm **trong ngày**
- `make demo` chạy mỗi sáng từ ngày 9
