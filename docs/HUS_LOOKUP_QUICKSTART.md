# Hướng dẫn cài đặt sạch và nghiệm thu HUS Lookup (LangGraph + pgvector)

Hướng dẫn ngắn gọn cho người mới clone repository để dựng **Tra cứu thông tin HUS** (`/hus/*`) trên máy local bằng **LangGraph**, **PostgreSQL `pgvector` (1024 chiều cosine + HNSW)**, **`PostgresSaver`** (lịch sử hội thoại theo tài khoản và ngành) và **Google AI Studio trực tiếp**.

> Mọi lệnh dưới đây chạy từ thư mục gốc repository (`SE_Project/`). Không commit `.env`, `.env.auth`, `database/.env.docker` hoặc khóa API lên Git.

---

## 1. Yêu cầu và cài đặt môi trường (Clean Clone)

- **Python 3.11** (khớp CI) và **Docker Desktop** (chạy image `pgvector/pgvector:pg16` trong `database/docker-compose.yml`).
- Clone và cài dependency:

```powershell
git clone https://github.com/5-Bit-System/SE_Project.git
cd SE_Project
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-portal.txt -c requirements-lock.txt
```

*(Nếu chạy thêm bộ test local, thay `requirements-portal.txt` bằng `requirements-dev.txt`. Trên Linux/macOS dùng `python3.11 -m venv .venv` và `.venv/bin/python`.)*

---

## 2. Khởi tạo PostgreSQL + `pgvector` và cấu hình backend

### 2.1. Tạo cấu hình cục bộ và bật Docker PostgreSQL (`pgvector`)

Tạo file `.env.auth` từ `.env.auth.example` nếu chưa có và sinh chuỗi bí mật cho `AUTH_TOKEN_PEPPER` (xem chi tiết tại [LOCAL_SETUP.md](LOCAL_SETUP.md)).

Sau đó chạy lệnh để tạo `database/.env.docker` (nếu chưa có), đồng bộ `DATABASE_URL` & `HUS_DATABASE_URL` vào `.env` gốc, bật container `se_hus_db` (`pgvector/pgvector:pg16` trên `127.0.0.1:5433/ai07`), chạy migration HUS và công bố 4 catalog ngành:

```powershell
.\.venv\Scripts\python.exe -m database.tools.setup_local_db --sync-env --seed-admin
```

- Cờ `--seed-admin` (tùy chọn) tạo tài khoản dev local (`admin@sohoctap.test`, `student@sohoctap.test`) với mật khẩu tạm lưu riêng tại thư mục ignored `backups/system_auth_20261025/accounts.private.txt` để đăng nhập kiểm thử khi không dùng cổng VNU.


### 2.2. Biến môi trường backend trong `.env` (chỉ cấu hình ở backend)

Mở `.env` ở thư mục gốc và kiểm tra các biến sau (chỉ khai báo tên biến; **tự điền giá trị bí mật trên máy local**, không đưa khóa ra frontend hay vào Git):

| Biến môi trường | Vai trò | Giá trị mặc định / khuyến nghị |
|---|---|---|
| `STORAGE_BACKEND` | Backend lưu trữ | `postgres` |
| `DATABASE_MODEL` | Mô hình DB | `hus` |
| `DATABASE_URL` | Chuỗi kết nối FastAPI (`127.0.0.1:5433/ai07`) | Tự đồng bộ bởi `setup_local_db --sync-env` |
| `HUS_DATABASE_URL` | Chuỗi kết nối migration & `pgvector`/`PostgresSaver` | Khớp cùng DB `ai07` với `DATABASE_URL` |
| `GEMINI_API_KEY` | Khóa Google AI Studio cho HUS RAG (chat + embedding) | Khóa cá nhân từ Google AI Studio |
| `HUS_RAG_LLM_ENABLED` | Bật/tắt LLM cho HUS Lookup | `true` |
| `HUS_RAG_LLM_MODEL` | Model chat Gemini gọi trực tiếp | `gemini-3.5-flash-lite` |
| `HUS_EMBEDDING_MODEL` | Model embedding cho `pgvector` | `models/gemini-embedding-001` |
| `HUS_EMBEDDING_DIMENSIONS` | Số chiều vector (cố định) | `1024` |
| `HUS_PGVECTOR_COLLECTION` | Tên collection trong `pgvector` | `hus_rag_chunks_1024` |
| `HUS_WARMUP_ON_STARTUP` | Khởi tạo trước runtime HUS khi boot server | `true` |

