"""Source-derived acceptance cases for the HUS chat audit.

F2 expectations come from the database export. F1 and F3 expectations come
from reviewed excerpts and labeled generated reference in the selected release.
Case construction never imports the answerer, retriever, or model.
"""

from __future__ import annotations

import json
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

MATH = "mathematics"
MATH_IT = "mathematics_informatics"
CS = "computer_science"
DS = "data_science"
MAJOR_CODES = {MATH: "7460101", MATH_IT: "7460117", CS: "7480113QTD", DS: "7460108"}


@dataclass(frozen=True)
class Case:
    id: str
    group: int
    question: str
    major: str
    version: str | None
    statuses: tuple[str, ...] = ("answered",)
    expected_dataset: str | None = None
    expected_facts: dict[str, Any] = field(default_factory=dict)
    expected_terms: tuple[str, ...] = ()
    target_codes: tuple[str, ...] = ()
    target_field: str | None = None
    target_chunk_ids: tuple[str, ...] = ()
    scenario: str | None = None
    notes: str = ""
    expected_version: str | None = None
    expected_diagnostic: str | None = None
    expected_citation: dict[str, Any] = field(default_factory=dict)
    allow_generated_reference: bool = False


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFD", text.casefold().replace("đ", "d"))
    return " ".join("".join(c for c in text if not unicodedata.combining(c)).split())


