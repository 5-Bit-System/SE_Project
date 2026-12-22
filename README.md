# SE_Project — Explainable Course Recommender (AI-07)

Ứng dụng web giúp sinh viên xem tiến độ học tập, xác định các môn đủ điều kiện và nhận gợi ý môn học có giải thích. Backend dùng FastAPI, giao diện HTML/CSS/JavaScript tĩnh và runtime đọc catalog HUS từ PostgreSQL (Neon hoặc Docker tùy cấu hình).

## Trạng thái hiện tại

- Runtime dùng database HUS `ai07` theo `DATABASE_URL`. Khuyên dùng **PostgreSQL Docker local** (`127.0.0.1:5433`, container `se_hus_db`) để đạt tốc độ phản hồi nhanh và ổn định; có thể khởi tạo nhanh bằng một lệnh `python -m database.tools.setup_local_db --sync-env` (xem chi tiết tại [docs/LOCAL_SETUP.md](docs/LOCAL_SETUP.md)). Neon cloud vẫn được hỗ trợ tùy cấu hình.
- Có bốn catalog HUS: Toán học, Toán tin, Khoa học máy tính và thông tin, và Khoa học dữ liệu. Snapshot hiện có lần lượt 65, 67, 90 và 68 học phần; 174 mã học phần dùng chung tạo thành 290 membership trong các chương trình. Catalog được giữ theo revision và công bố cùng một transaction.
- Catalog hiện mang trạng thái `draft_unverified`: import thành công không đồng nghĩa nguồn PDF hoặc quy định học vụ đã được xác minh. Điều kiện tiên quyết chưa rõ sẽ khóa môn liên quan.
- Sinh viên đăng nhập trực tiếp bằng tài khoản cổng đào tạo VNU; admin dùng tài khoản/mật khẩu riêng. Không cần đăng ký email cá nhân. Bảng điểm nguồn được lưu theo tài khoản đã xác minh; giao diện nhập điểm thủ công đã được gỡ.
- Database legacy và volume cũ được giữ riêng để rollback. Hướng dẫn cutover và rollback nằm trong [database/HUS_RUNTIME.md](database/HUS_RUNTIME.md).

## Chức năng hiện có

- Xem hồ sơ, bảng điểm và thống kê mô tả từ nguồn VNU; giữ nguyên các lượt học và điểm nguồn.
- Lấy hồ sơ và bảng điểm mới từ VNU khi đăng nhập; giữ dữ liệu đã lưu nếu lần lấy nguồn mới gặp lỗi.
- Quản trị viên quản lý tài khoản/quyền/trạng thái, không mặc định xem bảng điểm người khác.
- Tab **Tra cứu thông tin** trong Workspace dùng các route `/hus/*` (LangGraph + `pgvector` 1024d + `PostgresSaver`) để hỏi đáp về ngành, chương trình và học phần. Lịch sử chat gắn với tài khoản và ngành; xem hướng dẫn cài đặt sạch, lập chỉ mục và nghiệm thu tại [docs/HUS_LOOKUP_QUICKSTART.md](docs/HUS_LOOKUP_QUICKSTART.md).
- Admin console có dashboard vận hành, preview tư vấn bằng hồ sơ tổng hợp, quản lý revision chương trình đào tạo, kiểm duyệt tài liệu học thuật, thông báo học vụ và audit log. Các thao tác quản trị yêu cầu phiên admin.
- Review tài liệu được khôi phục từ snapshot chỉ khi khớp đúng phiên bản và chưa có quyết định trong DB. Xem [policy khôi phục review và công cụ sửa phân loại dữ liệu cũ](docs/DOCUMENT_REVIEW_RESTORE_POLICY.md), gồm giới hạn snapshot cũ thiếu fingerprint và chế độ xem trước trước khi cập nhật.
- Backend tính eligibility, progress, recommendation và advisor được giữ; luồng cá nhân từ VNU còn chờ completeness, mapping chương trình và chính sách học vụ được xác minh. Giao diện chưa mở kết quả học vụ khi thiếu các điều kiện này.

Các gợi ý không xác nhận môn có được mở trong một học kỳ cụ thể hay không. Hệ thống không xếp lịch học, xử lý xung đột lớp hoặc chứng nhận quy định chính thức của trường.

## Giới hạn và phạm vi chưa triển khai

