# UI-SPEC.md — Wireframe & UI Flow v2.1

Thay thế v1.0 và v2.0. Đọc cùng `SPEC.md` (workflow P0–P17) và `CLAUDE.md` (bảy luật cứng).

**Phạm vi: 8 ngày, 4 người.** Bản này giữ đủ hạng mục của v2.0 nhưng **hạ độ sâu** từng cái xuống mức chứng minh được. Mục 1 là phần quan trọng nhất của tài liệu, vì nó ngăn việc làm sâu hơn cần thiết.

Tham chiếu thiết kế: **dbt wizard / dbt Copilot**, **Copilot in Microsoft Fabric**, **Databricks Genie**.

---

## 1. Mức độ sâu cho từng hạng mục

Đọc cột "Đủ khi" trước khi dựng bất cứ thứ gì. Vượt mức này là lấy thời gian của hạng mục khác.

| Hạng mục | Đủ khi | Không làm |
|---|---|---|
| Wizard | 3 bước: mô tả → kế hoạch → xác nhận | Bước chọn nguồn riêng, bước đối chiếu chính sách riêng |
| Dải bằng chứng | 5 ô, số thật từ `RunReport` | Ô `hash_reconcile` |
| Màn chặn | 2 biến thể: ngữ nghĩa, ngân sách | Biến thể AST (chỉ hiện dòng lỗi trong tab Log) |
| Editor | Đọc là chính, diff 4 file | Sửa và lưu trực tiếp trong editor |
| Trợ lý | Khung bên phải, **một** hành động: "Vì sao bị chặn" | Hỏi đáp tự do, gợi ý riêng theo từng phase |
| Hành động nội tuyến | Một nút ở lề: "Giải thích khối này" | Sinh test, sửa nội tuyến |
| Nhãn tin cậy | Nhãn tĩnh "Dựa trên mẫu #N" / "Mẫu mới" | Xếp hạng tương đồng, lịch sử mẫu |
| Deploy | Ghi file vào code location, người xem mở Dagster UI thấy asset | Trigger qua API, đếm ngược 120s, rollback tự động |
| Chi phí BigQuery | Đúng **một** run demo có số `dry_run` thật; còn lại DuckDB ghi rõ "ước tính" | Mọi run chạy BigQuery |
| Hàng loạt | 3 bảng, chạy **tuần tự**, bảng tiến trình | Song song, duyệt gộp |
| Chính sách | Một trang chỉ đọc, 3 tab YAML | Sổ thực thể, đếm số lần luật đã chặn |
| Review | Thanh dưới cùng của M2, không tách màn | Màn riêng có 4 tab |
| Lịch sử | **Bỏ màn.** Sổ bằng chứng vẫn ghi đủ, xuất CSV bằng lệnh | Giao diện tra cứu |

Ba thứ bỏ hẳn: màn Lịch sử, cổng `schema_real`, phép `hash_reconcile`. Không thứ nào xuất hiện trong bốn cảnh demo.

---

## 2. Bốn cảnh demo — mọi thứ phục vụ chúng

| # | Cảnh | Màn | Phase |
|---|---|---|---|
| 1 | Chặn xung đột định nghĩa `customer` giữa Sales và Marketing | M3 | P3 |
| 2 | Chặn vượt ngân sách, agent rút gọn rồi qua | M3 → M2 | P8 |
| 3 | Sinh sai tên cột, tự sửa ở lần hai | M2 | P7→P4 |
| 4 | Dải bằng chứng có chi phí bằng tiền, duyệt, deploy | M2 | P10–P16 |

Cảnh 1 và 2 quan trọng nhất. Nếu phải cắt, cắt cảnh 3.

---

## 3. Kiến trúc thông tin

Ba vùng cố định, theo mô hình Fabric:

```
┌──────┬────────────────────────────────────┬──────────────┐
│ Rail │  Canvas                            │  Trợ lý      │
│      │  ┌──────────────────────────────┐  │              │
│ Run  │  │ Header: tên, version, trạng  │  │ Đóng mặc     │
│ Plcy │  │ thái, nhãn Sandbox           │  │ định         │
│      │  ├──────────────────────────────┤  │              │
│ ──── │  │ Thanh phase                  │  │ Tự mở khi bị │
│ Vai  │  ├──────────────────────────────┤  │ chặn, hoặc   │
│ trò  │  │ Dải bằng chứng               │  │ khi bấm      │
│      │  ├──────────────────────────────┤  │ "Giải thích" │
│      │  │ Nội dung theo màn            │  │              │
└──────┴────────────────────────────────────┴──────────────┘
```