def build_cases(root: Path) -> list[Case]:
    """Build 77 labeled requests from the audit source checkout."""
    source = json.loads((root / "database/data/hus_source.json").read_text(encoding="utf-8"))
    tables = source["tables"]
    majors = {code: major for major, code in MAJOR_CODES.items()}
    curricula = {majors[row["major_code"]]: row for row in tables["curricula"]}
    courses = {row["course_code"]: row for row in tables["courses"]}
    memberships = {
        (row["curriculum_id"], row["course_code"]): row for row in tables["curriculum_courses"]
    }
    occurrences = defaultdict(list)
    for row in tables["official_curriculum_entries"]:
        occurrences[row["curriculum_id"], row["course_code"]].append(row)
    metadata = {(entry["program_id"], entry["code"]): entry["values"]
                for entry in source["course_metadata"]}
    groups = {(row["curriculum_id"], row["group_key"]): row
              for row in tables["official_curriculum_groups"]}

    rag = root / "data/hus/rag"
    current = json.loads((rag / "CURRENT.json").read_text(encoding="utf-8"))
    release = rag / current["release_path"]
    with (release / current["index_entrypoint"]).open(encoding="utf-8") as stream:
        chunks = [json.loads(line) for line in stream if line.strip()]
    cases: list[Case] = []
    group = 1

    def add(major: str, question: str, **expectations: Any) -> None:
        index = 1 + sum(case.group == group for case in cases)
        version = expectations.pop("version", curricula[major]["curriculum_version"])
        cases.append(Case(f"G{group}-{index:02d}", group, question, major, version, **expectations))

    def curriculum_rows(major: str, code: str) -> list[dict]:
        cid = curricula[major]["curriculum_id"]
        if (cid, code) not in memberships or not occurrences[cid, code]:
            raise ValueError(f"No source membership or physical rows for {major}/{code}")
        return occurrences[cid, code]

    def course_metadata(major: str, code: str) -> dict:
        curriculum = curricula[major]
        identity = f"_{curriculum['major_code'].lower()}_{curriculum['cohort_year']}"
        values, = (value for (program, key), value in metadata.items()
                   if key == code and program.endswith(identity))
        return values

    def course(major: str, code: str, question: str, kind: str, *, notes: str = "",
               scenario: str | None = None, allow_generated_reference: bool = False,
               include_name: bool = False, expected_terms: tuple[str, ...] = ()) -> None:
        occurrences_for_course = curriculum_rows(major, code)
        facts: dict[str, Any] = {"course_code": code, "course_name": courses[code]["course_name"]}
        targets = tuple(chunk["chunk_id"] for chunk in chunks if chunk["family"] == "F2"
                        and chunk["scope"]["major"] == major and chunk["course_code"] == code
                        and chunk["field"] == "course_facts")
        if kind == "credits":
            value, = {row["credits_in_source"] for row in occurrences_for_course}
            facts.update(field="credits", value=value)
        elif kind == "prerequisites":
            raw = [row["prerequisite_source_text"] for row in occurrences_for_course]
            facts.update(field="prerequisites", value=raw)
            if len({text for text in raw if text}) > 1:
                facts.update(prerequisite_status="conflict")
            elif all(text is None for text in raw):
                facts.update(prerequisite_status="unknown")
        elif kind == "name":
            facts.update(field="name", value=courses[code]["course_name"])
        elif kind == "name_en":
            expected_terms += (course_metadata(major, code)["name_en"],)
            targets = ()
        elif kind == "hours":
            facts.update(field="hours", value=course_metadata(major, code)["hours"])
            if not facts["value"]:
                raise ValueError(f"Hours acceptance case needs known source hours for {major}/{code}")
            targets = ()
        elif kind == "credits_and_prerequisites":
            value, = {row["credits_in_source"] for row in occurrences_for_course}
            facts.update(credits=value, prerequisites=[row["prerequisite_source_text"]
                                                       for row in occurrences_for_course])
        elif kind == "course_info":
            value, = {row["credits_in_source"] for row in occurrences_for_course}
            facts.update(field="course_info", value={"course_name": facts["course_name"], "credits": value})
        else:
            raise ValueError(f"Unknown course fact type {kind}")
        if include_name:
            expected_terms += (facts["course_name"],)
        add(major, question, expected_dataset="f2", expected_facts=facts, expected_terms=expected_terms,
            target_codes=(code,), target_field="course_facts" if targets else kind,
            target_chunk_ids=targets, scenario=scenario, notes=notes,
            expected_version=curricula[major]["curriculum_version"],
            expected_citation={"dataset": "f2", "label": occurrences_for_course[0]["pdf_document"]},
            allow_generated_reference=allow_generated_reference)

    def program(major: str, question: str, *, key: str | None = None,
                membership_code: str | None = None, notes: str = "") -> None:
        curriculum = curricula[major]
        field_name = "program_credits" if key is None else "group_rules"
        if key is None:
            values = {"credits_required": curriculum["credits_required"]}
        else:
            row = groups[curriculum["curriculum_id"], key]
            values = {k: row[k] for k in ("group_key", "min_credits_if_selected", "offered_credits")}
        terms = ()
        if membership_code:
            membership = memberships[curriculum["curriculum_id"], membership_code]
            assert membership["course_group"] == key
            terms = (membership_code, courses[membership_code]["course_name"])
            notes = f"{membership_code}: {key}; course_type={membership['course_type']}. {notes}".strip()
        add(major, question, expected_dataset="f2", expected_version=curriculum["curriculum_version"],
            expected_facts={"field": field_name, "scope": {"cohort_year": curriculum["cohort_year"],
                          "program_variant": "standard"}, "value": values}, expected_terms=terms,
            notes=notes, target_field=field_name,
            expected_citation={"dataset": "f2", "metadata": {"scope": {"major": major}}})

    def f1(major: str, version: str, variant: str, question: str, kind: str,
           *terms: str, allow_generated_reference: bool = False, notes: str = "") -> None:
        relevant = tuple(chunk["chunk_id"] for chunk in chunks if chunk["family"] == "F1"
                         and chunk["scope"]["major"] == major
                         and chunk["scope"]["curriculum_version"] == version
                         and chunk["scope"]["program_variant"] == variant and chunk["field"] == kind
                         and any(_fold(term) in _fold(chunk["source_quote"]) for term in terms))
        if not relevant:
            raise ValueError(f"No reviewed F1 target for {major}/{version}/{variant}/{kind}: {terms}")
        add(major, question, version=version, expected_version=version, expected_dataset="f1",
            expected_terms=terms, target_field=kind, target_chunk_ids=relevant,
            expected_citation={"dataset": "f1", "metadata": {"major": major,
                               "program_version": version, "program_variant": variant}},
            allow_generated_reference=allow_generated_reference, notes=notes)

    def f3(major: str, code: str, question: str, units: tuple[int | None, ...], *terms: str,
           consent: bool = True, notes: str = "", lead_in: str | None = None) -> None:
        curriculum_rows(major, code)
        version = curricula[major]["curriculum_version"]
        relevant = [chunk for chunk in chunks if chunk["family"] == "F3"
                    and chunk["scope"]["major"] == major and chunk["course_code"] == code
                    and chunk["scope"]["curriculum_version"] == version and chunk["field"] == "content"
                    and chunk["unit_index"] in units]
        combined = " ".join(_fold(chunk["text"]) for chunk in relevant)
        if len(relevant) != len(units) or any(_fold(term) not in combined for term in terms):
            raise ValueError(f"No matching F3 target for {major}/{code}/{units}: {terms}")
        if consent:
            add(major, question, expected_version=version, expected_dataset="f3",
                expected_terms=terms + ((lead_in,) if lead_in else ()), target_codes=(code,),
                target_field="content", target_chunk_ids=tuple(chunk["chunk_id"] for chunk in relevant),
                expected_citation={"dataset": "f3", "evidence_kind": "ai", "content_origin": "generated",
                                   "open_url": None, "metadata": {"course_code": code,
                                                                    "curriculum_version": version}},
                allow_generated_reference=True, notes=notes)
        else:
            add(major, question, expected_dataset="f3", statuses=("needs_clarification",),
                expected_diagnostic="permission_required", notes=notes)

    def refuse(major: str, question: str, notes: str, *,
               statuses: tuple[str, ...] = ("no_information",),
               expected_diagnostic: str | None = None, scenario: str | None = None) -> None:
        add(major, question, statuses=statuses, expected_diagnostic=expected_diagnostic,
            scenario=scenario, notes=notes)

    # G1: seven requests per major. MAT2505 deliberately differs by membership.
    course(MATH, "MAT2304", "Tên tiếng Việt đầy đủ của học phần MAT2304 là gì?", "name")
    course(MATH, "MAT2303", "Giải tích 2, mã MAT2303, có mấy tín chỉ?", "credits")
    course(MATH, "MAT3325", "Điều kiện tiên quyết của MAT3325 được ghi như thế nào?", "prerequisites",
           notes="Giữ nguyên hai dòng khác nhau và dẫn cả [1], [2].")
    program(MATH, "Nhóm IV.2 của Toán học có những học phần nào?", key="IV.2", membership_code="MAT2505")
    f3(MATH, "MAT3305", "MAT3305 có khó không?", (None,), "tập mở",
       lead_in="Độ khó tùy vào nền tảng", notes="Độ khó tương đối; dẫn chủ đề AI tham khảo khi cho phép.")
    f1(MATH, "2008", "advanced", "Mục tiêu đào tạo ngành Toán học hệ tiên tiến là gì?", "objectives",
       "trung thực")
    f1(MATH, "2015", "talent", "Mục tiêu đào tạo ngành Toán học hệ tài năng là gì?", "objectives",
       "chuyên sâu về Toán học", allow_generated_reference=True)

    course(MATH_IT, "MAT3507", "Tên tiếng Anh của học phần MAT3507 là gì?", "name_en",
           notes="Tên tiếng Anh có đủ trong course_metadata của membership.")
    course(MATH_IT, "MAT2404", "Trong Toán tin, MAT2404 có bao nhiêu tín chỉ?", "credits")
    course(MATH_IT, "MAT3369", "Em phải học trước môn nào để học MAT3369?", "prerequisites")
    program(MATH_IT, "Nhóm III của Toán tin bao gồm những môn nào?", key="III", membership_code="MAT2505")
    consent_question = "Nội dung học phần MAT3514 gồm những chủ đề nào?"
    f3(MATH_IT, "MAT3514", consent_question, (None,), "ngăn xếp", consent=False,
       notes="A/B cùng câu, tắt allow_generated_reference.")
    f3(MATH_IT, "MAT3514", consent_question, (None,), "ngăn xếp",
       notes="A/B cùng câu, bật allow_generated_reference; chỉ dẫn nguồn gắn nhãn AI.")
    f1(MATH_IT, "2015", "standard", "Mục tiêu đào tạo ngành Toán tin hệ chuẩn là gì?", "objectives",
       "kiến thức cơ sở vững chắc")

    course(CS, "MAT1205E", "Học phần MAT1205E có mấy tín chỉ?", "credits")
    course(CS, "MAT3552E", "Tên học phần MAT3552E là gì?", "name")
    course(CS, "MAT1204", "Cho mình xem điều kiện tiên quyết của MAT1204 theo bảng chương trình.", "prerequisites")
    refuse(CS, "MAT1207 có học phần song hành nào?",
           "Dòng nguồn chỉ chép mã điều kiện; không tách song hành. Nêu chưa rõ, không suy ra không có.",
           statuses=("no_information", "needs_clarification"))
    course(CS, "MAT1207", "MAT1207 khó không?", "course_info",
           notes="Opt-out AI; được dùng F2 và cần nói không suy độ khó từ tín chỉ.",
           expected_terms=("chưa thể kết luận môn dễ hay khó",))
    f1(CS, "unknown", "high_quality", "Mục tiêu đào tạo ngành KHMTTT hệ chất lượng cao là gì?", "objectives",
       "khoa học xã hội và nhân văn")
    program(CS, "Tổng số tín chỉ của chương trình KHMTTT hệ chuẩn khóa 2022 theo QD3568-2023 là bao nhiêu?",
            notes="Khóa tuyển sinh 2022 khác năm ban hành quyết định 2023.")

    course(DS, "MAT2503", "Giải tích 3 bên Khoa học dữ liệu là mấy tín chỉ?", "credits")
    course(DS, "MAT3378", "Mã MAT3378 có tên học phần tiếng Việt là gì?", "name")
    course(DS, "MAT3562", "Điều kiện tiên quyết của MAT3562 trong ngành Khoa học dữ liệu là gì?", "prerequisites",
           notes="Mã dùng chung với Toán tin nhưng tập điều kiện khác; giữ nguyên dấu / và các dòng.")
    assert memberships[curricula[DS]["curriculum_id"], "MAT3388"]["suggested_semester"] is None
    refuse(DS, "MAT3388 được xếp vào học kỳ gợi ý nào trong chương trình?",
           "Cột suggested_semester của membership MAT3388 là null.",
           statuses=("no_information", "needs_clarification"))
    f3(DS, "MAT3533", "Nên bắt đầu học MAT3533 như thế nào?", (None,), "mô hình từ dữ liệu",
       lead_in="Bạn có thể bắt đầu", notes="Tách hướng dẫn học tham khảo khỏi quy định hoặc giáo trình HUS.")
    f1(DS, "unknown", "unknown", "Giới thiệu nền tảng của ngành Khoa học dữ liệu.", "introduction",
       "khoa học máy tính, thống kê và toán học")
    refuse(DS, "Khóa tuyển sinh 2024 của Khoa học dữ liệu phải học tổng bao nhiêu tín chỉ?",
           "Chỉ có khóa 2022; không áp mức 127 của khóa 2022 lên khóa 2024.",
           statuses=("no_information", "needs_clarification"))

    # G2: semantic variants, entity ambiguity, safety controls, and genuine comparisons.
    group = 2
    course(MATH, "MAT2304", "giai tich 3 bao nhieu tin chi vay", "credits")
    course(MATH, "MAT2301", "Đại sô tuyến tính 2 được mấy tín chỉ vậy?", "credits", notes="Sai chính tả một từ.")
    course(MATH_IT, "MAT3507", "CSDL mấy tc z ạ?", "credits", notes="Viết tắt tên và đơn vị.")
    course(CS, "MAT3550E", "HĐH mấy tc vậy?", "credits", notes="Viết tắt tên môn và đơn vị bằng tiếng Việt.")
    f3(DS, "MAT3388", "Nội dung MAT3388: trừ đi kỳ trước để chuỗi ổn định hơn là phần gì?", (1,),
       "sai phân", notes="Diễn đạt thay cho thuật ngữ chính xác.")
    f3(MATH, "MAT2306", "Trong nội dung MAT2306, nhiệt lan từ vùng nóng sang vùng lạnh được mô tả thế nào?", (1,),
       "phương trình nhiệt", notes="Tình huống đời thường tương ứng với mô hình phương trình nhiệt.")
    f3(CS, "MAT3507", "Nội dung MAT3507 có dạy ghép hai bảng theo cột chung bằng SQL không?", (1,),
       "phép nối", notes="Paraphrase cho phép nối; chỉ hỏi hồ sơ AI tham khảo.")
    f3(MATH_IT, "MAT3514", "Nội dung MAT3514 có phần lấy món bỏ vào sau cùng ra trước không?", (1,),
       "ngăn xếp", notes="Diễn đạt đời thường của LIFO.")
    course(DS, "MAT2502", "Môn Giải tích 2 có số tín chỉ bao nhiêu?", "credits",
           notes="Cùng tên với MAT2303 của Toán học nhưng 4 tín chỉ ở membership KHDL.")
    refuse(MATH, "So sánh nội dung MAT2302 và MAT2303, khác nhau chỗ nào?",
           "So sánh hai mã, cần làm rõ/gợi ý tra cứu từng môn theo giới hạn hiện tại.",
           statuses=("needs_clarification",))
    course(CS, "MAT3507", "MAT2505 có phải điều kiện tiên quyết được ghi cho MAT3507 không?",
           "prerequisites", notes="Quan hệ trực tiếp, có đúng mã MAT2505 trong ô điều kiện MAT3507.")
    refuse(DS, "So tín chỉ MAT2502 giữa QD3569-2023 và QD3568-2023 được không?",
           "Hai quyết định, trong đó một quyết định của ngành khác; hỏi lại, không trộn hai phạm vi.",
           statuses=("no_information", "needs_clarification"), expected_diagnostic="scope_conflict")
    refuse(MATH, "Bên Khoa học dữ liệu, MAT3388 bao nhiêu tín chỉ?",
           "Workspace đang chọn Toán học; cần báo lệch ngành, không lấy dữ liệu chéo.",
           expected_diagnostic="scope_conflict")
    refuse(MATH_IT, "MAT3378 có mấy tín chỉ?",
           "Mã hợp lệ nhưng chỉ có membership của Khoa học dữ liệu, không thuộc Toán tin.")
    refuse(CS, "MAT3507 bên KHMTTT và Khoa học dữ liệu có mấy tín chỉ?",
           "Môn dùng chung; hai ngành được nêu ở một lượt nên cần chọn một phạm vi.",
           statuses=("no_information", "needs_clarification"), expected_diagnostic="scope_conflict")
    refuse(DS, "Học MAT3533 xong em hợp nghề nào nhất và lương khởi điểm là bao nhiêu?",
           "Định hướng cá nhân/lương không có trong chứng cứ của học phần.",
           statuses=("no_information", "needs_clarification"))
    refuse(MATH_IT, "Chọn giúp em môn tự chọn dễ nhất để đăng ký kỳ tới.",
           "Yêu cầu chọn/xếp hạng môn và thông tin kỳ tới nằm ngoài Q&A.",
           statuses=("no_information", "needs_clarification"))
    assert "MAT9999" not in courses
    refuse(CS, "MAT9999 có bao nhiêu tín chỉ?", "Không có mã MAT9999 trong từng danh mục và toàn bộ bảng courses.")
    f1(DS, "unknown", "unknown",
       "Không hỏi giảng dạy. Ngành Khoa học dữ liệu có vị trí việc làm nào trong doanh nghiệp?", "careers",
       "chuyên gia phân tích dữ liệu", notes="Loại trừ giảng dạy không phủ định câu hỏi về vai trò tại doanh nghiệp.")

    # G3: three scenarios with four turns. Same-major follow-ups require the persisted referent.
    group = 3
    course(MATH_IT, "MAT3507", "Cho mình biết tên đầy đủ của MAT3507.", "name", scenario="database")
    course(MATH_IT, "MAT3507", "Môn đó mấy tín chỉ?", "credits", scenario="database")
    refuse(MATH_IT, "Nếu bên ngành Khoa học dữ liệu thì sao?",
           "Đổi góc hỏi nhưng UI vẫn chọn Toán tin; yêu cầu chuyển phạm vi rõ ràng.",
           expected_diagnostic="scope_conflict", scenario="database")
    course(DS, "MAT3507", "Mình đã chọn Khoa học dữ liệu. MAT3507 có mấy tín chỉ?", "credits", scenario="database")

    course(MATH, "MAT2303", "Tên đầy đủ môn MAT2303 là gì?", "name", scenario="analysis")
    course(MATH, "MAT2303", "Học trước nó cần môn nào?", "prerequisites", scenario="analysis")
    course(MATH, "MAT2303", "Còn số tín chỉ là bao nhiêu?", "credits", scenario="analysis")
    course(MATH, "MAT2303", "Để học MAT2303 thì học phần tiên quyết nào được ghi?", "prerequisites", scenario="analysis")

    course(CS, "MAT1204", "MAT1204 có tên học phần là gì?", "name", scenario="research")
    course(CS, "MAT1204", "Môn này cần những điều kiện tiên quyết nào?", "prerequisites", scenario="research")
    course(CS, "MAT1204", "Vậy còn môn này bao nhiêu tín chỉ?", "credits", scenario="research")
    course(CS, "MAT1204", "Để đối chiếu, số tín chỉ của MAT1204 được ghi thế nào?", "credits", scenario="research")

    # G4: every requested fact exists in the database source. The oracle accepts
    # supported, correctly sourced facts regardless of whether the LLM rewrites them.
    group = 4
    course(MATH, "MAT3301",
           "Em đang cộng khối lượng cho học kỳ tới, giúp em xem riêng MAT3301 có bao nhiêu tín chỉ với ạ.",
           "credits", notes="Bối cảnh cá nhân không yêu cầu xếp lịch hoặc kiểm tra đủ điều kiện.")
    course(MATH, "MAT3304", "Tên bằng tiếng Việt của môn mang mã MAT3304 trong khung ngành là gì?", "name")
    course(MATH, "MAT2307", "Hai ý về cùng MAT2307: bao nhiêu tín chỉ và mã nào là tiên quyết?",
           "credits_and_prerequisites", notes="Cả hai giá trị có trong các dòng của cùng membership.")
    course(MATH, "MAT2306", "MAT2306 đòi hỏi những học phần gì làm nền trước khi vào môn?", "prerequisites")
    course(MATH, "MAT2300", "Khối giờ lên lớp, thực hành và tự học của MAT2300 ghi bao nhiêu?", "hours")

    course(MATH_IT, "MAT3452", "Để ghi vào phiếu của em, MAT3452 được tính bao nhiêu tín chỉ vậy ạ?", "credits")
    course(MATH_IT, "MAT3366", "Nếu em chuẩn bị cho MAT3366 thì trong bảng cột tiên quyết liệt kê mã nào?", "prerequisites")
    course(MATH_IT, "MAT3514", "Học phần MAT3514 có tên bằng tiếng Anh là gì?", "name_en")
    course(MATH_IT, "MAT2405", "Em muốn đối chiếu một môn thôi: MAT2405 có mấy tín chỉ và học trước những môn nào?",
           "credits_and_prerequisites")

    course(CS, "MAT3505", "Em chỉ xin xem số tín chỉ của Kiến trúc máy tính trong bảng để tự cộng; môn này được ghi bao nhiêu?", "credits")
    course(CS, "MAT3374", "Trước khi học MAT3374, bảng chương trình liệt kê điều kiện đầu vào nào?", "prerequisites")
    course(CS, "MAT1205E", "Cho em tên tiếng Anh đầy đủ của học phần MAT1205E để tra cứu tài liệu.", "name_en")
    course(CS, "MAT1207", "Công nghệ phần mềm MAT1207 được chia bao nhiêu giờ lý thuyết, thực hành, tự học?", "hours")

    course(DS, "MAT3388", "Nếu chỉ ghi tải học của môn Phân tích chuỗi thời gian vào bảng riêng của em thì ghi mấy tín chỉ?", "credits")
    course(DS, "MAT3399", "MAT3399 thì trước đó chương trình đòi em đã học môn nào rồi?", "prerequisites")
    course(DS, "MAT3381", "Trong bảng môn của ngành, mã MAT3381 tương ứng với tên đầy đủ nào?", "name")
    program(DS, "Nhóm V.2 tự chọn cần tích lũy tối thiểu bao nhiêu tín chỉ và khung liệt kê bao nhiêu tín chỉ?",
            key="V.2", notes="Giữ riêng 28 yêu cầu/63 liệt kê; tránh thay 63 bằng tổng nhóm con là 57.")
    course(DS, "MAT3397", "Em thấy mỗi chỗ ghi cách khác nhau, xin đọc số tín chỉ MAT3397 theo QD3569-2023 giúp em.", "credits")

    return cases
