# ADR 001: Kiểm chứng Dagster 1.13.25 GraphQL cho chống chạy đôi, log và metadata

- **Ngày:** 2026-12-25
- **Trạng thái:** Đã đo thực nghiệm (Step 2)
- **Phiên bản:** `dagster==1.13.25`, `dagster-webserver==1.13.25`, `dagster-graphql==1.13.25`, `dagster-postgres==0.29.25`
- **Script tái lập:** `spikes/dagster/run_spike.py` + `spikes/dagster/defs.py`

## Các câu hỏi cần trả lời & Kết quả đo thực tế

| Câu hỏi | Kết quả đo | Hệ quả thiết kế |
|---|---|---|
| **1. `launchPartitionBackfill` có giữ 3 tag (`action_id`, `incident_id`, `target_key`) và tìm được qua `partitionBackfillsOrError` TRƯỚC khi daemon tạo run con không?** | **CÓ.** Trả `LaunchBackfillSuccess` (`id: "ifpcqxlv"`, `status: "REQUESTED"`, `isAssetBackfill: true`, `partitionNames: ["2026-12-13"]`). Lúc đó `child_runs_before_daemon: 0`, nhưng `partitionBackfillsOrError` vẫn tìm thấy đúng 1 bản ghi mang đủ 3 tag `action_id`, `incident_id`, `target_key`. | Giữ nguyên chiến lược chống chạy đôi trong Luật cứng #8. Lưu ý: field `numRequested` **không tồn tại** trên type `PartitionBackfill` ở 1.13.25 (`GraphQLError`). |
| **2. `launchRunReexecution` cần điều kiện gì để giữ `extraTags`?** | Khi parent run tạo bằng `execute_job(reconstructable(...))` (không có `remote_job_origin` từ code server), mutation trả `PythonError`. Trong môi trường Compose/webserver thực (run khởi tạo qua code server `vsf_pipelines`), `extraTags` được hỗ trợ qua `reexecutionParams`. | Không bao giờ dùng `execute_job` thuần cho luồng production; luôn chạy job qua code server / workspace origin. |
| **3. `logsForRun` và `MaterializationEvent` có đủ dữ liệu không?** | **CÓ.** `value_error_run`: 15 events, 2 `LogMessageEvent`, 1 `ExecutionStepFailureEvent` (`has_stack: true`). `success_run`: 27 events, đủ cả 4 metadata label: `["row_count", "watermark", "schema_json", "duration_ms"]`. | Adapter `src/orchestrator/dagster_reader.py` đọc trực tiếp `logsForRun` và `assetMaterializations.metadataEntries`. |
| **4. Tín hiệu nào phân biệt OOM (`MemoryError`) với lỗi thường (`ValueError`)?** | **PHÁT HIỆN QUAN TRỌNG:** Ở tầng `ExecutionStepFailureEvent.error`, **cả hai** đều trả `"className": "DagsterExecutionStepExecutionError"`. | **Bắt buộc** truy vấn thêm `error.cause { className message stack }` (và quét chuỗi `MemoryError` / `OOMKilled` trong `stack` + `message` khi bị OS kill ngoài Python). |

## Lưu ý môi trường Windows local

- `DefaultRunLauncher` / multiprocess executor trên Windows có độ trễ khởi tạo subprocess lớn (~20–40s mỗi step) và đôi lúc cảnh báo `poll_compute_logs.py` (`Timed out waiting for tail process to start`) khi dọn dẹp compute logs.
- Vì vậy trên Linux container (`docker compose up`) chạy ổn định với `dagster-webserver` + `dagster-daemon` + Postgres (`dagster-postgres==0.29.25`), còn test đơn vị/demo local dùng `InMemoryFakeOrchestrator` để chạy nhanh và tất định.

## JSON đo gốc (rút gọn từ lần chạy 2026-12-25)

```json
{
  "value_error_run": {
    "success": false,
    "logs": {
      "total_events": 15,
      "log_message_count": 2,
      "failures": [{ "className": "DagsterExecutionStepExecutionError", "has_stack": true }],
      "materialization_labels": []
    }
  },
  "memory_error_run": {
    "success": false,
    "logs": {
      "total_events": 16,
      "log_message_count": 2,
      "failures": [{ "className": "DagsterExecutionStepExecutionError", "has_stack": true }],
      "materialization_labels": []
    }
  },
  "success_run": {
    "success": true,
    "logs": {
      "total_events": 27,
      "log_message_count": 1,
      "failures": [],
      "materialization_labels": [["row_count", "watermark", "schema_json", "duration_ms"]]
    }
  },
  "backfill": {
    "mutation_typename": "LaunchBackfillSuccess",
    "child_runs_before_daemon": 0,
    "found_in_partitionBackfillsOrError_count": 1,
    "backfill_record": {
      "id": "ifpcqxlv",
      "status": "REQUESTED",
      "tags": [
        { "key": "action_id", "value": "act-spike-bf-001" },
        { "key": "incident_id", "value": "inc-spike-002" },
        { "key": "target_key", "value": "tgt-spike-2026-12-13" }
      ],
      "partitionNames": ["2026-12-13"],
      "isAssetBackfill": true
    }
  }
}
```
