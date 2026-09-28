# VSF Pipeline Control UI

Next.js App Router + React + TypeScript + Monaco DiffEditor. Giao diện theo UI-SPEC, dùng Public Sans / JetBrains Mono và bộ màu trong tài liệu.

Trang workspace và màn chi tiết được làm lại với cảm hứng từ [Fabric Data Factory pipeline canvas](https://learn.microsoft.com/en-us/fabric/data-factory/pipeline-landing-page) và [Copilot panel](https://learn.microsoft.com/en-us/fabric/data-factory/copilot-fabric-data-factory-get-started): ô nhập yêu cầu nổi bật, canvas thể hiện quan hệ nguồn → dlt → dbt → Dagster, thanh thao tác ngữ cảnh và panel giải thích bên phải. Đây là thiết kế VSF, không phải bản sao giao diện Microsoft.

## Chạy

```sh
cd web
npm ci
npm run dev
```

Mở http://localhost:3000. Kiểm tra production: `npm run build`; kiểm tra TypeScript: `npm run typecheck`; kiểm tra các chốt review/deploy: `npm test` (Node.js 24).

## Luồng demo

- Danh sách run: tìm kiếm, lọc trạng thái, đổi vai trò Engineer / Reviewer.
- Tạo yêu cầu: wizard ba bước, chọn tối đa ba bảng; các run mô phỏng chạy tuần tự.
- Chi tiết: sáu nhóm tiến trình bung ra P0–P17, dải bằng chứng, sáu cổng và bốn phép đối soát trong log, đặc tả, bốn file trong Monaco DiffEditor, tải artifact JSON.
- Review: chuyển sang Reviewer để duyệt run của Minh. Yêu cầu sửa / từ chối cần nhận xét; không tự duyệt; xác nhận version/hash trước khi duyệt. Sửa và chạy lại tạo version mới, bỏ phê duyệt cũ.
- Deploy Dagster: mô phỏng trạng thái và đường dẫn artifact. Không ghi code location, không gọi Dagster hoặc GitHub.
- Hai màn chặn: xung đột định nghĩa khách hàng và vượt ngân sách; chính sách ba tab YAML chỉ đọc; trợ lý giải thích theo ngữ cảnh.

## Ranh giới prototype

Dữ liệu, số đo, hash, code, kiểm tra và phê duyệt là mô phỏng. UI lưu run trong localStorage (`vsf-ui-runs-v2`), không phải cơ chế phân quyền hay kho bằng chứng thật. Các hành động steward / nâng trần chỉ hiện thông báo, chưa gửi thông tin ra ngoài. Không có LLM, FastAPI/SSE, dbt, dlt, BigQuery hoặc Dagster runtime được kết nối ở phiên bản này. Code diff chỉ để minh họa UI, không dùng cho production. Fixture có bằng chứng chỉ áp dụng cho yêu cầu doanh thu theo ngày từ bảng Sales/orders; yêu cầu khác dừng ở `NEEDS_HUMAN` chờ fixture và backend thật.

Tên phase và SSE đã thống nhất P0–P17 theo SPEC mới; UI gộp thành sáu nhóm. Các số chưa đo hiện dấu gạch ngang. Chi phí DuckDB minh họa theo `usd_per_tb` và gắn nhãn “ước tính”. Monaco tải runtime qua CDN mặc định của `@monaco-editor/react`, cần kết nối mạng lần đầu; font được đóng gói cục bộ.

Frontend theo API App Router của [Next.js](https://nextjs.org/docs/app/getting-started/installation) và [Monaco React](https://github.com/suren-atoyan/monaco-react).