Rail 200px, chỉ hai mục: Run và Chính sách. Canvas tối thiểu 720px. Trợ lý 340px, **mặc định đóng**.

Luồng: Đăng nhập → Danh sách run → M1 Tạo → M2 Chi tiết → (M3 Chặn) → duyệt trong M2 → deploy.

---

## 4. Dải bằng chứng

Thành phần dùng lại nhiều nhất, và là chỗ duy nhất được phép nổi bật. **Dựng đầu tiên.**

```
┌──────────────────────────────────────────────────────────────┐
│ Đối soát dòng  Idempotent   dbt test   Byte quét    Thời gian │
│ 12.480=12.480   Không đổi    6/6 đạt    1,2 GB       4,2→0,9s │
│ ● Đạt           ● Đạt        ● Đạt      0,012 USD    ● Cải    │
│                                         ● Trong hạn    thiện  │
└──────────────────────────────────────────────────────────────┘
```

- Mỗi ô là **một con số quan sát được**, không phải nhãn định tính.
- Ô Byte quét hiện cả byte và USD. Trên DuckDB thêm chữ nhỏ "ước tính"; trên run BigQuery không có chữ đó.
- Màu luôn đi kèm chữ trạng thái.
- Ô chưa đo hiện dấu gạch ngang, không hiện 0.
- Có ô fail thì ô đó nhảy lên đầu, dải đổi viền.
- Click một ô cuộn tới phần chi tiết trong tab Log.

Năm ô khớp đúng `checks`, `cost`, `timing` trong `RunReport`.

---

## 5. Màn hình

Bốn màn cộng một trang phụ. Không hơn.

### M0 — Đăng nhập và danh sách run

Gộp làm một. Đăng nhập tài khoản cấp sẵn, nút chọn vai trò để mô phỏng.

Sau khi vào: bảng run gồm tên, version, trạng thái, phase đang ở, cập nhật. Engineer có nút **Tạo yêu cầu**. Reviewer thấy run `READY_FOR_REVIEW` lên đầu.

Một dòng trên đầu bảng: ngân sách hôm nay đã dùng bao nhiêu trên tổng. Một dòng, không phải khối riêng. Đủ để nói đây là control plane.

Trống: Engineer thấy nút tạo; Reviewer thấy "Chưa có yêu cầu cần duyệt".

### M1 — Tạo yêu cầu (wizard 3 bước)

Phủ **P1–P2**. Thanh tiến trình 3 chấm ở đầu canvas.

**Bước 1 — Mô tả.** Ô nhập tiếng Việt, chọn domain. Cột phụ liệt kê bảng có sẵn trong domain đó, bung ra xem schema. Không phải bước riêng, chỉ là cột phụ.

**Bước 2 — Kế hoạch.** Agent trả về ánh xạ nguồn, khóa loại trùng, cột cursor, công thức chỉ số, lịch chạy, chế độ ghi. Sửa tại chỗ được. Câu hỏi làm rõ (tối đa một) ở đầu khối.

Cổng ngữ nghĩa P3 chạy ngay khi vào bước này. Có xung đột thì chuyển thẳng M3, không cho sang bước 3.

**Bước 3 — Xác nhận.** Tóm tắt một trang, nút **Xác nhận & sinh code**. Chỉ bật khi trường bắt buộc đã đủ.

Ô chọn nhiều bảng ở bước 1 bật chế độ hàng loạt: tối đa 3 bảng, chạy tuần tự.

### M2 — Chi tiết run

Phủ **P3–P16**. Màn trung tâm, gồm cả review.

**Header:** tên, `v3`, trạng thái, nhãn `Sandbox`, nút Hủy khi đang chạy.

**Thanh phase:** 17 chấm có nhãn ngắn. Chấm đã qua tô đặc, chấm hiện tại nổi, chấm lỗi đổi màu kèm chữ. Click cuộn tới log phase đó. Không có thanh phần trăm.

**Dải bằng chứng:** hiện từ khi P10 xong.

**Ba tab:**

| Tab | Nội dung |
|---|---|
| Đặc tả | JSON spec dạng bảng đọc được. Nhãn tin cậy ở đầu: "Dựa trên mẫu đã duyệt #12 — an@company.vn" hoặc "Mẫu mới — chưa có tiền lệ" |
| Mã nguồn | Cây 4 file (`ingestion/*.py`, `models/*.sql`, `models/*.yml`, `dagster/*.py`). Monaco chế độ diff, so version hiện tại với version trước. Một nút ở lề: "Giải thích khối này" |
| Log | Log theo phase, có lọc. Hai nhãn tách biệt: **Chạy được** và **Đúng nghiệp vụ** |

