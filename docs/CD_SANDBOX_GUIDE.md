# Hướng dẫn CD Sandbox cho Standalone HUS RAG (`free.nodaroo.com`)

Tài liệu này hướng dẫn cấu hình và vận hành workflow [`.github/workflows/cd-rag-sandbox.yml`](../.github/workflows/cd-rag-sandbox.yml) để triển khai tự động (CD) bản demo **Standalone HUS RAG** lên container miễn phí (ví dụ `free.nodaroo.com`).

---

## 1. Phạm vi & 3 nguyên tắc an toàn bắt buộc

- **Phạm vi:** Chỉ triển khai và chạy dịch vụ **Standalone HUS RAG** (`python -X utf8 -m tools.run_hus_rag --port 8011`) ở chế độ offline/sandbox (`PYTHON_DOTENV_DISABLED=1`).
- **3 nguyên tắc an toàn bắt buộc:**
  1. **Không** chép `.env`, `.env.auth`, hoặc bất kỳ file chứa bí mật cục bộ nào lên `free.nodaroo.com`.
  2. **Không** đưa thông tin đăng nhập VNU (`daotao.vnu.edu.vn`), dữ liệu bảng điểm sinh viên, hoặc cơ sở dữ liệu thật lên môi trường sandbox công cộng.
  3. **Không** cấu hình API key trả phí (Gemini/OpenAI/...) trên container sandbox; luôn giữ `PYTHON_DOTENV_DISABLED=1` để chạy hoàn toàn bằng tri thức HUS cục bộ.

---

## 2. Chuẩn bị 1 lần trên container `free.nodaroo.com`

### 2.1. Cài gói hệ thống (Ubuntu/Debian)

```bash
sudo apt-get update
sudo apt-get install -y git curl openssh-server python3.11 python3.11-venv
sudo service ssh start
```

### 2.2. Tạo SSH deploy key riêng cho GitHub Actions

Chạy trên máy cá nhân (hoặc trong container rồi xóa private key khỏi container):

```bash
ssh-keygen -t ed25519 -C "github-actions-cd-rag-sandbox" -f ./sandbox_deploy_key -N ""
```

- Thêm nội dung `./sandbox_deploy_key.pub` vào `~/.ssh/authorized_keys` trên container (`chmod 700 ~/.ssh && chmod 600 ~/.ssh/authorized_keys`).
- Lưu nội dung private key `./sandbox_deploy_key` vào GitHub Secret `SANDBOX_SSH_KEY`, sau đó xóa bản sao tạm trên máy nếu không cần giữ.
- (Khuyến nghị) Lấy `known_hosts` của container để ghim host key vào `SANDBOX_KNOWN_HOSTS`:

```bash
ssh-keyscan -p <SSH_PORT> <SANDBOX_HOST>
```

### 2.3. Kết nối Tailscale (khi container không có IP SSH công khai)

```bash
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up --ssh
tailscale ip -4
```

Ghi lại địa chỉ IP Tailscale (`100.x.y.z`) để điền vào `SANDBOX_HOST`, và tạo OAuth Client trên Tailscale Admin Console gắn tag `tag:ci` để điền `TS_OAUTH_CLIENT_ID` và `TS_OAUTH_SECRET`.

### 2.4. Mở URL công khai bằng Cloudflare Quick Tunnel

```bash
cloudflared tunnel --url http://127.0.0.1:8011
```

Cloudflare sẽ cấp một URL tạm `https://<random>.trycloudflare.com` trỏ vào cổng loopback `127.0.0.1:8011` của `tools.run_hus_rag`.

---

## 3. Bảng GitHub Repository Secrets cần thêm

Vào **GitHub Repo → Settings → Secrets and variables → Actions → New repository secret**:

| Secret | Bắt buộc | Mô tả |
| --- | :---: | --- |
| `SANDBOX_HOST` | Có | IP hoặc hostname SSH của container (hoặc Tailscale IP `100.x.y.z`) |
| `SANDBOX_USER` | Có | Tên user SSH trên container (ví dụ `ubuntu` hoặc `root`) |
| `SANDBOX_SSH_KEY` | Có | Nội dung private key Ed25519 dùng riêng cho deploy |
| `SANDBOX_SSH_PORT` | Tùy chọn | Cổng SSH (mặc định `22` nếu bỏ trống) |
| `SANDBOX_KNOWN_HOSTS` | Tùy chọn | Kết quả `ssh-keyscan` để bật `StrictHostKeyChecking=yes` |
| `TS_OAUTH_CLIENT_ID` | Tùy chọn | Tailscale OAuth Client ID (cần đi kèm `TS_OAUTH_SECRET`) |
| `TS_OAUTH_SECRET` | Tùy chọn | Tailscale OAuth Client Secret (gắn `tag:ci`) |

---

## 4. Cách chạy CD Mức 1 (Thủ công) & Kiểm chứng

### 4.1. Chạy workflow

1. Mở tab **Actions** trên GitHub repository.
2. Chọn workflow **`CD — Standalone HUS RAG Sandbox`**.
3. Bấm **Run workflow**, chọn:
   - `git_ref`: nhánh, tag hoặc commit SHA cần deploy (mặc định `main`).
   - `port`: cổng loopback cho `tools.run_hus_rag` (mặc định `8011`).

### 4.2. Kiểm chứng healthcheck & auto-rollback

- **Pre-restart gate:** Trước khi tắt tiến trình cũ, workflow chạy `python -X utf8 -m tools.run_hus_rag --check`. Nếu kiểm tra thất bại, repo được trả về `PREV_SHA` và dịch vụ đang chạy **không bị dừng**.
- **Healthcheck sau khởi động (tối đa 45 giây):** Kiểm tra đồng thời:
  - `GET http://127.0.0.1:<port>/hus/config` chứa `"release_id"`.
  - `GET http://127.0.0.1:<port>/` trả HTTP 200.
- **Auto-rollback:** Nếu healthcheck thất bại, workflow in 50 dòng cuối của `~/se-project-rag/rag.log`, dừng tiến trình lỗi, checkout lại `PREV_SHA` (nếu có) và khởi động lại bản trước đó, rồi kết thúc với mã lỗi `1`.

---

## 5. Cách nâng lên CD Mức 2 (Tự động sau khi CI xanh trên `main`)

Sau khi chạy CD Mức 1 ổn định **3–5 lần liên tiếp**, có thể kích hoạt tự động deploy mỗi khi workflow `Codebase checks` xanh trên `main` bằng cách bổ sung khối `workflow_run` vào `on:` trong `.github/workflows/cd-rag-sandbox.yml`:

```yaml
on:
  workflow_dispatch:
    inputs:
      git_ref:
        description: 'Git branch, tag, or commit SHA to deploy'
        required: true
        default: 'main'
        type: string
      port:
        description: 'Loopback port for tools.run_hus_rag'
        required: true
        default: '8011'
        type: string
  workflow_run:
    workflows: ['Codebase checks']
    types: [completed]
    branches: [main]
```

Khi bật `workflow_run`:
- Thêm điều kiện ở job `deploy-sandbox`:
  `if: github.event_name == 'workflow_dispatch' || github.event.workflow_run.conclusion == 'success'`
- Dùng biểu thức fallback cho `GIT_REF` và `APP_PORT` trong `env:`:
  - `GIT_REF: ${{ github.event.inputs.git_ref || github.event.workflow_run.head_sha || 'main' }}`
  - `APP_PORT: ${{ github.event.inputs.port || '8011' }}`
