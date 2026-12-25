# Staging: bản thử của toàn bộ web app

Staging là một bản sao chạy trên máy lập trình viên để thử thay đổi trước khi lên production.
Nó dùng database rỗng và tài khoản giả, không dùng dữ liệu sinh viên thật.

| Thành phần | Staging | Vì sao không đụng bản khác |
|---|---|---|
| Compose project | `se_staging` | khác `se_project`, `se_hus` |
| Container | `se_staging_db`, `se_staging_app` | tên riêng |
| Image | `se-project-app:staging` | không ghi đè `:latest` / `:rollback` |
| Volume database | `se_staging_pgdata` | database riêng hoàn toàn |
| Mạng | `se_staging_net` | |
| Cổng | `127.0.0.1:8100` (chỉ app) | database không mở cổng ra máy |
| Email | không gửi | `EMAIL_BACKEND=fake` |
| AI | tắt | chỉ bật khi có key riêng cho staging |
| Cổng đào tạo VNU | bị chặn | tên miền trỏ về chính container |

## Cách chạy

Cần: Docker Desktop đang chạy và Python 3.11. Chạy các lệnh ở thư mục gốc của repo, đang ở
nhánh muốn thử.

```powershell
python -m tools.staging init
```

```powershell
python -m tools.staging up
```

```powershell
python -m tools.staging seed
```

- `init` tạo `.env.staging` (Git bỏ qua) với mật khẩu ngẫu nhiên. Nếu file đã có thì giữ nguyên.
- `up` build image, chạy migration, nạp bốn catalog, khởi động app rồi kiểm tra
  `/health` và `/ready/details`. Lần build đầu lâu vì phải tải Chrome.
- `seed` tạo tài khoản quản trị giả `admin@sohoctap.test`. Mật khẩu tạm nằm trong
  `backups/staging/accounts.private.txt`; lần đăng nhập đầu phải đổi mật khẩu.
  Công cụ seed cũng tạo `student@sohoctap.test`, nhưng tài khoản này **không đăng nhập được**
  vì sinh viên chỉ đăng nhập qua VNU.

Mở <http://localhost:8100>. Dùng đúng `localhost`, không dùng `127.0.0.1`: app chỉ chấp nhận
origin này, và cookie của staging không lẫn với bản dev chạy ở `127.0.0.1:8000`.

### Vào vai sinh viên

```powershell
python -m tools.staging student
```

Lệnh này tạo sinh viên giả `staging-student-01` (không có bảng điểm) và ghi giá trị phiên vào
`backups/staging/student-session.private.txt`. Trong trình duyệt, mở DevTools ở
<http://localhost:8100> → Application → Cookies, thêm cookie tên `study_app_session` với giá trị đó,
path `/`, rồi tải lại trang. Phiên hết hạn sau 2 giờ không dùng (tối đa 12 giờ); chạy lại lệnh để
lấy phiên mới. Nên dùng cửa sổ riêng để không ghi đè phiên quản trị.

### Kiểm tra và dừng

```powershell
python -m tools.staging check
```

```powershell
python -m tools.staging stop
```

`stop` chỉ dừng container staging, dữ liệu vẫn còn. Muốn xóa sạch database staging để làm lại từ
đầu (không khôi phục được), tự chạy lệnh sau và kiểm tra đúng file staging:

```powershell
docker compose -f docker-compose.staging.yml --env-file .env.staging down -v
```

Xem log: `docker logs se_staging_app`.

### Bật AI (tùy chọn)

Tạo một key **chỉ dùng cho staging**, rồi sửa trong `.env.staging`:

```text
STAGING_AI_ENABLED=true
STAGING_GEMINI_API_KEY=<key staging>
```

Chạy `python -m tools.staging index` để tạo chỉ mục vector (tốn quota của key), sau đó chạy lại
`python -m tools.staging up`. Không dùng key của production: hai bên sẽ tranh quota.

## Script tự từ chối khi nào

Trước mọi lệnh (trừ `init`), script dừng nếu:

- thiếu `.env.staging`, hoặc file có biến không bắt đầu bằng `STAGING_` (dấu hiệu chép nhầm `.env`);
- Docker context hoặc `DOCKER_HOST` trỏ tới máy khác;
- cấu hình compose sau khi render không trỏ đúng database, volume, mạng và container staging;
- cổng là 80, 443, 5432, 5433 hoặc 8000.