**Ba bộ đếm** hiện tách biệt ngay dưới thanh phase: `Sửa spec 1/2`, `Sửa SQL 2/2`, `Gọi LLM 5/6`. Chạm trần thì hiện rõ vòng nào hết và bước tiếp theo.

**Thanh review ở đáy màn.** Chỉ hiện khi trạng thái là `READY_FOR_REVIEW`:

- Ô nhận xét
- Ba nút: **Phê duyệt**, **Yêu cầu sửa**, **Từ chối**
- Yêu cầu sửa và Từ chối bắt buộc có nhận xét
- Phê duyệt hiện bước xác nhận lại `v3` và 8 ký tự đầu của `files_hash`
- Không tự duyệt run của mình: nút khóa, lý do hiện ngay cạnh
- Sau khi duyệt, thanh này đổi thành nút **Deploy**

**Deploy:** ghi 4 file vào code location, hiện đường dẫn, và một dòng hướng dẫn mở Dagster UI để thấy asset. Không tự trigger, không rollback tự động. Nếu dbt chạy thật thì hiện bảng gold vừa dựng.

**Giữ từ v1.0:** lưu phiên bản làm mất hiệu lực bằng chứng; khi đang chạy editor chỉ đọc; timeout hoặc hủy có nút chạy lại và không ghi thành công; rời trang khi có sửa chưa lưu thì hỏi Lưu / Bỏ / Ở lại.

### M3 — Màn chặn

Phủ **P3** và **P8**. Hai trong bốn cảnh demo nằm ở đây, nên dựng sớm.

Là màn đầy đủ, không phải hộp thoại. Bị chặn là kết quả hợp lệ của hệ thống.

Bốn khối cố định:

1. **Chuyện gì xảy ra** — một câu, ngôn ngữ người dùng
2. **Bằng chứng** — số liệu cụ thể
3. **Luật nào áp dụng** — trích đúng đoạn YAML, kèm `policy/domains.yml:14`
4. **Bước tiếp theo** — nút cụ thể

**Biến thể xung đột ngữ nghĩa.** Hai cột cạnh nhau, mỗi cột là một domain với định nghĩa và danh sách bảng thuộc về nó. Nút: *Chuyển steward domain Sales*, *Chọn một domain rồi thử lại*.

**Biến thể vượt ngân sách.** Thanh so sánh byte ước tính với trần. Liệt kê nguyên nhân cổng phát hiện được. Nút: *Yêu cầu agent rút gọn* (quay về P4), *Xin nâng trần* (tạo phiếu, không tự nâng).

Khi vào M3, khung trợ lý tự mở với hành động "Vì sao bị chặn".

**Vi phạm AST** không có màn riêng: hiện dòng lỗi trong tab Log của M2 với trạng thái `BLOCKED_AST`.

### P1 — Trang Chính sách

Ba tab tương ứng ba file YAML, chỉ đọc, có tô cú pháp. Không thêm gì. Mất chừng hai giờ, và nó là bằng chứng trực quan rằng bộ luật do con người sở hữu.

---

## 6. Trợ lý và hành động nội tuyến

Giữ hạng mục, hạ độ sâu tối đa.

**Khung trợ lý.** Mặc định đóng. Tự mở trong đúng hai tình huống: khi vào M3, và khi bấm "Giải thích khối này" trong M2. Nội dung là câu trả lời theo ngữ cảnh, không phải hội thoại nhiều lượt. Ô nhập có, nhưng trong prototype trả về nội dung giả lập.

Trợ lý **không thực thi** gì. Nó giải thích và có thể mở sẵn một hành động; người bấm.

**Hành động nội tuyến.** Một nút ở lề trái của editor, hiện khi rê chuột: *Giải thích khối này*. Không gợi ý tự động khi gõ. Không sinh test nội tuyến.

**Nhãn tin cậy.** Ở đầu tab Đặc tả và trong thanh review. Hai dạng tĩnh, lấy từ P17. Đây là thứ rẻ nhất để làm người duyệt yên tâm, nên đừng bỏ dù nó chỉ là một dòng chữ.

---

## 7. UI Flow

