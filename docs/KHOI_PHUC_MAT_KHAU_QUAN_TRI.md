# Khôi phục mật khẩu quản trị viên

Dành cho chủ trang web. Sinh viên đăng nhập bằng tài khoản VNU nên không liên quan.

## 1. Quên mật khẩu, hộp thư vẫn dùng được

Điều kiện: tài khoản quản trị đang hoạt động và đã có email thật được xác thực. Nếu chưa chắc,
đặt email của bạn ngay bây giờ bằng lệnh `--email ... --email-only` ở mục 2.

1. Ở khung đăng nhập, bấm **Quên mật khẩu?**.
2. Nhập tên đăng nhập hoặc email quản trị.
3. Mở hộp thư, lấy mã 8 ký tự (dạng `ABCD-EFGH`).
4. Nhập mã và mật khẩu mới, rồi đăng nhập lại.

Trang web luôn trả lời giống nhau dù tài khoản có tồn tại hay không. Nếu không thấy thư:
xem mục thư rác, đợi ít nhất 1 phút rồi gửi lại (tối đa 5 mã mỗi giờ).

Không thấy nút **Quên mật khẩu?** nghĩa là máy chủ chưa được cấu hình gửi thư (mục 3).

## 2. Lệnh trên máy chủ (khi không dùng được email)

Cần đăng nhập được vào máy ảo (VM, tức máy chủ Azure đang chạy trang web) bằng SSH
(đăng nhập từ xa qua dòng lệnh). Lệnh chỉ có sau khi bản web chứa tính năng này đã được
triển khai.

Vào VM rồi chuẩn bị (mỗi lần đăng nhập SSH mới đều phải làm lại):

```bash
ssh <tên-user>@<địa-chỉ-VM>
cd ~/se-project
export SE_ENV_FILE="$HOME/se-project-config/.env"
export SE_AUTH_ENV_FILE="$HOME/se-project-config/.env.auth"
```

Hai dòng `export` chỉ cho Docker biết file cấu hình nằm ở đâu. Thiếu chúng, Docker báo
không tìm thấy file `.env` hoặc `.env.auth`.

Xem tài khoản quản trị, không thay đổi gì:

```bash
docker compose -f docker-compose.prod.yml exec app python -m database.tools.reset_admin_password --status
```

Cấp mật khẩu tạm:

```bash
docker compose -f docker-compose.prod.yml exec app python -m database.tools.reset_admin_password
```

Đặt email của bạn cho quản trị viên, **giữ nguyên mật khẩu**:

```bash
docker compose -f docker-compose.prod.yml exec app python -m database.tools.reset_admin_password --email <email-của-bạn> --email-only
```

Đặt email và cấp mật khẩu tạm cùng lúc: như lệnh trên nhưng bỏ `--email-only`.

Tùy chọn khác:

- `--account <tên hoặc email>`: chọn tài khoản khi có nhiều quản trị viên.
- `--activate`: mở lại tài khoản đang bị khóa.
- `--yes`: không hỏi xác nhận.

Lệnh sẽ cho biết tài khoản nào sắp thay đổi và hỏi lại. Gõ `yes` để làm, gõ gì khác là hủy.

Kết quả nghĩa là gì:

- **Mật khẩu tạm**: chỉ hiện một lần, không được lưu ở đâu. Đăng nhập ngay và đổi mật khẩu
  (hệ thống bắt buộc). Sau đó xóa màn hình bằng lệnh `clear`. Lỡ mất thì chạy lại lệnh.
- **Đăng xuất mọi thiết bị**: các phiên đăng nhập cũ hết hiệu lực.
- **Phải đổi mật khẩu: có** (khi xem `--status`): đang dùng mật khẩu tạm.
- **Gửi thư: CHƯA cấu hình**: làm mục 3.

Lệnh `exec` cần một terminal thật (cửa sổ dòng lệnh bạn đang gõ), nên **đừng thêm `-T`** và
đừng chuyển kết quả vào file. Nếu không, lệnh sẽ từ chối để mật khẩu không lọt vào log
(file nhật ký). Nếu gộp lệnh vào một dòng `ssh`, dùng `ssh -t`.

## 3. Bật gửi email thật bằng Gmail

1. Trong tài khoản Google dùng để gửi thư, bật **Xác minh 2 bước**.
2. Vào <https://myaccount.google.com/apppasswords>, tạo **Mật khẩu ứng dụng** (mật khẩu riêng
   16 ký tự cho phần mềm, không phải mật khẩu Gmail của bạn).
3. Trên VM, mở file cấu hình: `nano ~/se-project-config/.env.auth`. Sửa (hoặc thêm) các dòng
   sau, mỗi tên chỉ xuất hiện một lần, giữ nguyên các dòng khác:

```
EMAIL_BACKEND=smtp
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_SECURITY=starttls
SMTP_USERNAME=ten-cua-ban@gmail.com
SMTP_PASSWORD=<mật-khẩu-ứng-dụng-viết-liền-không-dấu-cách>
MAIL_FROM=So hoc tap <ten-cua-ban@gmail.com>
```

   Thay `ten-cua-ban@gmail.com` bằng địa chỉ của bạn. Ở dòng `MAIL_FROM` giữ nguyên hai dấu `<` `>`.

4. Khởi động lại phần ứng dụng để nhận cấu hình mới (web gián đoạn một lúc ngắn). Chạy trong
   `~/se-project`, sau hai dòng `export` ở mục 2:

```bash
docker compose -f docker-compose.prod.yml up -d --no-deps --force-recreate app
```

5. Chạy lại lệnh `--status`, rồi thử **Quên mật khẩu?** một lần để chắc chắn thư đến thật.
   `--status` chỉ kiểm tra đã khai báo máy chủ thư, không kiểm tra mật khẩu ứng dụng đúng hay sai.

Không commit (đưa vào Git), không gửi qua chat, không chụp màn hình mật khẩu ứng dụng.

## 4. Giữ an toàn

- Bảo vệ hộp thư quản trị (mật khẩu mạnh, xác minh 2 bước): ai đọc được thư thì đổi được
  mật khẩu quản trị.
- Giữ quyền vào VM (khóa SSH, tài khoản Azure). Đây là đường cứu cuối cùng.
- Mã trong thư sống 15 phút và chỉ dùng được một lần. Không đưa mã cho ai.
