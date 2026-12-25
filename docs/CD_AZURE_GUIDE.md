# Hướng dẫn CD Production lên Azure VM (`SE_Project`)

Tài liệu này hướng dẫn thiết lập máy chủ Azure VM (Ubuntu 24.04), cấu hình GitHub Secrets và vận hành workflow [`.github/workflows/cd-azure.yml`](../.github/workflows/cd-azure.yml) để triển khai tự động (CD) toàn bộ hệ thống **`SE_Project`** (`app`, PostgreSQL `db`, và `caddy` HTTPS).

---

## 1. Chuẩn bị 1 lần trên Azure VM (Ubuntu 24.04)

### 1.1. Cấu hình mạng (NSG) & DNS
- Trong **Azure Portal → Virtual Machine → Networking (Network Security Group)**, mở các cổng inbound:
  - `22/TCP` (SSH — khuyến nghị giới hạn IP nếu không dùng runner cố định; nếu dùng GitHub-hosted runner cần mở `22/TCP` hoặc cổng SSH tùy chỉnh).
  - `80/TCP` (HTTP — cần thiết cho Caddy xác thực chứng chỉ Let's Encrypt ACME HTTP-01 và tự động chuyển hướng sang HTTPS).
  - `443/TCP` (HTTPS — phục vụ ứng dụng production).
- Trong **Public IP address → Configuration**, cấu hình **DNS name label** (mặc định workflow sử dụng `se-project-hus.eastasia.cloudapp.azure.com`).

### 1.2. Cài đặt Docker Engine, Docker Compose plugin, `git` và `curl`

SSH vào Azure VM và chạy:

```bash
sudo apt-get update
sudo apt-get install -y ca-certificates curl git gnupg

# Cài Docker Engine & Docker Compose v2 plugin từ repo chính thức
sudo install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg | sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg
sudo chmod a+r /etc/apt/keyrings/docker.gpg

echo \
  "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu \
  $(. /etc/os-release && echo "$VERSION_CODENAME") stable" | \
  sudo tee /etc/apt/sources.list.d/docker.list > /dev/null

sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin

# Cho phép user deploy chạy docker không cần sudo (đăng xuất/đăng nhập lại để có hiệu lực)
sudo usermod -aG docker "$USER"
```

Kiểm tra lại sau khi mở phiên SSH mới:

```bash
docker --version
docker compose version
git --version
curl --version
```

### 1.3. Tạo SSH deploy key riêng cho GitHub Actions

Chạy trên máy cá nhân:

```bash
ssh-keygen -t ed25519 -C "github-actions-cd-azure-prod" -f ./azure_deploy_key -N ""
```

- Thêm nội dung `./azure_deploy_key.pub` vào `~/.ssh/authorized_keys` của user deploy trên Azure VM (`chmod 700 ~/.ssh && chmod 600 ~/.ssh/authorized_keys`).
- Lưu nội dung private key `./azure_deploy_key` vào GitHub Secret `AZURE_VM_SSH_KEY`, sau đó xóa bản sao tạm nếu không cần giữ.
- (Khuyến nghị) Lấy host key để ghim vào `AZURE_VM_KNOWN_HOSTS` (bật `StrictHostKeyChecking=yes`):

```bash
ssh-keyscan -p <SSH_PORT> <AZURE_VM_HOST>
```

---

## 2. Cấu hình file bí mật trên Azure VM (`~/se-project-config/`)

Workflow deploy luôn đọc cấu hình từ thư mục ngoài repo để không bao giờ lưu bí mật trong Git:

- `~/se-project-config/.env` (được export qua `SE_ENV_FILE`)
- `~/se-project-config/.env.auth` (được export qua `SE_AUTH_ENV_FILE`)

Tạo thư mục và khóa quyền truy cập:

```bash
mkdir -p ~/se-project-config
chmod 700 ~/se-project-config
```

Tạo 2 file cấu hình:
1. `~/se-project-config/.env`: chứa cấu hình ứng dụng & cơ sở dữ liệu production (ví dụ `DATABASE_URL`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`, cấu hình HUS RAG / `GEMINI_API_KEY` nếu bật LLM, cấu hình session/proxy).
2. `~/se-project-config/.env.auth`: chứa cấu hình xác thực/bí mật auth của hệ thống (ví dụ `SECRET_KEY`, khóa mã hóa session, cấu hình tài khoản admin/VNU nếu áp dụng).

Sau khi tạo xong, đặt quyền chỉ đọc/ghi cho chủ sở hữu:

```bash
chmod 600 ~/se-project-config/.env ~/se-project-config/.env.auth
```

> **Lưu ý bảo mật:** Tuyệt đối không copy `.env` hay `.env.auth` vào trong `~/se-project` và không commit lên GitHub.

---

## 3. Bảng GitHub Repository Secrets cần cấu hình

Vào **GitHub Repo → Settings → Secrets and variables → Actions → New repository secret**:

| Secret | Bắt buộc | Mô tả |
| --- | :---: | --- |
| `AZURE_VM_HOST` | Có | Public IP hoặc FQDN của Azure VM (ví dụ `se-project-hus.eastasia.cloudapp.azure.com`) |
| `AZURE_VM_USER` | Có | Tên user SSH trên Azure VM (ví dụ `azureuser`) |
| `AZURE_VM_SSH_KEY` | Có | Nội dung private key Ed25519 dùng riêng cho deploy |
| `AZURE_VM_KNOWN_HOSTS` | Tùy chọn (Khuyến nghị) | Kết quả `ssh-keyscan` của VM để bật `StrictHostKeyChecking=yes` (nếu bỏ trống sẽ dùng `accept-new`) |
| `AZURE_PUBLIC_DOMAIN` | Tùy chọn | Tên miền công khai cho Caddy HTTPS (mặc định `se-project-hus.eastasia.cloudapp.azure.com`) |
| `AZURE_VM_SSH_PORT` | Tùy chọn | Cổng SSH của Azure VM (`1..65535`, mặc định `22` nếu bỏ trống) |

---

## 4. Cách chạy CD Mức 1 (Thủ công qua `workflow_dispatch`)

### 4.1. Kích hoạt deploy
1. Mở tab **Actions** trên GitHub repository.
2. Chọn workflow **`CD — Azure Production Deploy`**.
3. Bấm **Run workflow**, nhập `git_ref` (nhánh, tag hoặc commit SHA cần triển khai; mặc định `main`) rồi xác nhận.

### 4.2. Các bước workflow thực hiện trên Azure VM
1. Kiểm tra `docker`, `docker compose`, `git`, `curl` và sự tồn tại của `~/se-project-config/.env` & `~/se-project-config/.env.auth`.
2. Nếu `~/se-project/.git` chưa tồn tại thì clone mới; nếu đã có thì lưu `PREV_SHA` và tag image hiện tại `se-project-app:latest` thành `se-project-app:rollback`.
3. `git fetch --tags --prune origin`, phân giải `git_ref` thành `TARGET_SHA` và checkout detached HEAD.
4. Export `SE_ENV_FILE`, `SE_AUTH_ENV_FILE`, `PUBLIC_DOMAIN` và chạy:
   - `docker compose -f docker-compose.prod.yml build app`
   - `docker compose -f docker-compose.prod.yml up -d --wait db`
   - `docker compose -f docker-compose.prod.yml run --rm --no-deps app python -m database.tools.migrate upgrade`
   - `docker compose -f docker-compose.prod.yml run --rm --no-deps app python -m database.tools.publish_catalogs`
   - `docker compose -f docker-compose.prod.yml up -d --remove-orphans app caddy`
5. **Kiểm tra sức khỏe (Health & Readiness):**
   - Poll tối đa **120 giây** (`40 × 3s`): `GET http://127.0.0.1:8000/health` và `GET http://127.0.0.1:8000/ready/details` (yêu cầu có `"ready": true` và không có `"degraded": true`). Tra cứu HUS hỏng thì `degraded` là `true`, nên bản deploy đó tự quay về bản cũ.
   - Poll tối đa **60 giây** (`20 × 3s`): `GET https://<AZURE_PUBLIC_DOMAIN>/health` để xác nhận Caddy đã cấp/phục vụ HTTPS thành công.
6. Khi cả hai kiểm tra đạt, workflow dọn image rác (`docker image prune -f`).

---

## 5. Tùy chọn nâng lên CD Mức 2 (Tự động deploy từ `main`)

Sau khi vận hành CD Mức 1 ổn định qua nhiều lần deploy, có thể bật deploy tự động cho `main` bằng một trong hai cách trong `.github/workflows/cd-azure.yml`:

- **Cách khuyến nghị (`workflow_run` — chỉ deploy sau khi CI `Codebase checks` xanh 100%):**

```yaml
on:
  workflow_dispatch:
    inputs:
      git_ref:
        description: 'Git branch, tag, or commit SHA to deploy'
        required: true
        default: 'main'
        type: string
  workflow_run:
    workflows: ['Codebase checks']
    types: [completed]
    branches: [main]
```

Thêm điều kiện ở job `deploy-azure`:
```yaml
if: github.event_name == 'workflow_dispatch' || github.event.workflow_run.conclusion == 'success'
```
và đổi `GIT_REF` trong `env:` thành:
```yaml
GIT_REF: ${{ github.event.inputs.git_ref || github.event.workflow_run.head_sha || 'main' }}
```

- **Cách thay thế (`push` trực tiếp vào `main`):** thêm khối `push: { branches: [main] }` vào `on:` và đặt `GIT_REF: ${{ github.event.inputs.git_ref || github.sha }}` trong `env:`. *(Chỉ nên dùng khi Branch Protection trên `main` đã yêu cầu toàn bộ CI checks xanh trước khi merge.)*

---

## 6. Rollback & Xử lý sự cố (Troubleshooting)

### 6.1. Cơ chế Auto-Rollback tích hợp
- Nếu lỗi xảy ra ở bước `build`, `migrate upgrade` hoặc `publish_catalogs`, workflow dừng ngay trước khi thay thế container `app` và `caddy` đang chạy.
- Nếu container mới đã khởi động nhưng **local health/readiness (120s)** hoặc **Caddy HTTPS healthcheck (60s)** thất bại, workflow sẽ tự động:
  1. In **80 dòng log cuối** của `app` và `caddy`.
  2. Khôi phục tag `se-project-app:rollback` → `se-project-app:latest` (nếu có).
  3. Checkout lại `PREV_SHA` (nếu có).
  4. Chạy lại `docker compose -f docker-compose.prod.yml up -d --remove-orphans app caddy` và kết thúc job với mã lỗi `1`.

### 6.2. Rollback thủ công trên Azure VM
Nếu cần quay về phiên bản cụ thể:
- **Cách 1 (Khuyến nghị):** Chạy lại workflow `CD — Azure Production Deploy` với `git_ref` là commit SHA hoặc tag ổn định trước đó.
- **Cách 2 (Trực tiếp qua SSH):**

```bash
cd ~/se-project
export SE_ENV_FILE="$HOME/se-project-config/.env"
export SE_AUTH_ENV_FILE="$HOME/se-project-config/.env.auth"
export PUBLIC_DOMAIN="se-project-hus.eastasia.cloudapp.azure.com"

docker tag se-project-app:rollback se-project-app:latest
docker compose -f docker-compose.prod.yml up -d --remove-orphans app caddy
```

### 6.3. Các lỗi thường gặp & cách kiểm tra
- **Thiếu Secrets (`AZURE_VM_HOST`, `AZURE_VM_USER`, `AZURE_VM_SSH_KEY`):** Kiểm tra lại mục 3 trên GitHub Repository Settings.
- **Lỗi `Required config file ... is missing`:** Xác nhận cả `~/se-project-config/.env` và `~/se-project-config/.env.auth` đều tồn tại và thuộc quyền đọc của user deploy.
- **Lỗi SSH `Host key verification failed`:** Cập nhật lại secret `AZURE_VM_KNOWN_HOSTS` bằng lệnh `ssh-keyscan`.
- **Lỗi local `/ready/details` không trả `"ready": true`:** Kiểm tra kết nối PostgreSQL, trạng thái migration hoặc biến môi trường trong `.env`:
  ```bash
  cd ~/se-project
  export SE_ENV_FILE="$HOME/se-project-config/.env"
  export SE_AUTH_ENV_FILE="$HOME/se-project-config/.env.auth"
  export PUBLIC_DOMAIN="se-project-hus.eastasia.cloudapp.azure.com"
  docker compose -f docker-compose.prod.yml ps
  docker compose -f docker-compose.prod.yml logs --tail=100 app db
  ```
- **Lỗi Caddy HTTPS (`https://<domain>/health` timeout):** Kiểm tra cổng `80/TCP` & `443/TCP` trên Azure NSG, kiểm tra bản ghi DNS trỏ đúng Public IP của VM, và xem log Caddy:
  ```bash
  docker compose -f docker-compose.prod.yml logs --tail=100 caddy
  ```

---

## 7. Nâng cấp `pgvector/pgvector:pg16`, Index HNSW & Warmup cho HUS RAG

- **Chuyển đổi 1 lần từ `postgres:16-alpine` (musl) sang `pgvector/pgvector:pg16` (Debian glibc) trên volume `se_prod_pgdata` hiện có:**
  1. Sao lưu trước khi chuyển image: `docker compose -f docker-compose.prod.yml exec -T db pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB" > ~/se-backup-pre-pgvector.sql`.
  2. Chạy deploy bình thường (`db` chuyển sang `pgvector/pgvector:pg16`), sau đó làm mới collation để tránh lệch musl/glibc:
     ```bash
     docker compose -f docker-compose.prod.yml exec -T db psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "REINDEX DATABASE \"$POSTGRES_DB\"; ALTER DATABASE \"$POSTGRES_DB\" REFRESH COLLATION VERSION; CREATE EXTENSION IF NOT EXISTS vector;"
     ```
- **Index `1,818` chunks F1+F3 (1024d + HNSW cosine) tách khỏi luồng SSH deploy:**
  - Không chạy index đồng bộ trong `cd-azure.yml` để tránh timeout SSH khi dùng Gemini Free Tier (`100 embed/phút`). Khi chưa index xong, `HUSHybridRetriever` tự degrade an toàn sang BM25.
  - Chạy lệnh idempotent (có tự động backoff `429` và tạo HNSW cosine index):
    ```bash
    docker compose -f docker-compose.prod.yml run --rm -T --no-deps app python -X utf8 -m tools.index_hus_pgvector
    ```
- **Warmup khi khởi động trên Azure VM:** Mã nguồn mặc định `HUS_WARMUP_ON_STARTUP=true` (~1–2s khi boot, không gọi API LLM) để request chat đầu tiên trên VM không bị trễ lạnh (`tests/conftest.py` tự tắt về `false` khi chạy unit test). Nếu cần giảm thời gian boot cục bộ, có thể đặt `HUS_WARMUP_ON_STARTUP=false` trong `.env`.

---

## 8. Bảo mật Origin & Giới hạn bề mặt công khai (Production Hardening)

- **Tắt tài liệu API công khai ở production:** Khi `APP_ENV=production`, `app/main.py` tự động tắt `/docs`, `/redoc` và `/openapi.json` (`docs_url=None`, `redoc_url=None`, `openapi_url=None`; bản demo `app/hus/demo.py` cũng tắt cả 3).
- **Chặn endpoint nội bộ & chỉ nhận traffic qua Cloudflare tại Caddy (`deploy/Caddyfile`):**
  - `@non_cloudflare` chỉ chấp nhận `remote_ip` thuộc 15 dải IPv4 + 7 dải IPv6 chính thức của Cloudflare và `abort` mọi kết nối trực tiếp bỏ qua Cloudflare.
  - `@blocked_public` trả `404` cho `/docs`, `/docs/*`, `/redoc`, `/redoc/*`, `/openapi.json` và `/ready/details` từ bên ngoài (endpoint `http://127.0.0.1:8000/ready/details` vẫn hoạt động nội bộ trên loopback cho healthcheck CD).
- **Tường lửa `iptables` mức host cho Docker (`DOCKER-USER`):** Chạy 1 lần trên Azure VM để lọc cổng `80/443` ở tầng mạng (chỉ cho phép 15 dải IPv4 Cloudflare qua chuỗi `CF-ORIGIN-GUARD`, không đụng chuỗi `INPUT` hay SSH cổng `22`, và tự kích hoạt lại sau reboot qua `systemd`):
  ```bash
  cd ~/se-project
  sudo bash scripts/apply_cloudflare_firewall.sh --install-systemd
  ```
- **Tùy chọn siết thêm Azure NSG:** Có thể giới hạn inbound rule cổng `80/TCP` và `443/TCP` trong Azure Network Security Group về đúng danh sách dải IPv4 của Cloudflare (vẫn giữ rule SSH riêng cho quản trị/CD).
