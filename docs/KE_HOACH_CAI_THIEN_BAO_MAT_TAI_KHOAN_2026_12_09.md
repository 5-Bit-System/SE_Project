# Kế Hoạch Cải Thiện Bảo Mật Tài Khoản Người Dùng (VNU & Admin)

- **Ngày lập:** 2026-12-09
- **Cập nhật gần nhất:** 2026-12-10 — Hoàn tất triển khai **toàn bộ 9/9 hạng mục** của **Gói P0 (VĐ2, VĐ3, VĐ4)**, **Gói P1 (VĐ1, VĐ5, VĐ6-audit)** và **Gói P2 (#7–#9)** trên nhánh `feat/account-security`.
- **Phạm vi hệ thống:** `SE_Project` (FastAPI + PostgreSQL + Caddy + Cloudflare + Playwright VNU login)
- **Môi trường Production:** `https://se-project-hus.app/`

---

## 1. Mục đích & Bối cảnh

Hệ thống hiện cho phép:
- **Sinh viên** đăng nhập trực tiếp bằng tài khoản cá nhân VNU (`daotao.vnu.edu.vn`) để đồng bộ dữ liệu học tập và sử dụng các tính năng tư vấn.
- **Admin** đăng nhập bằng tài khoản cục bộ để quản trị người dùng, dữ liệu đào tạo và vận hành hệ thống.

Vì tài khoản VNU gắn liền với dữ liệu học vụ cá nhân và tài khoản Admin nắm quyền kiểm soát toàn hệ thống, kế hoạch này nhằm mục tiêu:
1. **Bảo vệ thông tin đăng nhập VNU của sinh viên:** Ngăn chặn nguy cơ lộ mật khẩu qua tấn công XSS, nghe lén đường truyền (downgrade/MITM), hoặc bị dò mật khẩu tự động (brute-force / credential stuffing) qua điểm đăng nhập của hệ thống.
2. **Bảo vệ tài khoản Admin ở mức cao nhất:** Bổ sung xác thực đa lớp (2FA/MFA), thắt chặt chính sách mật khẩu và nâng cao khả năng phát hiện, ngăn chặn xâm nhập trái phép.
3. **Chuẩn hóa phòng thủ theo kiến trúc thực tế:** Đảm bảo cơ chế giới hạn tần suất (rate limit), header bảo mật và nhật ký kiểm toán hoạt động chính xác phía sau chuỗi `Cloudflare Proxy → Caddy → Uvicorn`.

---

## 2. Hiện trạng bảo mật đã có (Baseline)

Qua rà soát mã nguồn hiện tại, hệ thống đã có nền tảng bảo mật cơ bản đến khá tốt:

### 2.1. Đối với tài khoản Sinh viên (VNU Login)
- **Không lưu mật khẩu VNU vào cơ sở dữ liệu:** Tài khoản sinh viên mang `password_hash = '!vnu-only'` (`app/auth/portal.py`). Endpoint `POST /auth/vnu` (`app/api/portal.py`) đọc JSON thủ công (giới hạn `4KB`, không dùng Pydantic để tránh lộ mật khẩu trong thông báo lỗi validation), chuyển vào worker Playwright xác thực 1 lần với `daotao.vnu.edu.vn` rồi gọi `submitted.clear()` ngay trong khối `finally`.
- **Cookie VNU chỉ giữ trong RAM:** Phiên làm việc với cổng đào tạo VNU được giữ trong bộ nhớ tiến trình (`runtime.sessions`), không ghi xuống PostgreSQL và tự động thu hồi khi đăng xuất hoặc hết hạn.
- **Session ứng dụng an toàn:** Token ngẫu nhiên 32 byte, chỉ lưu mã băm `HMAC-SHA256` kèm `AUTH_TOKEN_PEPPER` (tối thiểu 32 ký tự) trong bảng `auth_sessions` (`app/auth/security.py`, `app/auth/repository.py`). Cookie đặt cờ `HttpOnly`, `Secure` (trên HTTPS), `SameSite=Lax`, hết hạn `2 giờ` không hoạt động (`idle`) hoặc tối đa `12 giờ` (`absolute`), và tự động thu hồi phiên cũ khi đăng nhập mới.
- **Giới hạn tần suất sơ bộ:** `throttle()` giới hạn `10 lần / 15 phút` theo tài khoản và `30 lần / 15 phút` theo IP.

### 2.2. Đối với tài khoản Admin & Phòng thủ chung
- **Băm mật khẩu bằng Argon2id:** Tham số `time_cost=2, memory_cost=19456, parallelism=1`, kết hợp `DUMMY` hash chống timing attack và `asyncio.Semaphore(4)` chống tấn công DoS CPU (`app/auth/security.py`, `app/api/auth.py`).
- **Thu hồi phiên khi đổi mật khẩu:** Khi Admin đổi mật khẩu (`POST /me/password`), hệ thống tăng `auth_version` và thu hồi toàn bộ `auth_sessions` cũ.
- **Chặn tài khoản dev trên Production:** Hàm `check_auth_ready()` trong `app/main.py` từ chối khởi động ở `APP_ENV=production` nếu còn tài khoản `seeded_for_dev` đang hoạt động.
- **Chống CSRF & Cross-Origin:** Yêu cầu header `X-CSRF-Token` (HMAC gắn với session) cho mọi request khác `GET/HEAD` (`app/auth/dependencies.py`); middleware `portal_boundary` và `cors_boundary` kiểm tra chặt `Origin` / `base_url` và ép `Cache-Control: no-store` cho các đường dẫn `/auth/`, `/me/`, `/admin/`.
- **Nhật ký kiểm toán:** Bảng `auth_audit_events` lưu lại các sự kiện đăng nhập, đăng xuất, đổi mật khẩu, liên kết VNU.

---

## 3. Các vấn đề & Lỗ hổng bảo mật cần khắc phục

| Mã | Vấn đề / Lỗ hổng | Mức độ rủi ro | Trạng thái | Tác động nếu bị khai thác |
|---|---|---|---|---|
| **VĐ1** | **Chưa có 2FA/MFA cho Admin** | **Cao** | **Đã triển khai cục bộ (P1)** | Đã bổ sung TOTP 2FA (RFC 6238), mã hóa bí mật AES-256-GCM gắn AAD theo `account_id`, chống replay trong cùng bước 30s (`totp_last_used_step`), 10 Backup Codes dùng 1 lần (HMAC-SHA256), QR SVG cục bộ không qua CDN, quy trình đăng nhập 2 bước `/auth/login` → `/auth/login/2fa` và khung quản lý 2FA trên giao diện Admin. |
| **VĐ2** | **Rate limit IP chưa chuẩn sau Cloudflare + Caddy** | **Cao** | **Đã triển khai cục bộ (P0)** | `throttle()` trước đây dùng `request.client.host`. Nay đã chuẩn hóa `resolve_client_ip()` chỉ tin cậy `CF-Connecting-IP` / `X-Forwarded-For` từ `AUTH_TRUSTED_PROXIES` và siết ngưỡng `/auth/login`, `/auth/vnu`. |
| **VĐ3** | **Chính sách mật khẩu Admin còn yếu** | **Trung bình - Cao** | **Đã triển khai cục bộ (P0)** | `password_hash()` trước đây chỉ yêu cầu 6 ký tự. Nay đã nâng lên tối thiểu `12` ký tự (`12–128`), kiểm tra đa dạng ký tự/passphrase, denylist, chuỗi tuần tự/lặp và từ chối mật khẩu chứa email/username. |
| **VĐ4** | **Thiếu CSP và HSTS ở `deploy/Caddyfile`** | **Cao** | **Đã triển khai cục bộ (P0)** | Đã bổ sung HSTS (`max-age=31536000; includeSubDomains`), `X-Frame-Options: DENY` và CSP chặt theo từng nhóm route (`@app_pages` kèm SHA-256 động cho `importmap`, `@pdf_docs` cho PDF inline, `@api_docs` cho `/docs`, `/redoc`). |
| **VĐ5** | **Chưa có Exponential Backoff / Lockout tạm thời & Bot Protection** | **Trung bình - Cao** | **Đã triển khai cục bộ (P1)** | Đã bổ sung bảng `auth_login_lockouts` với lịch exponential backoff (sai lần 3: `5s`, lần 4: `15s`, từ lần 5: khóa tạm `15 phút` kèm header `Retry-After` và tự mở lại khi hết hạn) cùng xác minh Cloudflare Turnstile phía server (`app/auth/turnstile.py`, tắt mặc định khi offline/local) và widget Turnstile trên form đăng nhập VNU/Admin. |
| **VĐ6** | **Thiếu quản lý phiên đa thiết bị & cảnh báo đăng nhập lạ** | **Trung bình** | **Đã triển khai cục bộ đầy đủ (P1 + P2)** | Đã hoàn thiện cả 3 lớp phòng thủ: nâng cấp `auth_audit_events` lưu IP/UA/failure_reason (P1), API + giao diện quản lý/thu hồi phiên đa thiết bị cho Sinh viên & Admin (P2), và email cảnh báo tự động khi Admin đăng nhập từ IP/thiết bị mới (P2). |

---

## 4. Kế hoạch cải thiện chi tiết (P0 / P1 / P2)

### 4.1. Bảng tổng hợp lộ trình

| Ưu tiên | Hạng mục | Giải quyết | Trạng thái | File mục tiêu chính |
|---|---|---|---|---|
| **P0 (Làm ngay)** | Thêm header HSTS & CSP | VĐ4 | **Hoàn tất cục bộ (2026-12-10)** | `deploy/Caddyfile`, `app/main.py`, `tests/test_proxy_headers_and_cd_config.py`, `tests/test_static_module_versioning.py` |
| **P0 (Làm ngay)** | Nâng chính sách mật khẩu Admin (≥ 12 ký tự, kiểm tra độ mạnh) | VĐ3 | **Hoàn tất cục bộ (2026-12-10)** | `app/auth/security.py`, `app/api/auth.py`, `app/static/auth.js`, `app/static/index.html`, `tests/test_proxy_headers_and_cd_config.py`, `tests/integrations/test_vnu_signin.py` |
| **P0 (Làm ngay)** | Chuẩn hóa xác định IP thật (`CF-Connecting-IP` / trusted proxy) cho `throttle()` | VĐ2 | **Hoàn tất cục bộ (2026-12-10)** | `app/api/auth.py`, `app/auth/settings.py`, `app/api/portal.py`, `app/main.py`, `tests/test_proxy_headers_and_cd_config.py` |
| **P1 (Làm sớm)** | Bật TOTP 2FA (RFC 6238) + Backup Codes cho Admin | VĐ1 | **Hoàn tất cục bộ (2026-12-10)** | `app/auth/security.py`, `app/auth/qr.py`, `app/auth/settings.py`, `app/auth/repository.py`, `app/api/auth.py`, `database/hus_alembic/versions/20261210_15_admin_totp_2fa.py`, `app/static/{index.html,auth.js,auth.css}`, `tests/{test_proxy_headers_and_cd_config.py,integrations/test_system_auth.py}` |
| **P1 (Làm sớm)** | Bật Cloudflare Turnstile & Exponential Backoff / Lockout tạm thời | VĐ5 | **Hoàn tất cục bộ (2026-12-10)** | `app/auth/turnstile.py`, `app/auth/settings.py`, `app/auth/repository.py`, `app/api/{auth.py,portal.py}`, `database/hus_alembic/versions/20261210_16_auth_lockouts.py`, `deploy/Caddyfile`, `app/static/{index.html,auth.js,auth.css}`, `tests/{test_proxy_headers_and_cd_config.py,integrations/test_system_auth.py}` |
| **P1 (Làm sớm)** | Bổ sung IP thật & User-Agent vào `auth_audit_events` | VĐ6 | **Hoàn tất cục bộ (2026-12-10)** | `app/auth/security.py`, `app/auth/repository.py`, `app/main.py`, `app/api/{auth.py,portal.py}`, `database/hus_alembic/versions/20261210_17_audit_event_context.py`, `tests/{test_proxy_headers_and_cd_config.py,integrations/test_system_auth.py}` |
| **P2 (Nâng cao)** | Giao diện xem & thu hồi phiên đăng nhập đa thiết bị | VĐ6 | **Hoàn tất cục bộ (2026-12-10)** | `app/auth/security.py`, `app/auth/repository.py`, `app/api/auth.py`, `database/hus_alembic/versions/20261210_18_session_device_metadata.py`, `app/static/{index.html,auth.js,auth.css}`, `tests/{test_proxy_headers_and_cd_config.py,integrations/test_system_auth.py}` |
| **P2 (Nâng cao)** | Email cảnh báo đăng nhập IP/thiết bị mới cho Admin | VĐ6 | **Hoàn tất cục bộ (2026-12-10)** | `app/auth/mail.py`, `app/auth/settings.py`, `app/auth/repository.py`, `app/api/auth.py`, `tests/{test_proxy_headers_and_cd_config.py,integrations/test_system_auth.py}` |
| **P2 (Nâng cao)** | Tích hợp quét bảo mật tự động trong CI (`bandit`, kiểm tra dependency) | Chung | **Hoàn tất cục bộ (2026-12-10)** | `.github/workflows/security-scan.yml`, `tests/test_proxy_headers_and_cd_config.py` |

---

### 4.2. Chi tiết kỹ thuật & Tiêu chí kiểm thử

#### Gói P0 — Gia cố khẩn cấp (đã triển khai cục bộ 3/3 hạng mục, 2026-12-10)
1. **Bổ sung HSTS & CSP tại `deploy/Caddyfile` (`VĐ4` — Hoàn tất cục bộ):**
   - Đã thêm `Strict-Transport-Security "max-age=31536000; includeSubDomains"` và nâng `X-Frame-Options` lên `DENY`.
   - Đã thêm `Content-Security-Policy` phân tách theo 3 matcher trong `route`:
     - `@app_pages`: `default-src 'self'; script-src 'self' {http.response.header.X-CSP-Import-Map}; style-src 'self'; style-src-attr 'unsafe-inline'; font-src 'self'; img-src 'self' data: blob:; connect-src 'self'; worker-src 'none'; object-src 'none'; frame-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'` (băm SHA-256 động của `<script type="importmap">` từ `app/main.py` và xóa header nội bộ `X-CSP-Import-Map` sau khi nội suy).
     - `@pdf_docs` (`/hus/sources/*`, `/academic-policy/vnu-3626-2022`): `default-src 'none'; style-src 'unsafe-inline'; img-src 'self' data: blob:; object-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'` để trình xem PDF tích hợp trên Chrome/Edge hiển thị ổn định.
     - `@api_docs` (`/docs`, `/docs/oauth2-redirect`, `/redoc`): `object-src 'none'; frame-ancestors 'none'; base-uri 'none'`.
   - *Kiểm thử:* Đã bổ sung contract test chống hồi quy trong `tests/test_proxy_headers_and_cd_config.py` (`test_caddyfile_contract`) và `tests/test_static_module_versioning.py`.
2. **Siết chính sách mật khẩu Admin (`VĐ3` — Hoàn tất cục bộ):**
   - Đã thêm `validate_password_strength()` trong `app/auth/security.py`: yêu cầu `12–128` ký tự (tính cả sau `strip()`), yêu cầu `≥ 3` nhóm ký tự cho mật khẩu `12–15` ký tự hoặc `≥ 2` nhóm + `≥ 8` ký tự phân biệt cho passphrase `≥ 16` ký tự, chặn denylist mật khẩu phổ biến, chuỗi tuần tự/bàn phím/lặp và từ chối mật khẩu chứa `email` (hoặc phần trước `@`) / `username`.
   - `POST /me/password` trong `app/api/auth.py` truyền `identifiers=(email, username)` vào `encode()`/`password_hash()`. Đồng bộ UI (`minlength="12"` ở `app/static/index.html` và thông báo `12–128` ở `app/static/auth.js`).
   - *Kiểm thử:* Đã bổ sung `test_admin_password_strength_policy_vd3` trong `tests/test_proxy_headers_and_cd_config.py` và cập nhật biên 12 ký tự trong `tests/integrations/test_vnu_signin.py`.
3. **Chuẩn hóa IP thật trong `throttle()` (`VĐ2` — Hoàn tất cục bộ):**
   - Đã bổ sung cấu hình `AUTH_TRUSTED_PROXIES` (mặc định loopback + dải private RFC1918; kiểm tra hợp lệ CIDR khi nạp cấu hình), `AUTH_TRUST_CF_CONNECTING_IP` (mặc định `true`), `AUTH_LOGIN_RATE_LIMIT` (mặc định `8`), `AUTH_VNU_LOGIN_RATE_LIMIT` (mặc định `8`) trong `app/auth/settings.py`.
   - Đã triển khai `resolve_client_ip(request)` trong `app/api/auth.py` và gắn `request.state.client_ip` trong middleware `portal_boundary` (`app/main.py`): chỉ tin cậy `CF-Connecting-IP` hoặc hop ngoài cùng chưa tin cậy của `X-Forwarded-For` khi kết nối trực tiếp đến từ CIDR trong `AUTH_TRUSTED_PROXIES`; bỏ qua header giả mạo từ client trực tiếp.
   - Đã cập nhật `throttle()` (`app/api/auth.py`) và `POST /auth/vnu` (`app/api/portal.py`) dùng ngưỡng `8 lần / 15 phút` theo tài khoản (`24 lần / 15 phút` theo IP). *Lưu ý vận hành production:* khi chạy sau `Cloudflare → Caddy → Uvicorn (--proxy-headers)`, cần đưa dải IP Cloudflare edge vào `AUTH_TRUSTED_PROXIES` (hoặc giới hạn `--forwarded-allow-ips` của Uvicorn theo CIDR nội bộ Caddy).
   - *Kiểm thử:* Đã bổ sung `test_resolve_client_ip_and_throttle_trusted_proxy_vd2` và `test_auth_settings_validates_trusted_proxies_and_rate_limits` trong `tests/test_proxy_headers_and_cd_config.py`.

#### Gói P1 — Chống chiếm quyền Admin & Chống bot dò mật khẩu
4. **Triển khai TOTP 2FA cho Admin (RFC 6238) (`VĐ1` — Hoàn tất cục bộ, 2026-12-10):**
   - Migration `hus_20261210_15` (`database/hus_alembic/versions/20261210_15_admin_totp_2fa.py`) bổ sung các cột `totp_enabled`, `totp_secret_encrypted`, `totp_pending_secret_encrypted`, `totp_enrolled_at`, `totp_last_used_step` trên `accounts`, cùng 2 bảng `admin_backup_codes` (lưu hash HMAC-SHA256 một chiều) và `auth_login_challenges` (challenge ngắn hạn 5 phút dùng 1 lần).
   - `app/auth/security.py` + `app/auth/qr.py`: cài đặt TOTP chuẩn RFC 6238 (SHA-1, 6 số, chu kỳ 30s, cửa sổ lệch `±1`, chặn replay theo `totp_last_used_step`), mã hóa bí mật bằng **AES-256-GCM** gắn AAD `totp:{account_id}` (`AUTH_TOTP_ENCRYPTION_KEY`, fallback dẫn xuất HMAC từ `AUTH_TOKEN_PEPPER`), sinh 10 mã dự phòng `XXXX-XXXX` và sinh ảnh QR SVG cục bộ `data:image/svg+xml;base64,...` (không gửi secret ra ngoài và tương thích chặt với CSP `img-src 'self' data:`).
   - API (`app/api/auth.py`, `app/auth/repository.py`): `POST /auth/login` trả `{authenticated: false, requires_2fa: true, challenge_token, expires_in}` nếu Admin đã bật 2FA → `POST /auth/login/2fa` xác thực OTP hoặc Backup Code dùng 1 lần mới cấp `study_app_session`; kèm bộ endpoint quản lý `GET /me/2fa/status`, `POST /me/2fa/setup`, `POST /me/2fa/confirm`, `POST /me/2fa/backup-codes/regenerate`, `POST /me/2fa/disable`.
   - Giao diện (`app/static/index.html`, `app/static/auth.js`, `app/static/auth.css`): thêm form bước 2 `#auth-totp-form` tại màn hình đăng nhập và thẻ quản lý `#admin-2fa-card` (hiện QR, khóa thủ công, bộ 10 mã dự phòng, tạo lại mã dự phòng, tắt 2FA) trong tab Tài khoản của Admin Console.
   - *Kiểm thử:* Unit test vector chuẩn RFC 6238 Appendix B + AES-GCM + backup codes + QR SVG trong `tests/test_proxy_headers_and_cd_config.py` và integration test đầy đủ luồng enroll/replay/backup/regenerate/disable trong `tests/integrations/test_system_auth.py`.
5. **Exponential Backoff / Khóa tạm thời & Cloudflare Turnstile (`VĐ5` — Hoàn tất cục bộ, 2026-12-10):**
   - Migration `hus_20261210_16` (`database/hus_alembic/versions/20261210_16_auth_lockouts.py`) bổ sung bảng `auth_login_lockouts` (lưu `key_digest` một chiều, `consecutive_failures`, `locked_until`, tự đặt lại sau cửa sổ 30 phút không thất bại hoặc ngay khi đăng nhập thành công).
   - `app/auth/security.py` + `app/auth/repository.py` + `app/auth/dependencies.py`: lịch exponential backoff (`lần 3 → 5s`, `lần 4 → 15s`, `từ lần 5 → khóa tạm 900s = 15 phút`, cấu hình qua `AUTH_LOCKOUT_THRESHOLD` / `AUTH_LOCKOUT_SECONDS`), trả `429 account_locked` kèm header HTTP `Retry-After` và tự động mở khóa khi hết hạn.
   - `app/auth/turnstile.py` + `app/auth/settings.py`: tích hợp xác minh Cloudflare Turnstile phía server (`CLOUDFLARE_TURNSTILE_SITE_KEY`, `CLOUDFLARE_TURNSTILE_SECRET_KEY`, mặc định tắt khi chạy offline/local; fail-fast nếu chỉ cấu hình 1 trong 2 khóa; fail-closed `503` khi dịch vụ xác minh lỗi), gắn vào cả `POST /auth/login` và `POST /auth/vnu`, công bố cấu hình công khai qua `GET /auth/config`.
   - Giao diện (`app/static/index.html`, `app/static/auth.js`, `app/static/auth.css`) và CSP (`deploy/Caddyfile`): tự động nạp widget Turnstile trên cả 2 form đăng nhập khi server bật cấu hình, mở đúng origin `https://challenges.cloudflare.com` trong `script-src`, `connect-src`, `frame-src`.
   - *Kiểm thử:* Unit test offline cho lịch backoff + mock Turnstile trong `tests/test_proxy_headers_and_cd_config.py` và integration test lockout tự mở lại + Turnstile trên `/auth/login`, `/auth/vnu` trong `tests/integrations/test_system_auth.py`.
6. **Nâng cấp `auth_audit_events` (`VĐ6` — Hoàn tất cục bộ, 2026-12-10):**
   - Migration `hus_20261210_17` (`database/hus_alembic/versions/20261210_17_audit_event_context.py`) bổ sung 4 cột `client_ip`, `ip_digest`, `user_agent`, `failure_reason` kèm chỉ mục trên `(target_id, created_at DESC)` và `ip_digest`.
   - `app/auth/security.py`: bổ sung bộ lọc chuẩn hóa `sanitize_client_ip()`, `audit_ip_digest()` (HMAC-SHA256), `sanitize_user_agent()` (lọc ký tự điều khiển/xuống dòng, rút gọn tối đa 256 ký tự) và `sanitize_failure_reason()`.
   - `app/main.py` + `app/auth/repository.py`: middleware `portal_boundary` truyền ngữ cảnh `(client_ip, user_agent)` qua `ContextVar` (`set_audit_context` / `reset_audit_context`) xuyên xuống toàn bộ `repository.audit(...)` (bao gồm thread pool `asyncio.to_thread`), đồng thời bổ sung `record_audit_event()` ghi bền vững các sự kiện đăng nhập thất bại (`login_failed`, `login_2fa_failed`, `login_vnu_failed`) kèm `failure_reason` từ `app/api/auth.py` và `app/api/portal.py`, và lọc `result='ok'` trong `account_detail()`.
   - *Kiểm thử:* Unit test offline chuẩn hóa IP/UA/reason & HMAC `ip_digest` trong `tests/test_proxy_headers_and_cd_config.py` và integration test kiểm chứng ghi nhận sự kiện thành công/thất bại trong `tests/integrations/test_system_auth.py`.

#### Gói P2 — Giám sát & Tự động hóa lâu dài
7. **Quản lý phiên đa thiết bị (`VĐ6` — Hoàn tất cục bộ, 2026-12-10):**
   - Migration `hus_20261210_18` (`database/hus_alembic/versions/20261210_18_session_device_metadata.py`) bổ sung `client_ip`, `ip_digest`, `user_agent` cùng chỉ mục phiên đang hoạt động trên `auth_sessions`; `_create_session()` tự lưu metadata thiết bị từ ngữ cảnh request.
   - API (`app/api/auth.py`, `app/auth/repository.py`): `GET /me/sessions` (liệt kê thiết bị với `device_label` rút gọn qua `summarize_user_agent()`, `created_at`, `last_seen_at`, `client_ip`, `is_current`), `DELETE /me/sessions/{session_id}` (thu hồi 1 phiên thuộc đúng tài khoản + ngắt kết nối VNU liên quan), và `POST /me/sessions/revoke-others` (đăng xuất mọi thiết bị khác).
   - Giao diện (`app/static/index.html`, `app/static/auth.js`, `app/static/auth.css`): thêm thẻ `#student-sessions-card` trong trang Hồ sơ sinh viên (`#portal-dialog`) và `#admin-sessions-card` trong tab Tài khoản Admin Console (`#admin-panel-users`), hỗ trợ làm mới, thu hồi từng phiên hoặc đăng xuất tất cả thiết bị khác (song ngữ VI/EN).
   - *Kiểm thử:* Unit test `summarize_user_agent` trong `tests/test_proxy_headers_and_cd_config.py` và integration test đa thiết bị + cách ly liên tài khoản trong `tests/integrations/test_system_auth.py`.
8. **Cảnh báo đăng nhập bất thường cho Admin (`VĐ6` — Hoàn tất cục bộ, 2026-12-10):**
   - `app/auth/repository.py`: `_detect_admin_login_anomaly()` đối chiếu `ip_digest` và `summarize_user_agent()` của phiên đăng nhập Admin mới với 20 phiên đăng nhập thành công trong 90 ngày gần nhất (`auth_audit_events`), tránh cảnh báo giả ở lần đăng nhập đầu tiên hoặc khi trình duyệt cập nhật bản vá nhỏ cùng hệ điều hành; ghi sự kiện `admin_login_alert` khi phát hiện IP hoặc thiết bị mới.
   - `app/auth/mail.py` + `app/auth/settings.py` + `app/api/auth.py`: bổ sung `build_admin_login_alert_message()` / `send_admin_login_alert()` (tái sử dụng SMTP TLS/STARTTLS có giới hạn timeout 10s, escape HTML đầy đủ, kèm đường dẫn tới `/#admin/users` để thu hồi phiên lạ; bật/tắt qua `AUTH_ADMIN_LOGIN_ALERTS`, tự bỏ qua trên `EMAIL_BACKEND=fake`), gọi an toàn ở cả `POST /auth/login` và `POST /auth/login/2fa` (lỗi SMTP không bao giờ làm gián đoạn đăng nhập).
   - *Kiểm thử:* Unit test dựng email + HTML escape + `fake` backend trong `tests/test_proxy_headers_and_cd_config.py` và integration test thiết bị quen/lạ + lỗi SMTP không chặn login trong `tests/integrations/test_system_auth.py`.
9. **Quét bảo mật tự động trên CI (`Chung` — Hoàn tất cục bộ, 2026-12-10):**
   - Bổ sung workflow `.github/workflows/security-scan.yml` (chạy trên `push` vào `main`, `pull_request`, lịch định kỳ hàng tuần thứ Hai `02:00 UTC`, và `workflow_dispatch`; quyền tối thiểu `contents: read`):
     - Job `bandit_sast`: chạy `bandit` tĩnh trên `app/`, xuất báo cáo JSON đầy đủ và chặn cứng mọi phát hiện mức **High severity / High confidence** (`--skip B324` chỉ cho SHA-1 Git blob / URL key phi mật mã trong `app/hus/`).
     - Job `dependency_audit`: chạy `pip-audit` trên `requirements-lock.txt` và `npm audit --omit=dev` trên `frontend/`, xuất tóm tắt lên `$GITHUB_STEP_SUMMARY` và lưu artifact báo cáo 14 ngày (không gây vỡ PR ngoài ý muốn khi nguồn OSV/registry gặp sự cố).
   - *Kiểm thử:* Bổ sung contract test `test_security_scan_workflow_contract` trong `tests/test_proxy_headers_and_cd_config.py`.

---

## 5. Luồng đăng nhập mục tiêu sau khi gia cố

```mermaid
flowchart TD
    U["Người dùng mở trang đăng nhập"] --> SEC["Cloudflare + Caddy (HTTPS / HSTS + CSP + Turnstile)"]
    SEC --> TYPE{"Loại tài khoản?"}

    TYPE -->|"Sinh viên (VNU)"| VNU1["Nhập Mã SV + Mật khẩu VNU"]
    VNU1 --> VNU2["Rate Limit theo IP thật + Lockout chống dò"]
    VNU2 --> VNU3["Playwright xác thực trực tiếp với daotao.vnu.edu.vn"]
    VNU3 --> VNU4["Xóa sạch mật khẩu khỏi RAM (không lưu DB)"]
    VNU4 --> SESS["Cấp Session Cookie (HttpOnly, Secure, SameSite=Lax) + X-CSRF-Token"]

    TYPE -->|"Admin"| ADM1["Nhập Email/Username + Mật khẩu >= 12 ký tự"]
    ADM1 --> ADM2["Rate Limit theo IP thật + Argon2id + Backoff"]
    ADM2 --> ADM3{"Đã bật 2FA?"}
    ADM3 -->|"Lần đầu"| ADM4["Quét QR TOTP + Lưu Backup Codes"]
    ADM3 -->|"Đã bật"| ADM5["Nhập mã OTP 6 số (Authenticator)"]
    ADM4 --> SESS
    ADM5 --> SESS

    SESS --> AUDIT["Ghi Audit Log (IP thật, User-Agent, sự kiện)"]
```

### Tóm tắt trải nghiệm sau gia cố
- **Sinh viên (VNU):** Trải nghiệm đăng nhập gần như giữ nguyên (`Mã SV + Mật khẩu VNU`), nhưng được bảo vệ ngầm trước XSS (`CSP`), nghe lén (`HSTS`), bot tự động (`Turnstile` + `Rate Limit` chuẩn IP thật). Mật khẩu VNU tiếp tục **không bao giờ lưu xuống DB**.
- **Admin:** Đăng nhập bắt buộc qua 2 lớp (`Mật khẩu ≥ 12 ký tự` + `Mã OTP 6 số từ ứng dụng Authenticator`), kèm nhật ký IP/thiết bị và cảnh báo bất thường.

---

## 6. Quy trình triển khai & Kiểm chứng

Mọi thay đổi hiện thực hóa kế hoạch này phải tuân thủ quy trình chuẩn của dự án:
1. Tạo feature branch riêng cho từng gói (`P0`, `P1`, `P2`) từ `origin/main`.
2. Viết đầy đủ unit test / integration test cho mọi kiểm tra bảo mật (giữ khả năng chạy offline không phụ thuộc mạng ngoài trong CI).
3. Mở Pull Request vào `main` và xác nhận **toàn bộ 5 job GitHub Actions CI đều PASS (100% xanh)**: `offline`, `postgres`, `hus_postgres`, `rag_demo`, `admin_console`.
4. Merge bằng **Create a merge commit** (`--merge`), kiểm tra lại CI trên `main` xanh 100%, sau đó chạy Level-1 CD (`.github/workflows/cd-azure.yml`) để triển khai lên `https://se-project-hus.app/`.