- Đã có đăng nhập VNU qua connector, phiên app trong DB, lưu/cập nhật bảng điểm và đăng nhập admin riêng. Chưa tích hợp OAuth/SSO chính thức hoặc OCR bảng điểm.
- API cá nhân dùng `/me/profile`; các `/profiles/...` legacy đã đóng với 410. Không có tự động đồng bộ VNU hằng tuần.
- `data/curricula/` chỉ giữ một mẫu metadata Khoa học dữ liệu 2022; mẫu này không phải nguồn catalog runtime và không đủ để seed bốn catalog.
- `database/data/hus_source.json` là nguồn catalog HUS dùng bởi publisher. Không chứa hồ sơ sinh viên.
- Không có tự động fallback sang JSON khi PostgreSQL lỗi. Muốn dùng JSON phải chọn rõ backend và cung cấp bộ catalog phù hợp.

Xem [lưu nhiều kế hoạch học kỳ](docs/SEMESTER_PLANS.md) trong tab Gợi ý kỳ tới.

## Chạy và kiểm thử demo HUS RAG độc lập

Demo F1/F2/F3 trên bốn ngành chạy độc lập từ source và dữ liệu có trong Git. Không cần tài
khoản, PostgreSQL/Docker, `.env`, API key, Gemini/9Router hoặc vector model.
Dùng Windows64-bit/Python3.11 và venv riêng. Ví dụ PowerShell:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-rag.txt -c requirements-lock.txt
.\.venv\Scripts\python.exe -X utf8 -m tools.run_hus_rag --check
.\.venv\Scripts\python.exe -X utf8 -m tools.run_hus_rag
```

Mở <http://127.0.0.1:8011/> trên máy vừa chạy. `--check` kiểm 20 ca API, danh mục và nguồn
với provider bị chặn rồi thoát; không cần pytest/Playwright. Profile mặc định
v4/lexical/LLMoff; F3 giữ nhãn AI và opt-in riêng. Xem [quickstart Windows 64-bit/Python 3.11](docs/HUS_RAG_QUICKSTART.md)
và [tiến độ/các bước tiếp theo](docs/RAG_PROGRESS_AND_NEXT_PLAN.md).
Tài liệu trình bày đồ án: [báo cáo phân hệ RAG–LLM](docs/HUS_RAG_PROJECT_REPORT.md)
và [kịch bản demo5–7phút](docs/HUS_RAG_MANUAL_DEMO.md). Phần review nhóm và ghi
nhận thành viên khác cài thử đang có chỗ điền riêng, chưa được tự xác nhận.
Muốn dùng **Gemini thật**, xem phần [bật key trên backend](docs/HUS_RAG_QUICKSTART.md#2-bật-gemini-thật-trên-backend--tùy-chọn):
chạy `python -m tools.run_hus_llm` bằng Python trong `.venv` để đọc key backend đã lưu. Launcher
`tools.run_hus_rag` luôn tắt LLM; không cần sửa file mẫu hoặc đưa key vào frontend.
Profile Gemini tự dùng LLM, không cần tick diễn đạt; F3 cần quyền tham khảo AI riêng.
Muốn hybrid v4, dùng Python của `.venv-hybrid` với
`-m tools.run_hus_llm --retrieval hybrid`; chạy thêm `--check` để kiểm offline
đúng index/hai nhánh trước. Model/cache/Chroma binary cần chuẩn bị riêng trên máy
khác; xem [hướng dẫn hybrid](docs/HUS_RAG_QUICKSTART.md#chạy-hybrid-bm25--chromadb-với-v4).
Khi Gemini trả HTTP 429, tiến trình demo dùng RAG offline đến khi khởi động lại.
Các lỗi khác được báo qua API. Workflow `hus-rag.yml` chạy `--check` trên Windows
64-bit/Python 3.11. Xem [hướng dẫn vận hành HUS LLM](docs/HUS_LLM_OPERATIONS.md).

[Bộ30 câu đã kiểm Google](docs/RAG_STUDENT_CONTENT_30_LIVE_2026_11_14.md) có23 câu
dùng Gemini/1 fallback/6 control không gọi; nhóm vẫn cần review nội dung.
[Prompt F2 riêng](docs/RAG_F2_DEDICATED_PROMPT_2026_11_14.md) đã sửa và có
[một call MAT2300 xác nhận dùng được Gemini](docs/RAG_F2_PROMPT_CONFIRMATION_2026_11_14.md),
giữ4 tín chỉ/citation; kết quả run30 câu cũ không đổi. Launcher RAG tắt LLM, launcher Gemini tự bật; mọi đợt test Google mới với trợ lý
cần ngân sách call riêng; run/gold/review lịch sử được giữ nguyên.

[Các gói Windows offline đã kiểm trước đây](docs/RAG_A8_REPACKAGE_2026_11_13.md)
được giữ nguyên để đối chiếu/bàn giao tùy chọn; chúng chứa code trước lần sửa
hiện tại. Người clone dùng quickstart ở trên, không cần các ZIP trong `backups/`
hoặc máy nộp của tác giả. Kiểm một cấu hình nộp cụ thể là bước nghiệm thu riêng.

## Cấu trúc repository

| Đường dẫn | Nội dung |
|---|---|
| `app/` | FastAPI, API schemas/routes, nghiệp vụ transcript, eligibility, progress, recommendations, advisor và giao diện tĩnh. |
| `database/` | HUS PostgreSQL, migration riêng, catalog builder/publisher, công cụ kiểm tra và hướng dẫn vận hành. |
| `database/data/hus_source.json` | Export catalog HUS dùng để xây dựng và công bố các revision. |
| `data/` | Mẫu metadata được giữ lại; không phải catalog runtime đầy đủ. |
| `tests/` | Test được chia theo chức năng; xem [tests/README.md](tests/README.md). |
| `docs/` | Đặc tả hệ thống, thiết kế dữ liệu và bằng chứng/kế hoạch kỹ thuật. |
| `modules/` | Tài liệu phân chia trách nhiệm module; không phải bằng chứng rằng module đã hoàn thành. |
| `.agent/` | Memory dự án và hướng dẫn cho agent; xem [`.agent/AGENTS.md`](.agent/AGENTS.md). |

## Cài đặt và chạy local

Hướng dẫn chuẩn: **[docs/LOCAL_SETUP.md](docs/LOCAL_SETUP.md)** — cài mới bằng
Conda `SE_Project` hoặc `.venv`, Playwright/Chrome, Neon hoặc Docker, cấu hình
`.env`/`.env.auth`, migration, catalog và cách xử lý lỗi khởi động.

Nếu máy đã cài đủ dependency và database đã nâng cấp:

```bash
conda activate SE_Project
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

