# Hướng dẫn Deploy `SE_Project` lên Server Production cho Cả Nhóm

> **Địa chỉ web live:** https://se-project-hus.app/  
> **Workflow CD:** [`.github/workflows/cd-azure.yml`](../.github/workflows/cd-azure.yml) (**CD — Azure Production Deploy**)

---

## 1. Tổng quan nhanh

Hệ thống `SE_Project` đã được cấu hình pipeline **CD Level 1** trên GitHub Actions (chạy Docker + PostgreSQL + Playwright Chrome + Caddy HTTPS trên Azure VM).

**Luồng làm việc chuẩn của cả nhóm:**

```text
Tạo nhánh mới -> Mở PR vào main -> 5/5 CI xanh -> Merge commit vào main -> Bấm Run workflow Deploy
```

- Thành viên trong nhóm **KHÔNG cần SSH**, **KHÔNG cần file `.pem`**, và **KHÔNG cần biết mật khẩu server**.
- Lưu ý: hiện tại **chưa tự động deploy** khi vừa merge vào `main`; sau khi merge xong cần bấm chạy tay workflow **CD — Azure Production Deploy** (mất khoảng 30–60 giây).

---

## 2. Bước 1 — Đưa code lên nhánh `main` đúng chuẩn

Nhánh `main` đã bật Branch Protection, không ai được push trực tiếp. Mọi thay đổi đều đi qua Pull Request:

1. **Tạo nhánh từ `main` mới nhất:**
   ```bash
   git checkout main
   git pull origin main
   git checkout -b feat/ten-tinh-nang
   ```
2. **Commit sạch sẽ (tuyệt đối không đưa bí mật lên Git):**
   - Không commit `.env`, `.env.auth`, `*.pem`, `*.key` hay dữ liệu nhạy cảm.
   - Chạy kiểm tra cục bộ trước khi push (tối thiểu `ruff check .` và test liên quan).
3. **Mở Pull Request vào `main` và đợi CI xanh 100%:**
   - Bắt buộc **toàn bộ 5 job** trong `Codebase checks` phải đạt `success`:
     `offline` | `postgres` | `hus_postgres` | `rag_demo` | `admin_console`
4. **Merge vào `main` bằng `Create a merge commit`:**
   - Không dùng Squash hay Rebase merge để giữ nguyên lịch sử commit của tác giả.
   - Sau khi merge, kiểm tra lại workflow `Codebase checks` chạy trên `main` cũng xanh 100%.

---

## 3. Bước 2 — Bấm Deploy lên https://se-project-hus.app/ (Level 1)

Bạn có thể chọn **1 trong 2 cách** sau:

### Cách 1: Trên giao diện web GitHub (Khuyên dùng)
1. Vào repo trên GitHub → chọn tab **Actions**.
2. Ở menu bên trái, chọn **CD — Azure Production Deploy**.
3. Bấm nút **Run workflow** (góc phải phía trên danh sách các lần chạy).
4. Để nguyên **`Use workflow from: Branch: main`** và ô **`git_ref`**: `main`.
5. Bấm **Run workflow** màu xanh và đợi khoảng **30–60 giây** đến khi hiện dấu tích xanh.

### Cách 2: Dùng GitHub CLI (`gh`) trong terminal
```bash
# Kích hoạt deploy bản mới nhất trên main
gh workflow run cd-azure.yml -f git_ref=main

# Xem trạng thái các lần deploy gần nhất
gh run list --workflow cd-azure.yml --limit 3
```

---

## 4. Hệ thống tự động làm gì khi bạn bấm Deploy?

Khi **CD — Azure Production Deploy** chạy, GitHub Actions tự thực hiện toàn bộ quy trình an toàn trên server:

1. Kết nối SSH vào Azure VM bằng deploy key riêng lưu trong GitHub Secrets.
2. Lưu tag rollback (`se-project-app:rollback`) và commit hiện tại (`PREV_SHA`) để phòng sự cố.
3. Kéo code tại `git_ref` được chọn (`main`).
4. Build Docker image mới (`se-project-app:latest`, cài sẵn Python 3.11 + Playwright Google Chrome).
5. Bật database PostgreSQL (`db`) và chạy lần lượt:
   - `python -m database.tools.migrate upgrade`
   - `python -m database.tools.publish_catalogs`
6. Khởi động lại container `app` và `caddy` (tự động duy trì SSL HTTPS cho `se-project-hus.app`).
7. Kiểm tra sức khỏe dịch vụ (`/health`, `/ready/details`, và `https://se-project-hus.app/health`).
8. **Auto-rollback:** Nếu bất kỳ bước kiểm tra nào thất bại, server tự quay về phiên bản và image cũ để website không bị sập.

---

## 5. Bước 3 — Kiểm tra nhanh sau khi Deploy

Sau khi workflow báo thành công, kiểm tra nhanh 3 địa chỉ sau trên trình duyệt:

| Mục kiểm tra | URL | Kết quả đạt yêu cầu |
|---|---|---|
| Giao diện chính | https://se-project-hus.app/ | Tải đầy đủ giao diện Sổ học tập |
| Healthcheck | https://se-project-hus.app/health | Trả về `{"status":"ok"}` |
| Readiness chi tiết | https://se-project-hus.app/ready/details | `"ready": true` (`storage`, `auth`, `hus_rag`, `llm` đều `true`) |

### Lưu ý quan trọng khi test đăng nhập **Sinh viên VNU**
- Ở ô **Tài khoản VNU**, chỉ nhập **mã sinh viên thuần** (ví dụ: `23001953`).
- **KHÔNG nhập đuôi `@hus.edu.vn`** (ví dụ `23001953@hus.edu.vn`), nếu nhập email hoặc trình duyệt tự điền autofill email thì cổng `daotao.vnu.edu.vn` sẽ từ chối và API `/auth/vnu` trả về lỗi `401`.

---

## 6. Xử lý sự cố & Rollback nhanh

- **Nếu workflow báo đỏ:** Mở lần chạy bị lỗi trong tab **Actions** → xem bước **Deploy to Azure VM over SSH...** để đọc log chi tiết; hệ thống đã tự giữ/khôi phục bản ổn định trước đó nếu bước healthcheck thất bại.
- **Nếu cần rollback thủ công về một commit ổn định trước đó:**
  1. Lấy mã commit SHA ổn định trên `main` (ví dụ `2f03b07`).
  2. Vào **Actions → CD — Azure Production Deploy → Run workflow**.
  3. Nhập commit SHA đó vào ô **`git_ref`** rồi bấm **Run workflow**.
- **Bảo mật & Cấu hình server (dành cho quản trị viên):**
  - Tuyệt đối không đưa `.env`, `.env.auth` hoặc khóa SSH lên repository.
  - Khi cần thay đổi biến môi trường server (`GEMINI_API_KEY`, `HUS_WARMUP_ON_STARTUP=true`, cấu hình SMTP, Secrets...), nâng cấp DB sang `pgvector/pgvector:pg16`, hoặc chạy `tools.index_hus_pgvector` (tạo chỉ mục HNSW 1024d tách riêng khỏi luồng deploy SSH), xem hướng dẫn quản trị chi tiết tại [`CD_AZURE_GUIDE.md`](CD_AZURE_GUIDE.md).
