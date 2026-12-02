# Ngưỡng GPA (GPA gate) và phân tích cải thiện điểm

## 1. Mục tiêu

- Áp dụng bộ ngưỡng GPA phiên bản `GPA_GATE_POLICY_VERSION = "vnu-gpa-gate-v1"`:
  - **Tốt nghiệp `>= 2,00` (`verified=true`):** đã xác minh chính thức theo **Điều 46.1.d Quyết định 3626/QĐ-ĐHQGHN** (`docs/policies/vnu_3626_2022.pdf#page=48`), áp dụng cho chương trình đào tạo **hệ chuẩn**.
  - **Khóa luận tốt nghiệp (`verified=false`, mặc định `>= 2,70`, cho phép người dùng tự nhập):** do Khoa công bố hàng năm theo **Hướng dẫn 3585/HD-ĐHKHTN** và `mim.hus.vnu.edu.vn/vi/cauhoi`.
  - Cả hai ngưỡng đều chỉ phục vụ theo dõi và **cảnh báo tư vấn**, không chặn cứng điều kiện đăng ký học phần trong `/eligibility`.
- Khi học toàn A+ ở các kỳ còn lại vẫn chưa đạt mục tiêu, hệ thống **không kết
  luận "không thể" ngay** mà tìm các học phần D/D+ có thể học cải thiện (Quy chế
  VNU 3626/2022, Điều 21(4-5); F là học lại) và tính mức điểm tối thiểu cần đạt.
- Hỗ trợ what-if kỳ cuối: "môn này đạt A+ thì môn kia cần cải thiện lên bao nhiêu".

## 2. Công thức và đơn vị

Mọi tính toán dùng số nguyên đơn vị 1/10.000 điểm hệ 4 (`SCALE = 10_000`).

| Ký hiệu | Ý nghĩa |
| :-- | :-- |
| `P` | `Σ grade4_units × credits` của các học phần đã tính GPA |
| `D` | tín chỉ đã tính GPA (bỏ điểm `P`, bỏ `counted_in_total=False`) |
| `C_f` | tín chỉ GPA còn lại của chương trình |
| `F` | tín chỉ học phần F (học lại sẽ cộng vào `D`) |
| ngưỡng | `(t×100 − 50) × (D + C_f + F)` với `t` là mục tiêu hai chữ số |

Thang điểm khi cải thiện: `D 1,0 → D+ 1,5 → C 2,0 → C+ 2,5 → B 3,0 → B+ 3,5 →
A 3,7 → A+ 4,0`.

## 3. Ba trạng thái và bộ giải

- `reachable`: đạt mục tiêu chỉ với tín chỉ kỳ cuối ở A+, không cần cải thiện.
- `needs_improvement`: chỉ đạt khi nâng các học phần D/D+ (và/hoặc học lại F) lên
  một mức tối thiểu, cùng tín chỉ kỳ cuối ở A+.
- `unreachable`: ngay cả khi mọi học phần cải thiện đến A+ vẫn dưới mục tiêu;
  hiển thị GPA tối đa và xếp hạng học phần theo ảnh hưởng `(4,0 − g) × c / tổng`.

Bộ giải tìm **mức trần `L` nhỏ nhất** trên thang điểm sao cho mọi học phần D/D+ đạt
ít nhất `L` thì mục tiêu thành hiện thực (tối ưu cân bằng). Học lại F chỉ được
chọn khi phương án không học lại không khả thi ở cùng `L`.

## 4. Hợp đồng API

- `GET /me/gpa-outlook` và `POST /me/gpa-what-if`: dùng context học vụ chặt chẽ,
  trả `409` khi context chưa `ready`, trả về `policy_version = "vnu-gpa-gate-v1"`
  cùng `gates.graduation` (`min_gpa4=2.0`, `verified=true`) và `gates.thesis`
  (`verified=false`, `customizable=true`, `user_configured`, mặc định `min_gpa4=2.7`).
- Tham số tùy chọn `thesis_min_gpa4` (trong khoảng `(0, 4.0]`, trả `422` nếu ngoài
  biên) được hỗ trợ trên cả ba endpoint: `GET /me/gpa-outlook`,
  `POST /me/gpa-what-if` và `POST /me/recommendations`.
- **Không đổi** `/me/academic-progress` (vẫn `gpa: null`, `gpa_source:
  "portal_only"`) và `/me/eligibility`.

## 5. Giao diện

Tab GPA (`#tab-gpa`) có panel ba trạng thái, bảng học phần cải thiện (điểm hiện tại
→ mức tối thiểu cần đạt, ảnh hưởng GPA), bộ what-if ghim điểm giả định, banner
ngưỡng `Ngưỡng GPA (Tốt nghiệp 2,00 · Khóa luận tùy chỉnh)`, ô nhập
`#gpa-thesis-threshold` để người dùng tự chỉnh ngưỡng khóa luận (mặc định `2,70`,
bấm đặt lại sẽ trả về `2,70`), và badge D/D+ ở bảng trạng thái môn.

## 6. Giới hạn và giả định

- Chính sách ngưỡng GPA (`GPA_GATE_POLICY_VERSION = "vnu-gpa-gate-v1"`) được cấu
  hình tại [app/academic_policies.py](../app/academic_policies.py): ngưỡng tốt
  nghiệp `2,00` (`verified=true`) căn cứ Điều 46.1.d QĐ 3626/QĐ-ĐHQGHN (trang 48,
  hệ chuẩn); ngưỡng khóa luận mặc định `2,70` (`verified=false`) mang tính tùy
  chỉnh do Khoa công bố hàng năm theo `3585/HD-ĐHKHTN` và
  `mim.hus.vnu.edu.vn/vi/cauhoi`.
- Giả định mọi tín chỉ còn lại của chương trình đều tính GPA.
- Không kiểm tra lịch mở lớp hay điều kiện mở học phần cải thiện.
- Không thay thế quyết định học vụ chính thức.

## 7. Kiểm thử

Fixture dùng chung Python↔JS: [tests/fixtures/gpa_solver_cases.json](../../tests/fixtures/gpa_solver_cases.json),
gồm các ca biên: đúng ngưỡng làm tròn, GPA hiển thị đã làm tròn, F retake có lợi
và bất lợi, điểm `P` bị loại, what-if ghim điểm và lỗi mã giả định không tồn tại.

## 8. Phân kỳ

1. P1: policy draft + bộ giải + fixture/unit test.
2. P2: hai endpoint strict.
3. P3: bộ giải JS + UI + i18n.
4. P4: cảnh báo GPA khóa luận trong gợi ý + badge D/D+.
5. P5: E2E, tài liệu, toàn bộ test, PR và CI xanh.