## OFM Gateway - Free LLM Integration (Tùy chọn)

SE_Project tích hợp **Our Free Model (OFM) Gateway** để chạy LLM miễn phí không cần API key trả phí. Xem chi tiết tại **[docs/OFM_GATEWAY_SETUP.md](docs/OFM_GATEWAY_SETUP.md)**.

### Khởi động nhanh (cả gateway + app)

```bash
# 1. Khởi tạo submodule (lần đầu)
git submodule update --init --recursive

# 2. Cài dependencies
npm run gateway:install

# 3. Chạy cả gateway và app
npm run dev
```

Hoặc chạy riêng từng terminal:

```bash
# Terminal 1: Gateway
./scripts/start_gateway.sh

# Terminal 2: App
./scripts/start_app.sh
```

### Kiểm tra tích hợp

```bash
./scripts/verify_setup.sh
```

Model mặc định: `nvidia/nemotron-3-ultra-550b-a55b:free` qua Kilo/anonymous lanes.

Mở <http://127.0.0.1:8000/>. `/health` kiểm tra tiến trình; `/ready` kiểm tra
schema/catalog. Sau pull có migration mới, sao lưu DB rồi chạy
`python -m database.tools.migrate upgrade`. Kiểm tra trạng thái DB trước khi
chạy migration. Revision HUS mới nhất trong repository là `hus_20261209_14`.
Giữ nguyên cấu hình và khóa đã có; không seed/publish lại chỉ để chạy app.
Worker VNU dùng Google Chrome chạy nền. Dùng một worker; restart/reload mất
cookie VNU trong RAM. Tắt LLM bằng `RECOMMENDATION_LLM_ENABLED=false` nếu cần.

Để kiểm tra Chrome truy cập được form VNU trước khi chạy app, dùng:

```powershell
.venv\Scripts\python.exe -m tools.run_local
# Chỉ kiểm tra kết nối, không chạy thêm server:
.venv\Scripts\python.exe -m tools.run_local --check-only
```

