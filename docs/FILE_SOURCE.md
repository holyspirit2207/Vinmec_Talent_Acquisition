# Local XLSX file source

`FileSource` lets the existing exporter read a local XLSX export and attachments without a
Smartsheet token or network access. The first worksheet column is the candidate code. Put files
under `ATTACHMENTS_DIR/<sanitized candidate code>/<files>`; sanitization follows the exporter's
existing Windows-safe naming rules.

Construct `FileSource(XLSX_PATH, ATTACHMENTS_DIR)`, call `fetch_snapshot(sheet_id)`, and pass the
same source plus `source.transport` to `ExportService`. Download tickets always use
`https://local-attachments.invalid/`, and their URL is redacted by the frozen contract.

Rows without a candidate code are placeholders and do not request attachments. IDs are stable
SHA-256 identifiers derived from synthetic source data and relative attachment names. Attachment
versions are SHA-256 content digests. The local transport serves only the snapshot's indexed files,
re-resolves paths under `ATTACHMENTS_DIR`, and does not open sockets.

Tests and committed examples must use only synthetic data created under pytest's `tmp_path`.
Do not commit real XLSX exports, attachments, candidate names, paths, logs, or generated ZIPs.

## Kho tải lên riêng theo phiên

Khi `UI_REAL_DATA_ENABLED=1`, sáu route `/api/uploads` chỉ nhận yêu cầu loopback. Mỗi phiên
dùng thư mục riêng dưới `DATA_DIR/uploads`; tên tệp trên đĩa luôn do máy chủ tạo. `DATA_DIR`
phải nằm ngoài repository. Chỉ `.xlsx` được nhận làm bảng tính; tệp đính kèm chỉ gồm `.pdf`
và `.docx`, với kiểm tra magic/container và giới hạn kích thước trước khi đọc dữ liệu.

Tên hiển thị đã làm sạch chỉ xuất hiện trong metadata và header tải xuống. Danh sách ứng viên
dùng cột đầu tiên của workbook và quy ước thư mục ứng viên hiện có. DELETE, quét TTL 60 phút,
và khởi động ứng dụng đều xóa phiên; không có dữ liệu tải lên nào được đưa vào export job.

### Ma trận bảo mật

| Quy tắc | Kiểm thử |
| --- | --- |
| ID/path do máy chủ tạo, traversal và cách ly chéo phiên | `test_m3_upload_filename_traversal_sanitised`, `test_m3_upload_invalid_ids_404`, `test_m3_upload_cross_session_denied` |
| Stream byte/count/session cap và xóa tệp dở | `test_m3_upload_per_file_size_limit`, `test_m3_upload_count_limits`, `test_m3_upload_session_total_limit` |
| Allow-list, magic OOXML/PDF và zip cap | `test_m3_upload_rejects_disallowed_extensions`, `test_m3_upload_ignores_client_mime_checks_magic` |
| Header an toàn và PDF-only preview | `test_m3_upload_download_headers`, `test_m3_upload_preview_pdf_only` |
| Loopback, Origin, gate và repository guard | `test_m3_upload_loopback_and_real_data_gate`, `test_m3_upload_refuses_data_dir_in_repo`, `test_m3_upload_rejects_cross_origin_and_simple_content_types` |
| DELETE, TTL và startup purge | `test_m3_upload_delete_session`, `test_m3_upload_ttl_and_startup_purge` |

Các thao tác đồng thời dùng reservation metadata nguyên tử và khóa stdlib theo root/phiên. Trên
POSIX, mở tệp và xóa phiên đi qua dir-fd với `O_NOFOLLOW`; symlink ở phiên hoặc mọi cấp con bị
từ chối, nên một ID hợp lệ không thể chuyển hướng sang phiên khác. Lỗi dọn dẹp chỉ ghi mã nhóm
không nhạy cảm, không ghi tên tệp, đường dẫn hay nội dung.