```mermaid
flowchart TD
  A[M0 Đăng nhập + danh sách] --> B{Vai trò}
  B -->|Engineer| C[M1 Bước 1: mô tả]
  B -->|Reviewer| R[M2 của run chờ duyệt]

  C --> D[P1 Lập kế hoạch]
  D --> PC{P3 Cổng ngữ nghĩa}
  PC -->|Xung đột| M3A[M3 Chặn: hai định nghĩa]
  M3A --> C
  PC -->|Đạt| E[M1 Bước 3: xác nhận]

  E --> F[P4-P6 Sinh spec, render]
  F --> G{P7-P8 Tĩnh và ngân sách}
  G -->|Vượt trần| M3B[M3 Chặn: ngân sách]
  M3B -->|Rút gọn| F
  G -->|Vi phạm AST| BA[M2 Log: BLOCKED_AST]
  G -->|Đạt| H[P9-P12 Chạy thử, thẩm định]

  H --> I{Đạt hết?}
  I -->|Lỗi spec, còn lượt| F
  I -->|Lỗi SQL, còn lượt| H
  I -->|Hết lượt| J[NEEDS_HUMAN, hiện error_trace]
  I -->|Đạt| K[P13 Tối ưu]

  K --> L{Nhanh hơn và đúng?}
  L -->|Có| M[Dùng bản tối ưu]
  L -->|Không| N[Giữ baseline]
  M --> O[P14 READY_FOR_REVIEW]
  N --> O

  O --> R
  R --> S{Quyết định}
  S -->|Yêu cầu sửa| F
  S -->|Từ chối| T[Đóng run, lưu lý do]
  S -->|Phê duyệt| U[P16 Ghi file vào code location]
  U --> V[P17 Lưu mẫu đã duyệt]
```

---

## 8. Từ vựng trạng thái

| Kỹ thuật | Hiện trên UI | Màu |
|---|---|---|
| `DRAFT` | Nháp | trung tính |
| `PLAN_CONFIRMED` | Đã xác nhận kế hoạch | trung tính |
| `GENERATING` | Đang sinh | chờ |
| `VALIDATING` | Đang thẩm định | chờ |
| `READY_FOR_REVIEW` | Chờ duyệt | chờ |
| `APPROVED` | Đã duyệt | đạt |
| `DEPLOYED` | Đã triển khai | đạt |
| `NEEDS_HUMAN` | Cần người xử lý | chặn |
| `BLOCKED_SEMANTIC_CONFLICT` | Chặn: xung đột định nghĩa | chặn |
| `BLOCKED_BUDGET` | Chặn: vượt ngân sách | chặn |
| `BLOCKED_AST` | Chặn: lệnh không cho phép | chặn |
| `REJECTED` | Từ chối | chặn |
| `INFRA_ERROR` | Lỗi hạ tầng | chặn |

**Ba nhãn không được lẫn nhau:** *Chạy được* (thực thi xong), *Đúng nghiệp vụ* (qua thẩm định), *Đã duyệt* (có chữ ký người).

---

## 9. Định hướng thị giác

Chủ thể là bảng điều khiển vận hành cho kỹ sư dữ liệu. Người dùng đọc số và diff lâu, và phải phân biệt trạng thái trong một cái liếc.

**Màu** — nền sáng, ám lạnh:

| Tên | Hex | Dùng ở |
|---|---|---|
| `paper` | `#F7F8F6` | Nền canvas |
| `ink` | `#1B2024` | Chữ chính |
| `slate` | `#5A6470` | Chữ phụ, nhãn |
| `rule` | `#D8DCD6` | Đường kẻ, viền bảng |
| `pass` | `#2E6F4E` | Đạt |
| `block` | `#8C2F2F` | Chặn |
| `wait` | `#8A6D1F` | Đang chạy, chờ duyệt |
| `action` | `#2B4C7E` | CTA chính, chỉ dùng cho hành động |

Ba màu trạng thái để trầm có chủ đích: trong công cụ quản trị, màu chói gây chai lì cảnh báo. Màu không bao giờ đứng một mình.

**Chữ:** `Public Sans` cho giao diện, `JetBrains Mono` cho mọi thứ là dữ liệu — SQL, tên bảng, hash, số đo. Ranh giới này chở thông tin: nhìn mặt chữ là biết đang đọc lời của sản phẩm hay giá trị lấy từ hệ thống. Không dùng mono cho nhãn trang trí.

Không viết hoa toàn bộ cho nhãn. Không eyebrow phía trên tiêu đề. Không mũi tên trong chữ nút.

**Bố cục:** lưới 12 cột, canh trái. Bảng là thành phần chủ đạo, không phải thẻ bo góc. Bo góc 4px cho mọi thứ, riêng dải bằng chứng để 0px để nó đọc như một thanh thiết bị. Đổ bóng chỉ cho lớp nổi thật (hộp thoại, dropdown).

**Chuyển động:** chỉ khi người dùng gây ra và chỉ để cho thấy cái gì đã đổi. Thanh phase đổi trạng thái tức thì, không trượt. Tôn trọng `prefers-reduced-motion`.

---

## 10. Nguyên tắc UI

