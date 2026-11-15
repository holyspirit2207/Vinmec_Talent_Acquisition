# Bản demo được lưu trữ trên Vercel

Bản demo chỉ dùng bộ dữ liệu giả đã commit. Người xem không thể tải lên, xóa,
kết nối Smartsheet, sửa quy định hay xuất hồ sơ. Việc tạo dự án và triển khai do
operator thực hiện sau khi thay đổi được duyệt; repository này không tự triển khai.

## Biến môi trường

Đặt các biến sau trong Vercel bằng giá trị riêng, không dùng giá trị mẫu trong tài
liệu:

- `DEMO_MODE=1`
- `DEMO_PASSWORD=<mat-khau-chung-it-nhat-8-ky-tu>`
- `DEMO_SECRET=<chuoi-ngau-nhien-it-nhat-32-ky-tu>`
- `AI_ENABLED=1`
- `AI_BASE_URL=<https://cong-ai.example.invalid/v1>`
- `AI_MODEL=<ten-mo-hinh>`
- `AI_ALLOWED_HOSTS=<cong-ai.example.invalid>`
- `AI_API_KEY=<khoa-api>`
- Tùy chọn: `AI_MONTHLY_TOKEN_CAP=50000`

Không đặt dữ liệu thật hoặc bí mật trong Git. `DEMO_SECRET` được dùng để tạo cookie
và ký lại bộ dữ liệu giả khi mỗi instance khởi động.

## Chạy thử cục bộ

```sh
DEMO_MODE=1 DEMO_PASSWORD='<mat-khau-8-ky-tu>' \
DEMO_SECRET='<chuoi-ngau-nhien-32-ky-tu>' \
uvicorn api.index:app --port 8890
```

Mở `http://127.0.0.1:8890/ui`, đăng nhập, rồi xem 21 ứng viên giả, tài liệu, độ
đầy đủ hồ sơ và phần xem trước AI.

## Giới hạn đã biết

- Ngân sách AI được tính riêng trên từng instance. Nhiều instance có thể làm chi
  phí thực vượt mức 50.000 token dù mỗi instance vẫn tuân thủ giới hạn.
- `/tmp` của Vercel không chia sẻ và mất khi cold start. Mỗi cold start dựng lại
  cùng một phiên demo nên người xem không thấy mất trạng thái cần thiết.
- Giới hạn request của Vercel không ảnh hưởng vì bản demo chặn tải tệp từ khách.
- Vercel Hobby dành cho mục đích cá nhân, phi thương mại; operator phải tự xác
  nhận điều kiện gói trước khi triển khai.
