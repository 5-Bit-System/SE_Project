# SE_Project — Explainable Course Recommender (AI-07)

Web "Sổ học tập" của nhóm AI-07: sinh viên xem tiến độ học tập, kiểm tra điều kiện học, nhận gợi ý môn kỳ tới có giải thích và tra cứu chương trình, học phần. Backend dùng FastAPI, giao diện HTML/CSS/JavaScript tĩnh, dữ liệu ở PostgreSQL/pgvector.

- Bản chạy thật: <https://se-project-hus.app>
- [Bảng dự án](https://github.com/orgs/5-Bit-System/projects/2) · [Kết quả CI](https://github.com/5-Bit-System/SE_Project/actions)
- [Kịch bản demo và nghiệm thu đầu cuối](docs/KICH_BAN_DEMO_NGHIEM_THU.md)

## Chương trình đào tạo: đã xác nhận và bản nháp

Theo `catalog_reviews` trong [database/data/hus_source.json](database/data/hus_source.json), bốn chương trình khóa tuyển sinh 2022 đã được **người dùng dự án xác nhận** (`verified`, `explicit_user_attestation`), gắn với SHA-256 của PDF nguồn. Đây **không** phải chứng nhận của trường và không xác nhận môn có mở lớp.

| Chương trình | Quyết định | Số học phần | Ngày ghi xác nhận |
|---|---|---|---|
| Toán học | QD3565-2023 | 65 | 10/11/2026 |
| Toán tin | QD3567-2023 | 67 | 10/11/2026 |
| Khoa học máy tính và thông tin | QD3568-2023 | 90 | 30/10/2026 |
| Khoa học dữ liệu | QD3569-2023 | 68 | 10/11/2026 |

Vẫn là **bản nháp** (`draft_unverified`):

- Bản chương trình do quản trị viên sửa rồi công bố qua trang quản trị.
- Phần dữ liệu ghép thêm, không chép từ PDF (`curated_mapping`).
- Mọi chương trình chưa có bản ghi xác nhận khớp SHA-256 nguồn.

Điều kiện tiên quyết thiếu hoặc mâu thuẫn vẫn khóa môn liên quan. Trạng thái của một database đang chạy phụ thuộc lần publish gần nhất.

## Chức năng hiện có

Màn hình của sinh viên:

- **Dashboard**: thống kê, biểu đồ từ bảng điểm và thông báo học vụ.
- **Hồ sơ của tôi**: hồ sơ, bảng điểm lấy từ cổng đào tạo VNU. Lần lấy mới bị lỗi thì giữ dữ liệu đã lưu. Không nhập điểm thủ công.
- **Lập kế hoạch GPA**: dự tính GPA mục tiêu.
- **Điều kiện học**: môn học được, chưa học được và lý do.
- **Gợi ý kỳ tới**: hỏi đáp kiểu chatbot, đổi/bỏ/thêm môn, xem lộ trình các kỳ sau, lưu phương án. Thuật toán chọn môn; AI chỉ đọc câu chat và viết lời giải thích. Xem [thiết kế](docs/THIET_KE_CHATBOT_GOI_Y_MON_HOC_2026_12_25.md). Trang từng bước cũ mở bằng `?planner=old`.
- **Tra cứu thông tin**: hỏi đáp ngành, chương trình, học phần, kèm nguồn (route `/hus/*`). Đặt `HUS_PIPELINE=v3` để dùng [app/hus/v3](app/hus/v3) (ưu tiên đề cương học phần, mã kiểm câu trả lời của AI); mặc định là `v1`. Xem [quickstart](docs/HUS_LOOKUP_QUICKSTART.md).

Tài khoản và quản trị:

- Một biểu mẫu đăng nhập chung: sinh viên dùng tài khoản VNU, quản trị viên dùng tài khoản riêng.
- Trang quản trị: Tổng quan (có công tắc bật/tắt module `lookup`, `recommendation`, `vnu_portal`), Chương trình đào tạo, Kiểm duyệt tài liệu, Tài khoản, Nhật ký kiểm toán, Báo lỗi beta, Thông báo.
- Tạo tài khoản quản trị trên web (mật khẩu tạm hiện một lần, phải đổi khi đăng nhập) và đổi mật khẩu.
- Xem nhật ký hoạt động của tài khoản; quản trị viên không mặc định xem bảng điểm người khác.

## Giới hạn

- Gợi ý cá nhân chỉ mở khi bảng điểm đầy đủ, chương trình khớp và quy chế áp dụng được.
- Không biết môn có mở trong học kỳ hay không; không xếp lịch hay xử lý trùng lớp.
- Đăng nhập VNU qua connector, chưa phải OAuth/SSO chính thức; chưa có OCR bảng điểm; không tự đồng bộ VNU định kỳ.
- API cá nhân dùng `/me/...`; `/profiles/...` cũ trả 410.
- Không tự chuyển sang JSON khi PostgreSQL lỗi.

## Vận hành

- Triển khai Azure bằng workflow chạy tay [cd-azure.yml](.github/workflows/cd-azure.yml): migration, publish catalog, kiểm tra sức khỏe, lỗi thì rollback. Xem [hướng dẫn CD](docs/CD_AZURE_GUIDE.md).
- [Sao lưu PostgreSQL hằng ngày và khôi phục](docs/POSTGRES_BACKUP.md).
- Database và cách cài local: [LOCAL_SETUP.md](docs/LOCAL_SETUP.md), [HUS_RUNTIME.md](database/HUS_RUNTIME.md).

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
| `frontend/` | Giao diện React/TypeScript, CI kiểm riêng; chỉ được phục vụ khi bật `SERVE_REACT_FRONTEND`. |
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
chạy migration. Revision HUS mới nhất trong repository là `hus_20261225_19`.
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


## Kiểm thử và bằng chứng

```powershell
python -X utf8 tools/run_offline_tests.py -m "not postgres and not hus_postgres and not full_catalog_acceptance and not ui and not historical_eval"
python -m ruff check .
python -X utf8 tools/build_catalogs.py --check
python -X utf8 tools/build_catalogs.py --check --root tests/support/fixtures/catalogs
python -m pytest -q -m ui
```

CI ([checks.yml](.github/workflows/checks.yml)) chạy kiểm thử offline, PostgreSQL, HUS PostgreSQL, giao diện, trang quản trị và `frontend/`. Kiểm tra trình duyệt `tests/frontend/check_*.py` chạy riêng, xem [hướng dẫn](tests/frontend/README.md). Bằng chứng theo từng bước nằm trong [kịch bản nghiệm thu](docs/KICH_BAN_DEMO_NGHIEM_THU.md).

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
- `/admin/modules`: công tắc module.
- `/me/recommendation-chat*`, `/me/password`: cuộc trò chuyện gợi ý môn; đổi mật khẩu quản trị.
- `/admin/announcements/*`, `/admin/audit-logs`, `/admin/users/*`: thông báo, nhật ký kiểm toán và tài khoản. Các route admin yêu cầu quyền admin; xem schema OpenAPI để biết phương thức và payload cụ thể.
- `POST /advisor/chat`: tư vấn trong phạm vi sản phẩm.
- `/hus/config`, `/hus/chat`, `/hus/retrieve`, `/hus/questions`, `/hus/sources/{source_id}`: tra cứu và mở nguồn HUS. API `/hus/chat/history` yêu cầu phiên tài khoản.

## Tài liệu thêm

- [Cài đặt sạch và nghiệm thu HUS Lookup (LangGraph + pgvector)](docs/HUS_LOOKUP_QUICKSTART.md)
- [HUS runtime, migration và rollback](database/HUS_RUNTIME.md)
- [Kiến trúc và hành vi sản phẩm](docs/SYSTEM_SPECIFICATION.md)
- [Thiết kế database](docs/DATABASE_DESIGN.md)
- [Lưu nhiều kế hoạch học kỳ](docs/SEMESTER_PLANS.md) · [Khôi phục review tài liệu](docs/DOCUMENT_REVIEW_RESTORE_POLICY.md)
- [Đặc tả metadata catalog](docs/COURSE_METADATA_SPECIFICATION.md)
- [Checklist nền tảng](docs/CODEBASE_CHECKLIST.md)
- [Quyết định kiến trúc HUS/legacy](docs/adr/0001-hus-runtime-and-rollback.md)
- [Hướng dẫn cộng tác](docs/CONTRIBUTING.md)
- [Kế hoạch dự án lịch sử](.agent/KE_HOACH_DU_AN.md)
- [Kế hoạch remediation admin 2026-11-02](docs/superpowers/plans/2026-11-02-admin-console-remediation-plan.md)

Kế hoạch lịch sử và tài liệu module không ghi đè trạng thái runtime hiện tại trong README, memory dự án và tài liệu HUS runtime.
