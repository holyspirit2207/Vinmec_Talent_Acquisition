# Bộ dữ liệu ứng viên GIẢ / SYNTHETIC (định dạng giống biểu mẫu thật)

34 cột đúng thứ tự biểu mẫu Smartsheet thật; ngày dạng MM/DD/YY; khối 'Khối Y tế (...)' / 'Khối Phi Y tế (...)'.
Mọi tên, số giấy tờ, email (example.invalid), số điện thoại đều là bịa.

| Dòng | Mã | Họ tên | Vị trí | Năm KN (form) | Tài liệu | Kịch bản |
|---|---|---|---|---|---|---|
| 1 | UV-00001 | Vũ Hữu Khoa | Bác sĩ cấp cứu | 7 | CV.pdf, Bang cap.pdf, Chung chi hanh nghe.pdf | Hồ sơ đầy đủ, CV khớp biểu mẫu (trường hợp chuẩn). |
| 2 | UV-00002 | Trần Minh Nam | Bác sĩ nhi khoa | 2 | CV.pdf, Bang cap.pdf, Chung chi hanh nghe.pdf |  |
| 3 | UV-00003 | Phạm Thị Tú | Bác sĩ cấp cứu | 8 | CV.pdf, Bang cap.pdf, Chung chi hanh nghe.pdf | Biểu mẫu khai 8 năm kinh nghiệm nhưng CV chỉ thể hiện ~4 năm (lệch CV vs biểu mẫu). |
| 4 | UV-00004 | Đặng Minh Linh | Bác sĩ nội khoa | 2 | CV.pdf, Bang cap.pdf, Chung chi hanh nghe.pdf | Bác sĩ 2 năm kinh nghiệm, dưới mức tối thiểu 3 năm. |
| 5 | UV-00005 | Lê Thu Hà | Điều dưỡng khoa Nhi | 2 | CV.pdf, Bang cap.pdf | Điều dưỡng 'Tôi đang làm CCHN', chưa có giấy phép. |
| 6 | UV-00006 | Bùi Đức Dũng | Hộ sinh khoa Sản | 0 | CV.pdf, Bang cap.pdf | Mới tốt nghiệp: 'Chưa có kinh nghiệm', chưa có CCHN. |
| 7 | UV-00007 | Phan Thu Linh | Điều dưỡng khoa Nhi | 9 | Bang cap.pdf, Chung chi hanh nghe.pdf | Không có CV, chỉ có bằng cấp. |
| 8 | UV-00008 | Vũ Phương Tú | Điều dưỡng hồi sức | 1 | CV.pdf, Bang cap.pdf, Chung chi hanh nghe.pdf |  |
| 9 | UV-00009 | Bùi Thu Mai | Điều dưỡng khoa Nhi | 7 | CV.pdf, Bang cap.pdf, Chung chi hanh nghe.pdf | Không đồng ý bảo vệ dữ liệu cá nhân (FALSE). |
| 10 | UV-00010 | Phạm Thị Thảo | KTV khoa Xét Nghiệm | 9 | CV.pdf, Bang cap.pdf, Chung chi hanh nghe.pdf | Ô CCCD bị nhập nhầm số điện thoại (dữ liệu bẩn như thật). |
| 11 | UV-00011 | Đặng Quang Hùng | KTV khoa Xét Nghiệm | 3 | CV.docx, Bang cap.pdf, Chung chi hanh nghe.pdf | CV dạng DOCX thay vì PDF. |
| 12 | UV-00012 | Đỗ Thị Thanh Linh | Dược sĩ cấp phát thuốc | 4 | CV.pdf, Bang cap.pdf, Chung chi hanh nghe.pdf |  |
| 13 | UV-00013 | Phan Văn Tuấn | Dược sĩ cấp phát thuốc | 2 | — | Không có thư mục tài liệu nào. |
| 14 | UV-00014 | Trần Minh Nam | Nhân viên Nhân sự phòng Hành chính Đào tạo | 6 | CV.pdf, Bang cap.pdf | Nộp lại: trùng email và số điện thoại với dòng 2, khác vị trí. |
| 15 | UV-00015 | Vũ Minh Sơn | Kế toán công nợ | 3 | CV.pdf, Bang cap.pdf |  |
| 16 | UV-00016 | Đặng Thị Thanh Như | Kỹ sư hệ thống phòng CNTT | 6 | CV.pdf, Bang cap.pdf | Tên trong CV viết không dấu, khác cách viết trong biểu mẫu. |
| 17 | UV-00017 | Bùi Thị Yến Hà | Nhân viên Chăm sóc khách hàng | 2 | CV.pdf, Bang cap.pdf | Thu nhập hiện tại ghi 'Chưa', thu nhập dạng đầy đủ '8.000.000' ở dòng khác. |
| 18 | UV-00018 | Đỗ Đức Khoa | Nhân viên Nhân sự phòng Hành chính Đào tạo | 2 | CV.pdf, Bang cap.pdf |  |
| 19 | UV-00019 | Nguyễn Văn Phúc | Kế toán viên phòng Tài chính | 3 | CV.pdf, Bang cap.pdf |  |
| 20 | UV-00020 | Lê Thị Thanh Lan Anh | Nhân viên hỗ trợ IT | 5 | CV.pdf, Bang cap.pdf |  |
| 21 | UV-00021 | Ngô Ngọc Thảo | Nhân viên Chăm sóc khách hàng | 2 | CV.pdf, Bang cap.pdf |  |

Tải lên: bảng tính `GIA-ung-vien-Vinmec.xlsx`; thư mục hồ sơ: chọn `ho-so/`.
`ho-so/HO-SO-KHONG-KHOP/` cố ý không khớp ứng viên nào.
`completeness_rules.json`: quy tắc hồ sơ theo vị trí (khối Y tế).
