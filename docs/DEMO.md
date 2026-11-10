# Demo tổng hợp trong 3 phút

## Tạo bộ hồ sơ ứng viên giả

Từ thư mục `backend`, tạo workbook, CV PDF/DOCX và `manifest.json` vào một thư mục
**nằm ngoài repository** (lệnh sẽ từ chối đường dẫn bên trong repository):

```bash
python3 -m app.demo_data.generator --out /tmp/vinmec-synthetic-demo --seed 2207
```

Toàn bộ nội dung là **DỮ LIỆU GIẢ / SYNTHETIC**: email chỉ dùng
`@example.invalid`, điện thoại dùng mẫu `0000-000-xxx`, và tên tệp bắt đầu bằng
`GIA-`. Có thể mở workbook `GIA-danh-sach-ung-vien.xlsx`; các thư mục `GIA-xxx`
chứa CV khớp theo mã ứng viên. `manifest.json` liệt kê ánh xạ và các biến thể cố ý
lộn xộn, gồm PDF hỏng `synthetic-corrupt`; không dùng tệp đó như một PDF hợp lệ.

> **CẢNH BÁO — NO AUTHENTICATION. Chỉ chạy trên loopback `127.0.0.1`; không đổi sang `0.0.0.0`, không đưa lên LAN/Internet.**
>
> **SYNTHETIC:** kịch bản dưới đây chỉ dùng hồ sơ giả. Khi chia sẻ màn hình, hãy tắt thông báo, đóng cửa sổ/tệp thật và chỉ chia sẻ tab demo.

## Khởi động bằng một lệnh

Từ thư mục gốc của repository:

```bash
APP_HOST=127.0.0.1 APP_PORT=8765 bash scripts/start.sh
```

Windows PowerShell:

```powershell
$env:APP_HOST="127.0.0.1"; $env:APP_PORT="8765"; powershell -ExecutionPolicy Bypass -File scripts/start.ps1
```

`scripts/start.ps1` tự chọn Python Launcher bằng `py -3` (hoặc `python` nếu launcher không có). Cả hai lệnh đều khởi động server tại `127.0.0.1:8765`. Mở http://127.0.0.1:8765/ui và giữ terminal chạy trong lúc demo.

## Lời dẫn 3 phút — dữ liệu SYNTHETIC

**0:00–0:30 — Giới thiệu.** Nhắc lại màn hình này **NO AUTHENTICATION**, chỉ dành cho máy cá nhân qua loopback. Chọn nguồn demo tổng hợp; các mã như `DEMO-001` là giả, không phải ứng viên thật.

**0:30–1:20 — Run.** Bấm **Chạy xuất hồ sơ**. Trạng thái chuyển từ đang chạy sang kết quả có tổng số ứng viên và các nhóm hoàn tất, `partial` và `failed`. Giải thích rằng lỗi giả được cài trong nguồn demo để thể hiện cách hệ thống giữ lại phần đã thành công.

**1:20–2:10 — Partial/failed và retry.** Mở danh sách kết quả, chỉ vào các dòng giả `DEMO-004` (`partial`) và `DEMO-005` (`failed`), rồi bấm **Thử lại lỗi**. Chờ kết quả cập nhật; lượt thử lại tổng hợp sẽ hoàn tất các dòng lỗi.

**2:10–2:40 — Download.** Bấm **Tải ZIP**, lưu tệp demo và nói rõ gói tải xuống được tạo từ dữ liệu tổng hợp. Không mở hoặc trình chiếu bất kỳ thư mục hồ sơ thật nào.

**2:40–3:00 — Giới hạn.** Tóm tắt phần thật/giả và các phần chưa xây dựng bên dưới. Dừng server bằng `Ctrl+C` sau khi trình bày.

## Phần nào thật, phần nào mô phỏng?

- **Thật:** UI cục bộ, vòng đời job, thống kê trạng thái, retry, tạo và tải ZIP.
- **Mô phỏng:** nguồn demo, hồ sơ, tệp đính kèm và lỗi ở lượt đầu đều là SYNTHETIC; không gọi Smartsheet hay dịch vụ AI.

## Tùy chọn dữ liệu thật — chỉ bật chủ động

Chế độ này tắt mặc định. Tạo `.env` cục bộ (không commit), dùng đường dẫn giả làm mẫu:

```dotenv
UI_REAL_DATA_ENABLED=1
SOURCE_XLSX_PATH=/fake/demo/input.xlsx
ATTACHMENTS_DIR=/fake/demo/attachments
```

Nạp `.env` vào môi trường trước khi chạy launcher. Ví dụ trên chỉ là đường dẫn giả; tài liệu và demo này không chứa hàng, tên, mã hay đường dẫn thật. Khi được bật, UI chỉ cho chọn nguồn XLSX/thư mục đã cấu hình phía server: hiện **không có upload box, attachment viewer, hoặc CV reading**. Không dùng chế độ thật khi chia sẻ màn hình.

## Chưa được xây dựng

- CV reading/OCR và attachment viewer.
- AI hoặc phân tích bằng mô hình.
- Login/auth hoặc phân quyền — ứng dụng vẫn **NO AUTHENTICATION**.
- Hosting, truy cập LAN/Internet hoặc TLS.
- Upload box; dữ liệu thật chỉ đến từ cấu hình phía server.
