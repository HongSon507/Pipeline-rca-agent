# CLAUDE.md

File này Claude Code đọc mỗi phiên. Đặc tả đầy đủ nằm ở `SPEC_1.md` — đọc nó trước khi viết bất kỳ module nào.

## Dự án là gì

Control plane cho việc sinh pipeline ELT. Nhận yêu cầu tiếng Việt, sinh trọn bộ pipeline (ingestion + transform + orchestration), tự chạy thử trên sandbox, tự sửa khi lỗi, đối chiếu với bộ luật do con người khai báo, xuất bằng chứng đo được, chờ kỹ sư duyệt rồi mới deploy.

**Sản phẩm không phải là "AI viết SQL".** Giá trị nằm ở bộ luật, các cổng cưỡng chế và sổ bằng chứng. Bộ sinh code là thành phần thay thế được.

## Bảy luật cứng — không được vi phạm

1. **LLM không viết code tự do.** Node `codegen` xuất ra JSON spec. Code thật do Jinja template render. Ngoại lệ duy nhất: biểu thức SQL bên trong `transform.metrics[].expr` và `transform.filters[]`, và chỗ đó phải qua cổng `ast`.
2. **LLM không quyết định định tuyến.** Việc đi tiếp, quay lui hay dừng do máy trạng thái tất định quyết, theo bảng trong `SPEC_1.md`. Không bao giờ hỏi LLM "có nên thử lại không".
3. **LLM không chạy shell.** Không có node nào được gọi `subprocess` với chuỗi do LLM sinh.
4. **Không có credential prod trong môi trường.** Agent chỉ thấy connection tới sandbox. Đây là ràng buộc môi trường, không phải lời dặn trong prompt.
5. **Mọi lần ghi ra ngoài sandbox đều cần phê duyệt gắn với `files_hash`.** File đổi sau khi duyệt thì phê duyệt mất hiệu lực.
6. **Cổng luôn tất định.** Mọi hàm trong `control_plane/gates/` phải là hàm thuần, không gọi LLM, có unit test.
7. **Trần toàn cục 8 lần gọi LLM cho một run.** Chạm trần thì `status = NEEDS_HUMAN`, không chạy tiếp.

## Quy ước code

- Python 3.11, type hint đầy đủ, `pydantic` v2 cho mọi cấu trúc dữ liệu qua ranh giới module.
- Không dùng dict trần cho spec hay report. Dùng model pydantic trong `control_plane/models.py`.
- Mọi hàm cổng trả về `GateResult(name, result, detail, observed)` với `result in {"pass","fail","escalate"}`.
- Log có cấu trúc, mỗi dòng kèm `run_id`.
- Không `print`, dùng `logging`.
- Frontend: TypeScript, không `any`.

## Thứ tự xây — không đảo

Template và execute → cổng và sổ bằng chứng → agent → API → frontend.

Không viết node LLM nào trước khi `render()` và `execute()` chạy đúng trên cả 5 file trong `fixtures/`.

## Lệnh

```bash
make up            # docker-compose lên Postgres nguồn, warehouse, Dagster
make seed          # nạp dữ liệu mẫu có lỗi chủ đích
make render SPEC=fixtures/spec_01.json   # render không chạy
make run SPEC=fixtures/spec_01.json      # render + execute + gates, không dùng LLM
make agent Q="..."                        # chạy full agent qua CLI
make test          # unit test
make eval          # chạy 15 ca trong eval/cases
make demo          # chạy trọn kịch bản vàng, không cần người bấm
```

`make demo` phải chạy được mỗi ngày kể từ khi có phiên bản đầu tiên. Nó là thước đo duy nhất cho câu hỏi hệ thống còn sống hay không.

## Những gì KHÔNG làm

- Không thêm thư viện ngoài danh sách trong `SPEC_1.md` mà không hỏi.
- Không dùng `localStorage`/`sessionStorage` trong frontend artifact.
- Không tự mở rộng phạm vi. Danh sách ngoài phạm vi nằm trong `SPEC_1.md`, tôn trọng nó.
- Không sửa file trong `policy/` bằng code. Chỉ con người sửa, qua git.
- Không viết code xử lý trường hợp "nếu LLM trả về sai định dạng thì đoán ý". Sai định dạng thì fail cổng `spec_schema` và quay lại codegen.

## Khi bí

Nếu một yêu cầu trong `SPEC_1.md` mâu thuẫn với luật cứng ở trên, luật cứng thắng, và báo lại mâu thuẫn thay vì tự chọn.