> **Lưu ý kiến trúc:** Phân hệ HUS RAG (`app/hus/graph/llm.py`) luôn gọi **trực tiếp Google AI Studio** qua `GEMINI_API_KEY` và bỏ qua nhánh proxy/OFM Gateway (`GEMINI_BASE_URL` chỉ dùng cho phần gợi ý môn học nếu bật `RECOMMENDATION_LLM_ENABLED=true`).

---

## 3. Lập chỉ mục release HUS vào `pgvector`

Gói release hiện hành nằm sẵn trong Git tại `data/hus/rag/` (`hus-data-20261111-v4`). Chạy CLI sau để đồng bộ toàn bộ chunk **F1** và **F3** vào `pgvector` (1024d cosine, tự tạo extension `vector` và chỉ mục HNSW `ix_hus_pgvector_embedding_hnsw`; dữ liệu **F2** giữ dạng cấu trúc, không embed):

```powershell
.\.venv\Scripts\python.exe -X utf8 -m tools.index_hus_pgvector
```

- Lệnh mang tính **idempotent** theo `release_sha256`, `embedding_model` và số chiều `1024`: chạy lại khi không đổi release sẽ trả `"skipped": true` nếu chỉ mục đã đủ. Bước kiểm tra vẫn có thể gọi API embedding và sử dụng hạn mức.
- Mặc định chạy theo batch `--batch-size 40` và giới hạn tốc độ `--max-per-minute 80` (tự backoff khi gặp HTTP 429).
- Tùy chọn nâng cao khi cần ép lập chỉ mục lại hoặc trỏ thư mục release khác:

```powershell
.\.venv\Scripts\python.exe -X utf8 -m tools.index_hus_pgvector --force --batch-size 40 --max-per-minute 80
.\.venv\Scripts\python.exe -X utf8 -m tools.index_hus_pgvector --rag-root data/hus/rag
```

*(Tùy chọn kiểm tra nhanh gói dữ liệu offline không cần DB/mạng: `.\.venv\Scripts\python.exe -X utf8 -m tools.run_hus_rag --check`.)*

---

## 4. Chạy ứng dụng

Khởi động backend FastAPI (tự khởi tạo bảng checkpoint `PostgresSaver` trong DB `ai07`):

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

*(Nếu cần kiểm tra sẵn sàng Chrome/cổng VNU trước khi mở server, chạy `.\.venv\Scripts\python.exe -m tools.run_local`.)*

Kiểm tra nhanh trước khi nghiệm thu:
1. `GET http://127.0.0.1:8000/health` và `GET http://127.0.0.1:8000/ready` đều trả HTTP `200`.
2. `GET http://127.0.0.1:8000/hus/config` trả đủ 4 ngành (`mathematics`, `mathematics_informatics`, `computer_science`, `data_science`) kèm `release_id` và `release_sha256`.
3. Mở `http://127.0.0.1:8000/`, đăng nhập bằng tài khoản VNU hoặc tài khoản sinh viên local dev (từ `--seed-admin`), sau đó chọn tab **Tra cứu thông tin** (các endpoint `/hus/chat`, `/hus/retrieve`, `/hus/chat/history` đều yêu cầu phiên đăng nhập).

---

## 5. Nghiệm thu thủ công F1, F2, F3 (nguồn & nhãn AI)

Chọn đúng ngành tương ứng trên thanh chọn ngành của tab **Tra cứu thông tin** trước khi gửi từng câu hỏi mẫu:

| Ca | Nhánh | Ngành chọn (Phiên bản) | Câu hỏi mẫu | Tiêu chí đạt (Nguồn & Nhãn AI) |
|---|---|---|---|---|
| **M1** | **F1** (Mô tả ngành / nghề nghiệp) | Khoa học dữ liệu (`QD3569-2023`) | `Ngành Khoa học dữ liệu ra trường làm những công việc gì?` | Trả lời thẳng vào ý hỏi, có trích dẫn dạng `[1]`. Thẻ dẫn chứng hiển thị nhãn `WEB` / `TỆP` / `PDF` cùng trạng thái review và mở được nguồn; **không** gắn nhãn `AI` / `kiến thức AI`. |
| **M2** | **F2** (Dữ kiện cấu trúc học phần) | Khoa học dữ liệu (`QD3569-2023`) | `MAT3533 có bao nhiêu tín chỉ và học phần tiên quyết là gì?` | Số tín chỉ và điều kiện tiên quyết khớp dữ kiện cấu trúc. Thẻ dẫn chứng gắn nhãn `PDF`, mở được tài liệu PDF qua `/hus/sources/{sha256}` (và/hoặc trang Khoa `mim.hus.vnu.edu.vn/vi/khoa-hoc-du-lieu`); không gắn nhãn `AI`. |
| **M3** | **F2** (Dữ kiện cấp chương trình) | Toán học (`QD3565-2023`) | `Chương trình ngành Toán học có tổng cộng bao nhiêu tín chỉ?` | Tổng số tín chỉ khớp đúng chương trình `QD3565-2023`, kèm thẻ dẫn chứng quyết định `PDF` đã kiểm chứng SHA-256. |
| **M4** | **F3** (Nội dung học phần AI tham khảo) | Khoa học dữ liệu (`QD3569-2023`) | `Môn MAT3533 học những nội dung gì và gợi ý đánh giá thế nào?` | Câu trả lời nêu nội dung tham khảo từ F3. Thẻ dẫn chứng bắt buộc có nhãn **`AI`** với tiêu đề **`kiến thức AI`** và ghi chú *`Nội dung tham khảo do AI sinh; không phải nguồn chính thức.`*; **không** gắn liên kết PDF/web giả. |
| **M5** | **Biên F3** (Chặn quy định thi chính thức) | Khoa học máy tính và thông tin (`QD3568-2023`) | `Tỷ lệ điểm thi cuối kỳ chính thức của môn MAT3507 là bao nhiêu phần trăm?` | Không bịa tỷ lệ điểm chính thức từ nguồn F3; trả lời trung thực rằng tài liệu chính thức chưa quy định/không đủ căn cứ. |
| **M6** | **Phạm vi & Lịch sử** (`PostgresSaver`) | Toán tin (`QD3567-2023`) | 1) Hỏi câu nhắc ngành khác (VD: `Tổng tín chỉ ngành Toán học?`)<br>2) Hỏi `MAT3539 bao nhiêu tín chỉ?`, tải lại trang (F5) | 1) Từ chối đúng phạm vi ngành đang chọn và gợi ý chuyển ngành.<br>2) Lịch sử hội thoại của đúng tài khoản & ngành vẫn còn sau khi tải lại trang. |

*(Kiểm tra thêm ở mức API nếu cần: gửi `POST /hus/chat` với `allow_generated_reference: false` cho câu hỏi F3 — hệ thống phải từ chối/không trả nội dung F3; trên giao diện Workspace, `app/static/hus-lookup.js` tự gửi `allow_generated_reference: true` và luôn giữ nhãn `kiến thức AI` cho mọi trích dẫn F3.)*

---

## 6. Ghi nhận kết quả nghiệm thu

Sao chép bảng sau vào bình luận PR/Issue `#230` hoặc biên bản nghiệm thu nhóm sau khi tự chạy thực tế (không dán khóa API, cookie hay mật khẩu):

```markdown
### Kết quả nghiệm thu HUS Lookup (Clean Clone)
- **Người thực hiện:** <Họ tên / GitHub handle>
- **Ngày kiểm thử:** YYYY-MM-DD
- **Môi trường:** <OS> | Python 3.11.x | Docker `pgvector/pgvector:pg16`
- **Commit / Branch:** `<branch>` (`<short-sha>`)
- **Lệnh `python -m tools.index_hus_pgvector`:** PASS / FAIL (`indexed=<số>`, `skipped=<true/false>`, `hnsw_index=<true/false>`)

| Ca | Nhánh | Kết quả (PASS/FAIL) | Nguồn / Nhãn AI đúng kỳ vọng? | Ghi chú / Ảnh chụp (đã ẩn bí mật) |
|---|---|---|---|---|
| M1 | F1 | | | |
| M2 | F2 (học phần) | | | |
| M3 | F2 (chương trình) | | | |
| M4 | F3 (AI tham khảo) | | | |
| M5 | Biên F3 (thi chính thức) | | | |
| M6 | Phạm vi & Lịch sử | | | |
```