Gọi `docker compose` trực tiếp thì không có các bước kiểm tra này.

## Checklist thử trước khi lên production

Chạy `up` trên nhánh sắp deploy. Nếu thay đổi có migration, giữ volume cũ (đã chạy bản `main`
trước đó) để migration chạy trên dữ liệu có sẵn, giống production.

- [ ] `up` chạy hết: build, migration, nạp catalog, `/ready/details` trả `ready=True`.
- [ ] Trang chủ tải đủ giao diện; Console của trình duyệt không có lỗi.
- [ ] Quản trị: đăng nhập, đổi mật khẩu tạm, đăng xuất, đăng nhập lại.
- [ ] Quản trị: sai mật khẩu nhiều lần thì bị chặn; audit log ghi lại sự kiện đăng nhập.
- [ ] Quản trị: mở từng trang của bảng điều khiển; bật 2FA nếu thay đổi đụng tới đăng nhập.
- [ ] Sinh viên (phiên giả): mở hồ sơ, chọn chương trình, xem gợi ý môn học.
- [ ] Sinh viên: hỏi vài câu ở Tra cứu HUS, xem nguồn trích dẫn, xem và xóa lịch sử.
- [ ] Sinh viên không mở được trang quản trị.
- [ ] Phần vừa sửa: thử cả trường hợp đúng và trường hợp sai.
- [ ] `python -m tools.staging stop` rồi `up` lại: dữ liệu còn, app sẵn sàng.
- [ ] `docker logs se_staging_app` không có traceback mới.

## Staging không chứng minh được gì

- **Đăng nhập VNU thật** và đồng bộ bảng điểm: bị chặn có chủ ý. Lỗi từ cổng đào tạo, captcha,
  timeout, thay đổi giao diện VNU đều không lộ ra ở đây.
- **Gửi email** (SMTP, cảnh báo đăng nhập quản trị).
- **HTTPS, Caddy, tên miền, Cloudflare, Turnstile, cookie `Secure`**, và cấu hình
  `APP_ENV=production` (staging dùng `local`, nên `/docs` mở và các kiểm tra production không chạy).
- **Dữ liệu thật**: migration chạy được trên database gần rỗng chưa chắc chạy được trên
  dữ liệu production; thời gian migration cũng khác.
- **Tải, bộ nhớ, ổ đĩa** của VM thật, và việc nhiều người dùng cùng lúc.
- **Rollback** của workflow deploy.
- **AI**: khi tắt, không thử được chất lượng câu trả lời; khi bật bằng key khác, quota khác.

## Nếu sau này đặt staging lên server

Hiện chưa có workflow deploy staging. Những việc cần làm:

1. **Chọn máy.** Nên dùng VM nhỏ riêng. Đặt chung VM production có rủi ro bộ nhớ: thêm một
   PostgreSQL, một app (kèm Chrome, `shm_size` 512 MB) và lúc build image còn ngốn thêm RAM, CPU,
   ổ đĩa. Khi hết RAM, Linux có thể giết container của production. Repo không ghi dung lượng RAM
   của VM, nên phải đo trước (`free -h`, `docker stats`), đặt `mem_limit` cho staging và không
   build trên VM đó.
2. **Truy cập.** Cách đơn giản và không phải sửa gì: giữ cổng loopback và dùng SSH tunnel
   `ssh -L 8100:127.0.0.1:8100 <user>@<server>`, rồi mở `http://localhost:8100`.
3. **Nếu cần tên miền công khai:** cần HTTPS qua reverse proxy, đổi `PUBLIC_BASE_URL` và
   `AUTH_ALLOWED_ORIGINS` (đang cố định `localhost`), chặn người ngoài (IP hoặc mật khẩu ở proxy)
   và chặn `/docs`, `/ready/details`. Caddy của production đang giữ cổng 80/443, nên thêm tên miền
   con trên cùng VM sẽ phải sửa cấu hình production.
4. **Bí mật và dữ liệu:** tạo `.env.staging` mới trên server; không chép `.env`, `.env.auth` hay
   bản sao database production.