1. Một CTA chính mỗi bước; lý do khóa nút hiện ngay cạnh hành động.
2. Ba nhãn *Chạy được*, *Đúng nghiệp vụ*, *Đã duyệt* không dùng lẫn.
3. Lỗi giữ nguyên dữ liệu đã nhập; thông báo gồm nguyên nhân và bước tiếp theo.
4. Không hiện phần trăm tiến độ giả; dùng tên phase, thời gian, log.
5. Desktop 1024–1440px; màn nhỏ xếp ba vùng thành cột dọc.
6. Điều khiển có nhãn, truy cập bàn phím, focus nhìn rõ.
7. Mọi con số hiện ra phải truy được về một phép đo trong `RunReport`.
8. Màn chặn là màn đầy đủ, không phải hộp thoại.
9. Trợ lý không thực thi; nó mở sẵn hành động, người bấm.
10. Chi phí luôn hiện bằng tiền, không chỉ bằng byte.

---

## 11. Thứ tự dựng trong 8 ngày

| Ngày | Dựng gì | Nghiệm thu |
|---|---|---|
| 1 | Khung 3 vùng, từ vựng trạng thái, token màu và chữ | Rail và canvas rỗng chạy được |
| 2 | **Dải bằng chứng** với `RunReport` giả | Đủ 5 ô, đủ trạng thái đạt/fail/chưa đo |
| 3 | M2 khung: header, thanh phase, 3 tab, 3 bộ đếm | Đọc được `RunReport` giả đầy đủ |
| 4 | **M3 hai biến thể** + thanh review ở đáy M2 | Hai cảnh demo dựng được bằng dữ liệu giả |
| 5 | M1 wizard 3 bước, M0, trang Chính sách | Đi hết luồng bằng dữ liệu giả |
| 6 | Nối API thật, SSE, khung trợ lý | Chạy thật một lượt từ đầu tới cuối |
| 7 | Deploy, nhãn tin cậy, vá lỗi | `make demo` chạy trơn |
| 8 | Quay video, chụp màn hình, slide | |

Thứ tự này đảo so với thói quen thường gặp: dải bằng chứng và màn chặn làm **trước** màn tạo yêu cầu. Lý do là hai thứ đó khó và quan trọng, còn wizard thì dễ và ai cũng làm được nhanh.

Nếu đến hết ngày 5 chưa đi hết luồng bằng dữ liệu giả, bỏ trang Chính sách và khung trợ lý, dồn thời gian cho M2 và M3.

---

## 12. Kịch bản kiểm thử prototype

Sáu kịch bản, hai cái đầu là cảnh demo quan trọng nhất:

1. **Chặn ngữ nghĩa.** Yêu cầu chạm `customer`; M3 hiện hai định nghĩa; trợ lý tự mở; nút chuyển steward hoạt động; run lưu ở `BLOCKED_SEMANTIC_CONFLICT`.
2. **Chặn ngân sách.** Yêu cầu quét bảng lớn; M3 hiện thanh so sánh byte; bấm "Yêu cầu agent rút gọn" quay về P4; lần hai đạt.
3. Đi hết wizard, sinh code, chạy đạt, dải bằng chứng đủ 5 ô có số cụ thể.
4. Giả lập sai doanh thu: `metric_reconcile` fail; thanh review không hiện; sửa rồi chạy lại.
5. Reviewer yêu cầu sửa kèm nhận xét; bộ đếm vòng spec đặt lại về 0; Engineer gửi lại.
6. Sau duyệt, sửa code: version tăng, `files_hash` đổi, phê duyệt cũ mất hiệu lực, nút Deploy khóa.

---

## 13. Phạm vi prototype

Các nút chỉ đổi trạng thái mô phỏng cho tới ngày 6. Từ ngày 6 nối API thật. Không GitHub, không trigger Dagster qua API, không rollback tự động. Số liệu trước ngày 7 là minh họa; số liệu trong video demo phải là số thật từ `RunReport`.

Chi tiết validation, đối soát job và phân quyền triển khai theo `SPEC.md`.

---

## 14. Điểm kiểm tra cuối ngày 3

Toàn bộ kế hoạch trên giả định lõi tất định đã xong đúng hạn. Cuối ngày 3, nếu `make run SPEC=fixtures/spec_01.json` chưa chạy đúng cả 5 fixture thì UI phải cắt tiếp: bỏ M1 wizard (thay bằng một ô nhập đơn), bỏ trang Chính sách, bỏ khung trợ lý, và demo M2 cộng M3 bằng dữ liệu tĩnh.

Chốt quy tắc khách quan này ngay từ bây giờ, đừng để tranh luận vào ngày 6.
