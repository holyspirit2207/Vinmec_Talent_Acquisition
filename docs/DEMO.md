# Demo tuyển dụng Vinmec bằng dữ liệu giả

Gói này là **DỮ LIỆU GIẢ / SYNTHETIC**, không chứa hồ sơ thật. Ứng dụng hiện **NO AUTHENTICATION**: chỉ chạy trên `127.0.0.1`, không đổi sang `0.0.0.0`, không đưa lên Hosting và chỉ chia sẻ màn hình khi trình diễn.

## 1. Tạo gói demo (2 phút)

Từ thư mục repository, chạy đúng lệnh sau; thư mục đầu ra bắt buộc nằm ngoài repository:

```bash
cd backend && python3 -m app.demo_data.generator --form-demo --out /tmp/vinmec-form-demo
```

Gói có Excel form thật về cấu trúc, thư mục `UV-00001`…`UV-00005`, một thư mục không khớp và `completeness_rules.json`. Tên, email `example.invalid`, điện thoại `0000-` và nội dung `GIA-` đều là giả.

## 2. Khởi động (1 phút)

Linux/macOS: `bash scripts/start.sh`. Windows PowerShell: `scripts/start.ps1` (dùng `py -3` nếu máy không nhận lệnh Python). Mở `http://127.0.0.1:8765/ui`.

## 3. Kịch bản trình diễn (10 phút)

1. **0:00–2:00 — Tải dữ liệu.** Trong upload box, tải `GIA-he-thong-ung-tuyen-online-Vinmec.xlsx`, rồi chọn toàn bộ PDF/DOCX trong các thư mục con. Chỉ ra một tệp ở `GIA-KHONG-KHOP` trong danh sách chưa khớp.
2. **2:00–4:00 — Danh sách.** Mở danh sách ứng viên, thử tìm kiếm và quick filters “Đủ hồ sơ/Cần bổ sung”; giải thích counts, `x/y giấy tờ` và cột “Cần làm”.
3. **4:00–7:00 — Chi tiết.** Mở lần lượt ứng viên đủ/thiếu/khác kinh nghiệm. Chỉ ra checklist, facts/experience, attachment viewer và nút prev/next.
4. **7:00–9:00 — Quy tắc.** Mở quy tắc vị trí, nhập nội dung từ `/tmp/vinmec-form-demo/completeness_rules.json`; đối chiếu hai vị trí và alias “Y tá” → “Điều dưỡng”.
5. **9:00–10:00 — Xuất.** Tạo export, theo dõi trạng thái `partial`, `failed`, `retry` nếu xuất hiện, rồi bấm **Tải ZIP**.

## 4. Cái gì là thật, cái gì là giả

Luồng upload, nhận dạng form, ghép attachment, quy tắc, checklist, tính kinh nghiệm, danh sách/chi tiết và export là chức năng thật đang chạy cục bộ. Dữ liệu ứng viên, tài liệu và kết quả đánh giá trong gói là synthetic. `UI_REAL_DATA_ENABLED`, `SOURCE_XLSX_PATH` và `ATTACHMENTS_DIR` thuộc luồng vận hành khác, không cần đặt cho demo này.

## 5. Chưa được xây dựng

- Kết nối/đồng bộ Smartsheet chưa có trong màn hình demo.
- AI summary và CV reading tự động chưa có; attachment viewer chỉ hiển thị/tải tài liệu.
- Login/auth và Hosting không thuộc prototype cục bộ này.
