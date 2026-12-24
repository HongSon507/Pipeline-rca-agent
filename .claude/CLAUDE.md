# CLAUDE.md

Agent giám sát pipeline dữ liệu: khi có lỗi thì thu bằng chứng, phân tích nguyên nhân gốc, đề xuất khắc phục, và chỉ
retry/backfill sau khi On-call duyệt.

- `docs/SPEC.md`: phạm vi, kiến trúc, hợp đồng dữ liệu, kịch bản lỗi. Đọc trước khi viết module nào.
- `plans/pipeline-rca-agent.md`: các bước xây và tiến độ.

## Luật cứng, không được vi phạm

1. LLM chỉ đề xuất. Định tuyến, chọn tham số hành động và thực thi là code tất định.
2. Mọi retry/backfill cần phê duyệt của On-call gắn với `action_hash`. Hash tính lại lúc duyệt và ngay trước khi gửi; lệch, quá hạn 30 phút hoặc có lần phân tích mới thì mất hiệu lực.
3. Chỉ tác động đích có trong `policy/environments.yml`. File này ánh xạ môi trường → URL Dagster, code location, job, asset, số partition tối đa. `Actor` lấy URL từ đây và đọc lại run cha để đối chiếu pipeline và partition trước khi gửi.
4. Giả thuyết phải trích `evidence_id` thuộc sự cố và câu trích là chuỗi con của nội dung. Không có trích dẫn hợp lệ thì kết quả là `unknown`.
5. Trần gọi LLM (mặc định 4/sự cố) và USD đọc từ `policy/limits.yml`: 0.25 USD mỗi sự cố, 5 USD mỗi ngày. Trước mỗi lần gọi, tăng bộ đếm và giữ chỗ chi phí tối đa theo `max_tokens`. Phân tích lại không đặt lại bộ đếm; On-call được cấp thêm ngân sách một lần mỗi sự cố, có audit.
6. Log là dữ liệu không tin cậy: che bí mật trước khi lưu, đặt trong khối phân tách khi đưa vào prompt; LLM không có tool ghi.
7. Nhãn thật của sự cố không bao giờ nằm trong dữ liệu agent đọc được.
8. Không gửi lại mù. Mỗi run/backfill mang tag `action_id`, `incident_id`, `target_key`. Trước khi gửi, kiểm tra mọi run/backfill đang chạy trên cùng đích. Hành động `submitting` chưa đối soát xong thì chặn tạo hành động mới trên đích đó, kể cả sau khi phân tích lại.
9. Audit chỉ thêm, ghi cùng transaction với đổi trạng thái.
10. Cổng trong `src/gates/` là hàm thuần và có unit test. Dùng `logging`, không `print`. Frontend không `any`, không `localStorage`.

## Quy ước

- Python 3.11 trong `.venv`, type hint đầy đủ, pydantic v2 cho dữ liệu qua ranh giới module, không dùng dict trần.
- Viết test trước. Test không cần mạng hay khóa LLM; test cần Postgres gắn marker `integration`.
- Không thêm thư viện ngoài `requirements.txt` và danh sách đã duyệt ở mục 4 của kế hoạch mà không hỏi.
- Không sửa `policy/` bằng code; chỉ người sửa, qua git.
- Không mở rộng phạm vi ngoài mục 1 của `docs/SPEC.md`.

## Lệnh (PowerShell)

```powershell
.\.venv\Scripts\python.exe -m pytest tests
.\.venv\Scripts\python.exe -m ruff check src tests
.\.venv\Scripts\python.exe -m uvicorn src.main:app --reload --port 8000
cd web; npm run typecheck; npm run build
```

Yêu cầu mâu thuẫn với luật cứng thì luật cứng thắng, và báo lại mâu thuẫn thay vì tự chọn.
