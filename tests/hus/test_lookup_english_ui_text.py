"""The lookup page's own wording has English copy; answers and user text are not rewritten."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parents[2] / "app" / "static"
TEXTS = [
    "Đã trả lời theo bảng chương trình đào tạo của ngành đã chọn.",
    "ⓘ Dữ liệu trích xuất từ QĐ ban hành CTĐT ĐHKHTN (QĐ 3565, 3567, 3568, 3569). Đối chiếu PDF gốc trong phần dẫn chứng.",
    "Hỏi đáp chương trình & môn học", "Trạng thái nguồn: đã kiểm duyệt", "Trang chương trình trên website Khoa",
    "Ngành đang tra cứu", "Phiên bản dữ liệu", "Trang 11 · Trạng thái nguồn: chưa xác minh",
    "Đoạn chat mới · ngành Khoa học dữ liệu.", "Đã tải lịch sử hội thoại Toán tin.", "3 đoạn chat",
    "Đang tìm thông tin trong dữ liệu của ngành đã chọn…", "Trích dẫn nguồn [2]",
]


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_lookup_wording_has_english_copy():
    script = (
        "global.window={};global.localStorage={getItem:()=>'en',setItem(){}};"
        "global.document={addEventListener(){},documentElement:{}};"
        f"require({json.dumps(str(STATIC / 'i18n.js'))});window.workspaceI18n.setLanguage;"
        f"console.log(JSON.stringify({json.dumps(TEXTS)}.map(window.workspaceI18n.translate)))"
    )
    done = subprocess.run(["node", "-e", script], capture_output=True, text=True, encoding="utf-8", check=True)
    left = [out for out in json.loads(done.stdout) if any(c in out for c in "ăâđêôơưạảấầậắằặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹ")]
    assert left == []
    said = dict(zip(TEXTS, json.loads(done.stdout), strict=True))
    assert said["Đoạn chat mới · ngành Khoa học dữ liệu."] == "New chat · programme Data Science."
    assert said["Đã tải lịch sử hội thoại Toán tin."] == "Loaded chat history for Mathematics and Computer Science."
