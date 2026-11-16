# Demo tuyển dụng Vinmec bằng dữ liệu giả

Gói này là **DỮ LIỆU GIẢ / SYNTHETIC**, không chứa hồ sơ thật. Ứng dụng hiện **NO AUTHENTICATION**: chỉ chạy trên `127.0.0.1`, không đổi sang `0.0.0.0`, không đưa lên Hosting và chỉ chia sẻ màn hình khi trình diễn.

## 1. Tạo gói demo (2 phút)

Từ thư mục repository, chạy đúng lệnh sau; thư mục đầu ra bắt buộc nằm ngoài repository:

```bash
cd backend && python3 -m app.demo_data.generator --form-demo --out /tmp/vinmec-form-demo
```

Gói có Excel form thật về cấu trúc, thư mục `UV-00001`…`UV-00005`, một thư mục không khớp và `completeness_rules.json`. Tên, email `example.invalid`, điện thoại `0000-` và nội dung `GIA-` đều là giả.

AI đọc toàn bộ câu trả lời trong biểu mẫu (loại trừ liên hệ, định danh, thu nhập và giới tính) cùng CV, và chỉ gửi dữ liệu giả đã ký; tạo dữ liệu đã ký bằng generator với `DATA_DIR`, ví dụ gọi `generate_signed("/tmp/vinmec-signed", DATA_DIR)` từ `app.demo_data.generator`.

## 2. Khởi động (1 phút)

Từ thư mục gốc repository, Linux/macOS chạy đúng lệnh sau. `DATA_DIR` nằm ngoài repository và chế độ upload được bật. Thư mục `DATA_DIR` phải là thư mục chỉ người dùng hiện tại có quyền truy cập (Linux/macOS: `chmod 700`), nếu không AI sẽ báo `config_invalid`:

```bash
APP_HOST=127.0.0.1 APP_PORT=8765 DATA_DIR=/tmp/vinmec-demo-data UI_REAL_DATA_ENABLED=1 bash scripts/start.sh
```

Windows PowerShell dùng `scripts/start.ps1` và chạy:

```powershell
$env:APP_HOST="127.0.0.1"; $env:APP_PORT="8765"; $env:DATA_DIR="$env:TEMP\vinmec-demo-data"; $env:UI_REAL_DATA_ENABLED="1"; .\scripts\start.ps1
```

Script PowerShell tự dùng `py -3` khi có. Mở đúng URL `http://127.0.0.1:8765/ui`.

## 3. Kịch bản trình diễn (10 phút)

1. **0:00–2:00 — Tải dữ liệu.** Trong upload box, tải `GIA-he-thong-ung-tuyen-online-Vinmec.xlsx`. Với tài liệu, dùng đúng điều khiển **Tải thư mục** và chọn cả thư mục `/tmp/vinmec-form-demo`, hoặc tải riêng từng thư mục `UV-0000N`, để trình duyệt giữ tên thư mục ứng viên. Không chọn rời toàn bộ PDF/DOCX vì sẽ mất đường dẫn dùng để ghép hồ sơ. Thư mục `GIA-KHONG-KHOP` là trường hợp cố ý không khớp.
2. **2:00–4:00 — Danh sách.** Mở danh sách ứng viên, thử tìm kiếm và quick filters “Đủ hồ sơ/Cần bổ sung”; giải thích counts, `x/y giấy tờ`, cột “Cần làm” và “% đáp ứng”. Chọn “% cao → thấp”, rồi lọc “≥ 80%”; đây chỉ là đối chiếu tiêu chí cơ bản, không phải quyết định tuyển dụng.
3. **4:00–7:00 — Chi tiết.** Mở UV-00004 và UV-00007 trong bộ synthetic đầy đủ để đọc tiêu chí ✕ cùng lý do (2 năm so với yêu cầu 3 năm; thiếu CV). Chỉ ra “Tiêu chí cơ bản”, checklist hồ sơ, facts/experience, attachment viewer và nút prev/next.
4. **7:00–9:00 — Quy tắc.** Mở quy tắc vị trí và nhập nội dung tương ứng từ `/tmp/vinmec-form-demo/completeness_rules.json`. Chọn Điều dưỡng, đổi trọng số tiêu chí thành 50/30/20 để thấy `Tổng: 100% / 100%`, lưu rồi tải lại để xác nhận dữ liệu được giữ. Thử 50/30/30 để thấy nút Lưu bị khóa. Màn hình hiện liệt kê biến thể alias `Y tá` thành một hàng vị trí riêng; quan hệ `Y tá` → `Điều dưỡng` nằm trong tệp JSON và được áp dụng khi tính hồ sơ. Trong `DEMO_MODE`, quy tắc chỉ để xem: các trường bị vô hiệu hóa và không có thao tác lưu.
5. **9:00–10:00 — Xuất.** Tạo export, theo dõi trạng thái `partial`, `failed`, `retry` nếu xuất hiện, rồi bấm **Tải ZIP**. Export hiện chạy nguồn demo tích hợp riêng, không xuất năm ứng viên vừa upload; vì vậy số đếm export có thể bằng 0.

## 4. Cái gì là thật, cái gì là giả

Luồng upload, nhận dạng form, ghép attachment trong danh sách/chi tiết, quy tắc, checklist, tính kinh nghiệm và export là chức năng thật đang chạy cục bộ. Dữ liệu ứng viên, tài liệu và kết quả đánh giá trong gói là synthetic. Panel tóm tắt upload cũ không còn cảnh báo sai rằng tệp đã khớp vẫn chưa khớp. Export dùng nguồn demo tích hợp riêng như mô tả ở trên. `UI_REAL_DATA_ENABLED=1` và `DATA_DIR` ngoài repository là bắt buộc cho walkthrough upload; `SOURCE_XLSX_PATH` và `ATTACHMENTS_DIR` chỉ dành cho nguồn tệp cấu hình khác. AI summary và CV reading hoạt động trong panel AI cho gói synthetic đã ký; attachment viewer vẫn cho phép xem tài liệu nguồn.

Trong hộp tải lên, chọn bảng XLSX rồi dùng **Thêm thư mục** nhiều lần để thêm các thư mục hồ sơ. PDF/DOCX được xếp hàng; PNG, JSON và các tệp khác được bỏ qua và số lượng bỏ qua hiện ngay trước khi tải. Có thể xoá từng thư mục hoặc dùng **Xoá lựa chọn**. Mỗi lần tải hỗ trợ tối đa 500 tệp đính kèm, mỗi tệp tối đa 10 MB.

Sau khi tải, mục **Tệp chưa khớp ứng viên** chỉ hiện tệp chưa có chủ sở hữu. Chọn ứng viên (ví dụ `UV-00002 · Ứng Viên 2`) và bấm **Gán**; tệp sẽ xuất hiện trong tài liệu/checklist của ứng viên. Trong chi tiết ứng viên, tệp đó có nhãn **Gán thủ công** và nút **Bỏ gán** để đưa tệp trở lại danh sách chưa khớp.

## 5. Chưa được xây dựng

- Kết nối/đồng bộ Smartsheet chưa có trong màn hình demo.
- Login/auth và Hosting không thuộc prototype cục bộ này.

# AI fit estimate (synthetic only)

Open synthetic candidate `UV-00003`, create the redacted preview, tick both confirmations, and analyze.
The AI panel shows evidence coverage, per-criterion enum ratings and verified quotes, plus Điểm mạnh,
Còn thiếu, and Cần xác minh notes. Return to the list and sort by **AI ước tính**. A result below
60% evidence coverage shows **Chưa đủ dữ liệu** without a percentage. The estimate is advisory and
exists only for the upload session.
