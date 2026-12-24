"""The five tools as the model sees them. The measured choice rate belongs to exactly these descriptions."""

from __future__ import annotations

from typing import Any

from app.hus.diagnostics import MAJOR_LABELS
from app.hus.v3.contracts import COURSE_INFO, COURSE_TEXT, PREREQUISITES, PROGRAM, PROGRAM_TEXT

_TEXT = {"type": "string"}
_LIST = {"type": "array", "items": _TEXT}
_MAJOR = {"type": "string", "enum": list(MAJOR_LABELS),
          "description": "Chỉ điền khi sinh viên hỏi về ngành KHÁC ngành đang chọn."}
SECTIONS = ("gioi_thieu", "viec_lam", "hoc_tiep", "muc_tieu")


def _tool(name: str, description: str, properties: dict[str, Any], required: tuple[str, ...] = ()) -> dict[str, Any]:
    return {"type": "function", "function": {"name": name, "description": description, "parameters": {
        "type": "object", "properties": properties, "required": list(required)}}}


TOOLS = [
    _tool(COURSE_INFO,
          "Số liệu của một hoặc nhiều môn cụ thể theo bảng chương trình: mã môn, số tín chỉ, số tiết, bắt buộc hay tự chọn, "
          "thuộc khối nào, có tính vào tổng tín chỉ không, môn phải học trước, và những môn cần môn này làm tiên quyết. "
          "Không có nội dung giảng dạy.",
          {"mon": {**_LIST, "description": "Mã môn trong danh sách. Không khớp môn nào thì ghi đúng tên sinh viên gõ."},
           "nganh": _MAJOR}, ("mon",)),
    _tool(PROGRAM,
          "Bảng chương trình của cả ngành hoặc một khối: tổng tín chỉ, các khối kiến thức, số tín chỉ phải chọn, quy định "
          "tính tín chỉ, danh sách và số lượng môn. Dùng khi hỏi về nhiều môn, về khối, hoặc lọc, tìm môn theo điều kiện. "
          "Hỏi khung chương trình, quy định, tổng tín chỉ thì để kieu=tong_quan; hỏi gồm những môn nào, mấy môn, hoặc khung "
          "chương trình kèm chi tiết các môn thì kieu=danh_sach. Hỏi môn nào ngành này có mà ngành kia không, môn chung "
          "hay môn khác nhau của hai ngành thì chỉ gọi MỘT lần với so_voi_nganh, không lấy danh sách của từng ngành.",
          {"kieu": {"type": "string", "enum": ["tong_quan", "danh_sach"]},
           "khoi": {**_LIST, "description": "Các mã khối được hỏi, ví dụ V.1. Bỏ trống khi hỏi cả ngành."},
           "loai": {"type": "string", "enum": ["bat_buoc", "tu_chon"],
                    "description": "Chỉ điền khi hỏi riêng môn bắt buộc hoặc tự chọn."},
           "chu_de": {**_TEXT, "description": "Lĩnh vực cần tìm môn, ví dụ thống kê."},
           "mon_thuoc_chu_de": {**_LIST, "description": "Mã mọi môn trong danh sách có tên thuộc lĩnh vực ở chu_de."},
           "so_tin_chi": {"type": "integer", "description": "Chỉ lấy môn đúng số tín chỉ này."},
           "xep_tin_chi": {"type": "string", "enum": ["nhieu_nhat", "it_nhat"]},
           "hoc_truoc": {"type": "string", "enum": ["khong_can", "co_can"],
                         "description": "khong_can: môn không cần học trước gì; co_can: môn có điều kiện học trước."},
           "can_mon": {**_LIST, "description": "Chỉ lấy môn cần học trước các mã này."},
           "trong_cac_mon": {**_LIST, "description": "Chỉ lọc trong các mã này, khi sinh viên nói về danh sách vừa nêu."},
           "tru_mon": {**_LIST, "description": "Các mã môn bị loại ra."},
           "nganh": _MAJOR,
           "so_voi_nganh": {"type": "string", "enum": list(MAJOR_LABELS),
                            "description": "Ngành thứ hai, chỉ khi so môn học của hai ngành; ngành thứ nhất là nganh. "
                                           "Ví dụ môn của A mà B không học: nganh=A, so_voi_nganh=B."},
           "kieu_so": {"type": "string", "enum": ["chi_co", "chung", "khac_nhau"],
                       "description": "chi_co: môn ngành thứ nhất có mà ngành thứ hai không có; chung: môn cả hai ngành "
                                      "đều có; khac_nhau: môn riêng của từng ngành."}}, ("kieu",)),
    _tool(PREREQUISITES,
          "Kiểm tra điều kiện học trước: một môn có đăng ký được không khi sinh viên nói đã học, chưa học hoặc trượt môn "
          "khác; sau khi học xong hay trượt một môn thì học được, bị chặn môn nào; môn nào phải học trước môn nào; cả "
          "chuỗi môn phải qua để tới một môn.",
          {"mon_muon_hoc": {**_LIST, "description": "Mã các môn muốn học. Bỏ trống khi hỏi chung học được môn nào."},
           "da_hoc": {**_LIST, "description": "Mã các môn đã qua."},
           "chua_hoc": {**_LIST, "description": "Mã các môn chưa học hoặc trượt."},
           "ca_chuoi": {"type": "boolean", "description": "true khi hỏi toàn bộ chuỗi môn từ đầu tới môn muốn học."}}),
    _tool(PROGRAM_TEXT, "Đọc tài liệu giới thiệu NGÀNH theo mục.",
          {"muc": {"type": "string", "enum": list(SECTIONS), "description":
                   "gioi_thieu: ngành là gì, lịch sử; viec_lam: vị trí, nơi làm việc; hoc_tiep: học sau đại học; "
                   "muc_tieu: mục tiêu đào tạo, chuẩn đầu ra."},
           "nganh": _MAJOR}, ("muc",)),
    _tool(COURSE_TEXT,
          "Đọc phần mô tả bên trong một hoặc nhiều MÔN: môn dạy gì, mục tiêu môn, chủ đề, cách học, cách tự kiểm tra, "
          "cách tính điểm, giáo trình. "
          "Không có số tín chỉ hay môn học trước.",
          {"mon": {**_LIST, "description": "Mã môn trong danh sách."}}, ("mon",)),
]