Kiểm tra này chỉ mở form đăng nhập công khai, không gửi tài khoản/mật khẩu.
`/health` và `/ready` không kiểm tra kết nối ra VNU. Nếu báo
`network_access_denied`, chạy app từ terminal có quyền truy cập mạng; khi agent
khởi động app, cần dùng phiên thực thi được phê duyệt ngoài sandbox hạn chế mạng.
Chrome worker kế thừa hạn chế của tiến trình server, nên chỉ thử đăng nhập lại
hoặc restart worker trong cùng môi trường bị chặn sẽ không giải quyết được lỗi.
Lệnh kiểm tra thất bại sẽ dừng trước khi mở server và không đổi cấu hình hay dữ liệu.


## Kiểm thử và kiểm tra dữ liệu

```powershell
python -m pytest -q -m "not postgres and not hus_postgres and not full_catalog_acceptance"
python -m ruff check .
python -X utf8 tools/build_catalogs.py --check
python -X utf8 tools/build_catalogs.py --check --root tests/support/fixtures/catalogs
```

Test mặc định dùng fixture tổng hợp và không gọi dịch vụ AI hay mạng thật. Test PostgreSQL có marker `postgres`, cần `TEST_DATABASE_URL` và chỉ tạo/xóa schema ngẫu nhiên riêng. Test HUS có marker `hus_postgres`, cần `HUS_TEST_DATABASE_URL` trỏ tới HUS Docker `ai07` trên loopback: một nhóm test tạo rồi xóa database tạm, nhóm kiểm tra schema ghi dữ liệu tổng hợp trong transaction và rollback. Không dùng URL Neon hoặc database production cho test. Acceptance test cần nguồn catalog đã được review có thể được bỏ qua nếu chưa truyền `--full-catalog-root`.

## API chính

- `GET /programs`, `GET /courses?program_id=...`: danh sách ngành và môn học.
- `POST /transcript/summary`, `POST /eligibility`: tổng hợp bảng điểm và kiểm tra điều kiện.
- `POST /recommendations`, `POST /recommendations/what-if`: gợi ý và xếp hạng lại trên tập đủ điều kiện.
- `POST /auth/signin`: form đăng nhập chung, server tự nhận biết admin hay sinh viên VNU theo tài khoản; `POST /auth/vnu` và `POST /auth/login` vẫn giữ cho client cũ.
- `GET /me/profile`, các `/me/portal-*`: hồ sơ nguồn/cập nhật bảng điểm theo tài khoản.
- `/admin/overview`, `/admin/metrics/health`, `/admin/recommendations/preview`: dashboard, tình trạng vận hành và preview chỉ dùng hồ sơ tổng hợp.
- `/admin/programs`, `/admin/courses`, `/admin/catalog-revisions/*`: xem chương trình, import/kiểm tra revision, xem diff và quản lý duyệt/công bố.
- `/admin/crawler/documents/*`: quản lý và kiểm duyệt tài liệu học thuật.
- `/admin/announcements/*`, `/admin/audit-logs`, `/admin/users/*`: thông báo, nhật ký kiểm toán và tài khoản. Các route admin yêu cầu quyền admin; xem schema OpenAPI để biết phương thức và payload cụ thể.
- `POST /advisor/chat`: tư vấn trong phạm vi sản phẩm.
- `/hus/config`, `/hus/chat`, `/hus/retrieve`, `/hus/questions`, `/hus/sources/{source_id}`: tra cứu và mở nguồn HUS. API `/hus/chat/history` yêu cầu phiên tài khoản.

## Tài liệu thêm

- [Cài đặt sạch và nghiệm thu HUS Lookup (LangGraph + pgvector)](docs/HUS_LOOKUP_QUICKSTART.md)
- [HUS runtime, migration và rollback](database/HUS_RUNTIME.md)
- [Kiến trúc và hành vi sản phẩm](docs/SYSTEM_SPECIFICATION.md)
- [Thiết kế database](docs/DATABASE_DESIGN.md)
- [Đặc tả metadata catalog](docs/COURSE_METADATA_SPECIFICATION.md)
- [Checklist nền tảng](docs/CODEBASE_CHECKLIST.md)
- [Quyết định kiến trúc HUS/legacy](docs/adr/0001-hus-runtime-and-rollback.md)
- [Hướng dẫn cộng tác](docs/CONTRIBUTING.md)
- [Kế hoạch dự án lịch sử](.agent/KE_HOACH_DU_AN.md)
- [Kế hoạch remediation admin 2026-11-02](docs/superpowers/plans/2026-11-02-admin-console-remediation-plan.md)

Kế hoạch lịch sử và tài liệu module không ghi đè trạng thái runtime hiện tại trong README, memory dự án và tài liệu HUS runtime.
