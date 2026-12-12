# Hướng Dẫn Kiểm Thử Toàn Bộ Gói Cải Thiện Bảo Mật Tài Khoản (P0 / P1 / P2)

- **Ngày lập:** 2026-12-10
- **Nhánh làm việc:** `feat/account-security`
- **Tài liệu kế hoạch gốc:** `docs/KE_HOACH_CAI_THIEN_BAO_MAT_TAI_KHOAN_2026_12_09.md`
- **Alembic migration head hiện tại:** `hus_20261210_18` (`20261210_15` → `20261210_18`)

Tài liệu này hướng dẫn cách kiểm thử **tự động** và **thủ công** cho toàn bộ **9/9 hạng mục** (P0: VĐ4, VĐ3, VĐ2; P1: VĐ1, VĐ5, VĐ6-audit; P2: #7, #8, #9).

---

## 1. Chuẩn Bị Môi Trường Kiểm Thử

### 1.1. Cài đủ dependency phát triển & kiểm thử
Trên máy cài môi trường dev đầy đủ (Windows PowerShell):
```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt -c requirements-lock.txt
.\.venv\Scripts\python.exe -m pip check
```

### 1.2. Khởi tạo DB local & áp dụng migration PostgreSQL (khi test DB thật / giao diện)
`database.tools.migrate` đọc chuỗi kết nối `HUS_DATABASE_URL` từ biến môi trường shell, `.env`, hoặc `database/.env.docker`. Nếu chưa khởi tạo PostgreSQL local, hãy chọn **1 trong 2 cách**:

- **Cách A (Khuyến nghị — 1 lệnh tự dựng Docker PostgreSQL + ghi `.env` + chạy migration):**
  *(Nếu dùng cờ `--seed-admin`, tạo `.env.auth` cục bộ trước để cung cấp `AUTH_TOKEN_PEPPER` ≥ 32 ký tự — file này đã nằm trong `.gitignore`):*
  ```powershell
  if (-not (Test-Path .env.auth)) {
    $pepper = .\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"
    (Get-Content .env.auth.example -Raw).Replace("replace-with-a-generated-secret", $pepper) | Set-Content .env.auth -NoNewline
  }
  .\.venv\Scripts\python.exe -m database.tools.setup_local_db --sync-env --seed-admin
  .\.venv\Scripts\python.exe -m database.tools.migrate current
  ```
- **Cách B (Nếu bạn đã có sẵn PostgreSQL/Neon đang chạy):** đặt tạm `$env:HUS_DATABASE_URL` trong phiên PowerShell hiện tại rồi mới chạy migrate:
  ```powershell
  $env:HUS_DATABASE_URL = "postgresql://ai07:<MAT_KHAU>@127.0.0.1:5433/ai07?sslmode=disable"
  .\.venv\Scripts\python.exe -m database.tools.migrate upgrade
  .\.venv\Scripts\python.exe -m database.tools.migrate current
  ```
- **Kết quả kỳ vọng:** `hus_20261210_18 (head)`.

### 1.3. Các biến môi trường mới bổ sung trong `.env.auth` (tùy chọn)
| Biến môi trường | Mặc định | Ý nghĩa |
|---|---|---|
| `AUTH_TRUSTED_PROXIES` | `127.0.0.1/32,::1/128,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16` | Danh sách CIDR proxy tin cậy cho `CF-Connecting-IP` / `X-Forwarded-For` (production sau Cloudflare nên thêm CIDR Cloudflare edge) |
| `AUTH_TRUST_CF_CONNECTING_IP` | `true` | Có đọc `CF-Connecting-IP` khi request đi qua trusted proxy hay không |
| `AUTH_LOGIN_RATE_LIMIT` | `8` | Số lần `/auth/login` tối đa theo tài khoản / 15 phút (IP gấp 3 = `24`) |
| `AUTH_VNU_LOGIN_RATE_LIMIT` | `8` | Số lần `/auth/vnu` tối đa theo tài khoản / 15 phút (IP gấp 3 = `24`) |
| `AUTH_TOTP_ENCRYPTION_KEY` | *(rỗng → dẫn xuất từ `AUTH_TOKEN_PEPPER`)* | Khóa mã hóa AES-256-GCM riêng cho bí mật TOTP (`≥ 32` ký tự nếu đặt) |
| `AUTH_TOTP_ISSUER` | `So hoc tap HUS` | Tên dịch vụ hiển thị trong ứng dụng Authenticator |
| `AUTH_LOCKOUT_THRESHOLD` | `5` | Số lần đăng nhập sai liên tiếp để kích hoạt khóa tạm |
| `AUTH_LOCKOUT_SECONDS` | `900` | Thời gian khóa tạm (giây, mặc định `15 phút`) |
| `CLOUDFLARE_TURNSTILE_SITE_KEY` | *(rỗng — tắt offline)* | Site key Cloudflare Turnstile (phải đặt cùng `SECRET_KEY`) |
| `CLOUDFLARE_TURNSTILE_SECRET_KEY` | *(rỗng — tắt offline)* | Secret key Cloudflare Turnstile (phải đặt cùng `SITE_KEY`) |
| `AUTH_ADMIN_LOGIN_ALERTS` | `true` | Bật/tắt email cảnh báo khi Admin đăng nhập từ IP/thiết bị mới |

---

## 2. Chạy Bộ Kiểm Thử Tự Động (Nhanh & Đầy Đủ)

### 2.1. Kiểm tra cú pháp, Lint & Frontend JS (không cần DB)
```powershell
.\.venv\Scripts\python.exe -m ruff check .
node --check app/static/auth.js
```

### 2.2. Unit test & Contract test Offline (phủ toàn bộ 9/9 hạng mục, không cần DB)
```powershell
.\.venv\Scripts\python.exe -m pytest -q `
  tests/test_proxy_headers_and_cd_config.py `
  tests/test_static_module_versioning.py `
  tests/database/test_hus_revision_history.py
```
**Các bài test chính được chạy trong nhóm này:**
- **P0 — VĐ4:** `test_caddyfile_contract`, `test_index_returns_no_store_and_injects_importmap_before_module_scripts`
- **P0 — VĐ3:** `test_admin_password_strength_policy_vd3`
- **P0 — VĐ2:** `test_resolve_client_ip_and_throttle_trusted_proxy_vd2`, `test_auth_settings_validates_trusted_proxies_and_rate_limits`
- **P1 — VĐ1:** `test_admin_totp_rfc6238_vectors_encryption_backup_codes_and_qr_vd1` (5 vector chuẩn RFC 6238 Appendix B, chống replay, AES-256-GCM AAD, 10 backup codes, QR SVG)
- **P1 — VĐ5:** `test_lockout_backoff_schedule_and_turnstile_verification_vd5`
- **P1 — VĐ6:** `test_audit_event_sanitizers_and_ip_digest_vd6`
- **P2 #7:** `test_summarize_user_agent_for_session_devices_vd6`
- **P2 #8:** `test_admin_login_alert_email_builder_escapes_html_and_respects_fake_backend_vd6`
- **P2 #9:** `test_security_scan_workflow_contract`

### 2.3. Integration test trên PostgreSQL thật (`hus_postgres`)
Đặt `HUS_TEST_DATABASE_URL` trỏ tới DB PostgreSQL test tạm, sau đó chạy:
```powershell
.\.venv\Scripts\python.exe -m pytest -q -m hus_postgres `
  tests/integrations/test_system_auth.py `
  tests/integrations/test_vnu_signin.py `
  tests/api/test_beta_feedback.py `
  tests/database/test_hus_migration_runtime.py
```
**Các kịch bản end-to-end được xác minh tự động:**
- `test_admin_username_login_and_password_boundary` (VĐ3: chặn `< 12` ký tự & chứa username, chấp nhận mật khẩu mạnh 12 ký tự)
- `test_vnu_login_rate_limit_is_database_backed` (VĐ2: rate limit theo `AUTH_VNU_LOGIN_RATE_LIMIT`)
- `test_admin_totp_2fa_enrollment_login_replay_backup_codes_and_disable` (VĐ1: enroll QR → confirm → login 2 bước → chặn replay 30s → dùng backup code 1 lần → chặn dùng lại → regenerate → tắt 2FA)
- `test_login_lockout_auto_recovers_and_turnstile_enforced_when_enabled` (VĐ5: sai 3 lần bị backoff `429 + Retry-After` → hết hạn tự mở khóa → đăng nhập đúng xóa bộ đếm → verify mock Turnstile trên `/auth/login` và `/auth/vnu`)
- `test_auth_audit_events_capture_client_ip_user_agent_and_failure_reason` (VĐ6-P1: ghi nhận IP, `ip_digest`, UA đã lọc, `failure_reason` và giữ sạch timeline `account_detail`)
- `test_multi_device_session_list_and_remote_revocation` (VĐ6-P2 #7: 2–3 thiết bị song song, thu hồi 1 phiên, thu hồi tất cả phiên khác, cách ly tài khoản khác trả `404`)
- `test_admin_login_alert_triggered_on_new_device_and_silent_on_known_device` (VĐ6-P2 #8: thiết bị quen không báo, thiết bị mới gửi email + ghi audit `admin_login_alert`, lỗi SMTP không chặn đăng nhập)

---

## 3. Kịch Bản Test Thủ Công Chi Tiết Cho Từng Hạng Mục (9/9)

### Mục 1 — P0 (VĐ4): Header HSTS & CSP (`deploy/Caddyfile`)
1. **Validate cú pháp Caddyfile (khi có Docker):**
   ```powershell
   docker run --rm -v "${PWD}/deploy/Caddyfile:/etc/caddy/Caddyfile:ro" caddy:2-alpine caddy validate --config /etc/caddy/Caddyfile
   ```
2. **Kiểm tra header trên môi trường chạy qua Caddy (sau khi đã deploy bản mới lên production/staging):**
   *(Dùng `GET` với `-sD - -o NUL` thay vì `-I` vì route `/` và `/academic-policy/vnu-3626-2022` chỉ mở phương thức `GET`, không mở `HEAD`)*:
   ```powershell
   curl.exe -sD - -o NUL https://se-project-hus.app/
   curl.exe -sD - -o NUL https://se-project-hus.app/academic-policy/vnu-3626-2022
   curl.exe -sD - -o NUL https://se-project-hus.app/docs
   ```
   - **Kỳ vọng:**
     - Mọi response có `Strict-Transport-Security: max-age=31536000; includeSubDomains`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`, `X-Frame-Options: DENY`.
     - Response `/` **có** `Content-Security-Policy` chứa `script-src 'self' https://challenges.cloudflare.com 'sha256-...'` và **KHÔNG** lộ header `X-CSP-Import-Map`.
     - Mở DevTools Console trên Chrome/Edge tại `/`, đăng nhập Admin, chuyển tab `#recommend`, `#hus`, `#admin/overview`, `#admin/users` → **0 lỗi CSP violation**.
     - Nhấn mở trích dẫn PDF `/hus/sources/{sha}` và `/academic-policy/vnu-3626-2022` trên Chrome/Edge → PDF hiển thị đầy đủ thanh công cụ, không trắng trang.

### Mục 2 — P0 (VĐ3): Chính sách mật khẩu Admin (`≥ 12` ký tự & độ mạnh)
1. Đăng nhập tài khoản Admin, mở luồng đổi mật khẩu (`POST /me/password` hoặc form đổi mật khẩu).
2. Kiểm tra lần lượt các trường hợp **PHẢI bị từ chối (`400 weak_password`)**:
   - Mật khẩu `< 12` ký tự (ví dụ: `Ab9!xy12345` — 11 ký tự).
   - Mật khẩu phổ biến (ví dụ: `Password1234`, `Admin@123456`).
   - Chuỗi tuần tự hoặc lặp (ví dụ: `123456789012`, `Aa1!Aa1!Aa1!`).
   - Mật khẩu chứa `username` hoặc phần trước `@` của email Admin (ví dụ: `Super-Admin2099!` cho `admin@...`).
3. Kiểm tra các trường hợp **PHẢI được chấp nhận (`200 OK`)**:
   - Mật khẩu mạnh 12 ký tự có ≥ 3 nhóm ký tự (ví dụ: `Ab9!xyZ7#qLm`).
   - Passphrase ≥ 16 ký tự (ví dụ: `Hanoi autumn study notebook!`).
4. Xác nhận cookie phiên cũ bị thu hồi ngay sau khi đổi mật khẩu thành công.

### Mục 3 — P0 (VĐ2): Xác định IP thật & `throttle()`
1. **Chống giả mạo từ client trực tiếp (không qua trusted proxy):**
   - Gửi yêu cầu tới `/auth/login` từ một IP không thuộc `AUTH_TRUSTED_PROXIES` kèm header giả `CF-Connecting-IP: 198.51.100.1` → hệ thống phải bỏ qua header giả và tính rate limit theo IP kết nối thật.
2. **Đọc đúng IP khi đi qua trusted proxy (Caddy/Cloudflare):**
   - Request từ proxy nằm trong `AUTH_TRUSTED_PROXIES` kèm `CF-Connecting-IP: 198.51.100.42` → rate limit và `auth_audit_events.client_ip` ghi đúng `198.51.100.42`.
3. **Ngưỡng rate limit:**
   - Gửi quá `8` lần `/auth/login` (hoặc `/auth/vnu`) cùng tài khoản trong 15 phút → lần thứ `9` trả `429 rate_limited`.
4. **Fail-fast khi cấu hình sai:**
   - Đặt `AUTH_TRUSTED_PROXIES=invalid-cidr` và khởi động app → ứng dụng phải từ chối khởi động ngay kèm thông báo lỗi rõ ràng.

### Mục 4 — P1 (VĐ1): TOTP 2FA (RFC 6238) + Backup Codes cho Admin
1. Đăng nhập Admin → vào tab **Tài khoản (`#admin/users`)** → kéo xuống thẻ **Bảo mật 2FA cho tài khoản quản trị**.
2. Nhập mật khẩu hiện tại → bấm **Thiết lập 2FA**:
   - Kiểm tra ảnh QR SVG hiển thị sắc nét (Inspect DOM thấy `<img src="data:image/svg+xml;base64,...">`, không gọi domain ngoài).
   - Mở Google Authenticator / Microsoft Authenticator trên điện thoại quét QR (hoặc nhập khóa Base32 thủ công).
3. Nhập sai mã OTP (`000000`) → báo lỗi `Mã OTP hoặc mã dự phòng không đúng...`, 2FA chưa bật.
4. Nhập đúng mã OTP 6 số đang hiển thị trên điện thoại → bấm **Kích hoạt 2FA**:
   - Trạng thái đổi thành **Đã bật 2FA · 10 mã dự phòng còn lại**.
   - Xuất hiện đúng **10 mã dự phòng** dạng `XXXX-XXXX`; bấm **Sao chép tất cả** để lưu.
5. **Đăng xuất → Đăng nhập lại Admin:**
   - Bước 1 (Username + Mật khẩu): giao diện chuyển sang form **Xác thực hai lớp (2FA)** (`#auth-totp-form`), chưa vào Admin Console và chưa có cookie `study_app_session`.
   - Thử nhập lại **chính mã OTP vừa dùng lúc kích hoạt** (trong cùng chu kỳ 30s) → phải bị từ chối (`401 invalid_2fa_code`, chống replay).
   - Chờ sang chu kỳ 30s tiếp theo → nhập mã OTP mới → vào Admin Console thành công.
6. **Test Backup Code dùng 1 lần:**
   - Đăng xuất → đăng nhập bước 2 bằng mã dự phòng số 1 (`XXXX-XXXX`) → đăng nhập thành công, số mã dự phòng còn lại giảm xuống `9`.
   - Đăng xuất → thử dùng lại chính mã dự phòng số 1 đó → phải bị từ chối (`401 invalid_2fa_code`).
7. **Tạo lại mã dự phòng & Tắt 2FA:**
   - Trong thẻ 2FA, nhập mật khẩu hiện tại + mã OTP hiện tại → bấm **Tạo lại mã dự phòng** → nhận 10 mã mới (các mã cũ bị vô hiệu).
   - Nhập mật khẩu hiện tại + mã OTP (hoặc 1 mã dự phòng mới) → bấm **Tắt 2FA** → đăng xuất và kiểm tra lần đăng nhập kế tiếp chỉ còn 1 bước.

### Mục 5 — P1 (VĐ5): Cloudflare Turnstile & Exponential Backoff / Lockout
1. **Exponential Backoff & Khóa tạm thời:**
   - Nhập sai mật khẩu Admin `3` lần liên tiếp → lần thứ `4` ngay lập tức bị trả `429 account_locked` kèm header `Retry-After` (~5s) và thông báo khóa tạm trên UI.
   - Chờ hết 5s, nhập sai tiếp lần `4` → khóa ~15s; nhập sai lần `5` → khóa tạm **15 phút (900s)**.
   - Chờ hết thời gian khóa (hoặc kiểm chứng bằng SQL lùi `locked_until` về quá khứ trên môi trường test) → đăng nhập bằng mật khẩu đúng thành công và bộ đếm `auth_login_lockouts` được xóa sạch.
2. **Cloudflare Turnstile (bật thử bằng cặp test keys chính thức của Cloudflare):**
   - Trong `.env.auth`, cấu hình cặp test keys luôn vượt qua của Cloudflare:
     - `CLOUDFLARE_TURNSTILE_SITE_KEY=1x00000000000000000000AA`
     - `CLOUDFLARE_TURNSTILE_SECRET_KEY=1x0000000000000000000000000000000AA`
   - Khởi động lại app → mở `/` → kiểm tra `GET /auth/config` trả `{"turnstile_enabled": true, "turnstile_site_key": "..."}` (không lộ `secret_key`).
   - Widget Turnstile tự hiển thị trên cả 2 tab **Sinh viên VNU** và **Quản trị viên**.
   - Gửi trực tiếp `POST /auth/login` không kèm `turnstile_token` → trả `400 turnstile_required`.
   - Gửi kèm token hợp lệ từ widget → đăng nhập bình thường.
   - Đổi `CLOUDFLARE_TURNSTILE_SECRET_KEY=2x0000000000000000000000000000000AA` (luôn fail của Cloudflare) → trả `403 turnstile_failed`.
   - Xóa cả 2 biến sau khi test xong để quay về chế độ tắt offline.

### Mục 6 — P1 (VĐ6): Nâng cấp `auth_audit_events` (IP thật, User-Agent, `failure_reason`)
1. Thực hiện 1 lần đăng nhập Admin sai mật khẩu và 1 lần đăng nhập đúng.
2. Truy vấn bảng `auth_audit_events` trong PostgreSQL:
   ```sql
   SELECT id, action, result, client_ip, left(ip_digest, 12) AS ip_hash, user_agent, failure_reason, created_at
   FROM auth_audit_events
   ORDER BY id DESC
   LIMIT 10;
   ```
   - **Kỳ vọng:**
     - Dòng thất bại có `action='login_failed'`, `result='failed'`, `failure_reason='invalid_login'`, đầy đủ `client_ip`, `ip_digest`, `user_agent` (đã lọc ký tự xuống dòng/điều khiển).
     - Dòng thành công có `action='login'`, `result='ok'`, `failure_reason IS NULL`.
     - Mở modal chi tiết tài khoản trong Admin Console (`GET /admin/users/{id}`) → `last_login_at` và danh sách lịch sử không hiển thị sự kiện `login_failed`.

### Mục 7 — P2 #7 (VĐ6): Giao diện xem & thu hồi phiên đăng nhập đa thiết bị
1. Đăng nhập cùng 1 tài khoản (thử cả **Sinh viên** và **Admin**) trên **2 trình duyệt khác nhau** (ví dụ: Chrome thường = Thiết bị A, Edge hoặc cửa sổ Ẩn danh = Thiết bị B).
2. Trên Thiết bị B:
   - Với **Sinh viên:** mở tab **Hồ sơ (`#portal-dialog`)** → kéo xuống thẻ **Phiên đăng nhập & Thiết bị**.
   - Với **Admin:** mở tab **Tài khoản (`#admin/users`)** → kéo xuống thẻ **Phiên đăng nhập & Thiết bị**.
3. **Kỳ vọng:**
   - Hiển thị đủ 2 phiên kèm nhãn trình duyệt/HĐH (`Chrome · Windows`, `Edge · Windows`, …), huy hiệu **Thiết bị hiện tại** trên phiên B, IP, thời điểm đăng nhập và hoạt động gần nhất.
   - Bấm **Thu hồi** ở phiên A → xác nhận → tải lại trang trên Thiết bị A sẽ lập tức bị đẩy ra màn hình đăng nhập (`session_expired`), trong khi Thiết bị B vẫn dùng bình thường.
   - Đăng nhập thêm 1 phiên C rồi bấm **Đăng xuất thiết bị khác** trên Thiết bị B → phiên C bị thu hồi ngay, chỉ còn duy nhất phiên B.

### Mục 8 — P2 #8 (VĐ6): Email cảnh báo đăng nhập IP/thiết bị mới cho Admin
1. Bật SMTP test cục bộ (ví dụ Mailpit tại `127.0.0.1:1025` với `EMAIL_BACKEND=smtp`, `SMTP_SECURITY=none` trên `APP_ENV=local`) và đảm bảo `AUTH_ADMIN_LOGIN_ALERTS=true`.
2. Đăng nhập Admin lần 1 và lần 2 trên cùng trình duyệt/IP (Chrome trên Windows) → **không** phát sinh email cảnh báo (tránh spam).
3. Đăng nhập Admin lần 3 từ trình duyệt/thiết bị khác (ví dụ Firefox/Edge hoặc đổi `User-Agent` sang iPhone Safari trong DevTools):
   - **Kỳ vọng:** Hộp thư Mailpit nhận ngay email tiêu đề `Cảnh báo đăng nhập quản trị mới / New admin sign-in alert` hiển thị đúng thời gian UTC, thiết bị mới, IP, User-Agent và link `/#admin/users`; bảng `auth_audit_events` có thêm dòng `action='admin_login_alert'`.
4. Tắt Mailpit rồi đăng nhập Admin từ thiết bị mới khác → đăng nhập vẫn thành công bình thường (`200 OK`), chỉ ghi warning `Auth mail stage=admin_login_alert code=smtp_unavailable` trong server log.

### Mục 9 — P2 #9 (Chung): Quét bảo mật tự động CI (`bandit`, `pip-audit`, `npm audit`)
1. **Chạy thử cục bộ (khi đã cài `bandit` & `pip-audit`):**
   ```powershell
   python -m bandit -r app --severity-level high --confidence-level high --skip B324
   python -m pip_audit -r requirements-lock.txt
   npm --prefix frontend audit --omit=dev
   ```
   - **Kỳ vọng:** `bandit` thoát mã `0` (0 lỗi High/High).
2. **Kiểm chứng trên GitHub Actions sau khi push / mở PR:**
   - Kiểm tra workflow **Security scan** (`.github/workflows/security-scan.yml`) chạy đủ 2 job `Bandit SAST` và `Dependency CVE audit` đều **PASS (xanh)**, xuất báo cáo trên **Step Summary** và đính kèm 2 artifact (`bandit-sast-report`, `dependency-cve-reports`).
   - Đồng thời xác nhận toàn bộ 5 job chính trong `checks.yml` (`offline`, `postgres`, `hus_postgres`, `rag_demo`, `admin_console`) đều **PASS 100%**.

---

## 4. Bảng Checklist Nghiệm Thu Nhanh

| # | Ưu tiên | Hạng mục | Offline Test | Postgres / UI / Manual Test | Trạng thái |
|---|---|---|---|---|---|
| 1 | P0 | VĐ4 — HSTS & CSP (`deploy/Caddyfile`) | `test_caddyfile_contract`, `test_static_module_versioning` | Header HTTPS + 0 lỗi CSP + xem PDF inline | ☐ |
| 2 | P0 | VĐ3 — Mật khẩu Admin ≥ 12 ký tự + độ mạnh | `test_admin_password_strength_policy_vd3` | `test_admin_username_login_and_password_boundary` + UI | ☐ |
| 3 | P0 | VĐ2 — IP thật (`CF-Connecting-IP`) & `throttle()` | `test_resolve_client_ip_and_throttle_trusted_proxy_vd2` | `test_vnu_login_rate_limit_is_database_backed` + proxy header | ☐ |
| 4 | P1 | VĐ1 — TOTP 2FA RFC 6238 + Backup Codes | `test_admin_totp_rfc6238_vectors_..._vd1` | `test_admin_totp_2fa_...` + quét QR Authenticator | ☐ |
| 5 | P1 | VĐ5 — Turnstile & Exponential Backoff / Lockout | `test_lockout_backoff_schedule_and_turnstile_..._vd5` | `test_login_lockout_...` + Cloudflare test keys | ☐ |
| 6 | P1 | VĐ6 — IP thật, UA, `failure_reason` trong `auth_audit_events` | `test_audit_event_sanitizers_and_ip_digest_vd6` | `test_auth_audit_events_capture_...` + SQL check | ☐ |
| 7 | P2 | VĐ6 — Quản lý & thu hồi phiên đa thiết bị | `test_summarize_user_agent_for_session_devices_vd6` | `test_multi_device_session_list_...` + 2 trình duyệt | ☐ |
| 8 | P2 | VĐ6 — Email cảnh báo đăng nhập mới cho Admin | `test_admin_login_alert_email_builder_..._vd6` | `test_admin_login_alert_triggered_...` + Mailpit | ☐ |
| 9 | P2 | Chung — Quét bảo mật CI (`bandit`, `pip-audit`, `npm audit`) | `test_security_scan_workflow_contract` | Workflow `Security scan` + 5 job CI xanh 100% | ☐ |
