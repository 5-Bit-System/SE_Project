"""A document of the student's own programme that is very old is announced at the start as well."""

from app.hus.citations import CitationResolver
from app.hus.rag_loader import HUSRAGData
from app.hus.v3.contracts import Scope
from app.hus.v3.course_sources import source_for
from app.hus.v3.reply import build
from app.hus.v3.tools_text import course_text


def test_old_document_is_announced_first():
    data = HUSRAGData.load_current()
    version = dict(data.program_scopes().values())["mathematics"]
    scope = Scope(data, CitationResolver(data), "mathematics", version, "học gì")
    old = [c for c in scope.table.courses if (s := source_for(c, "mathematics")) and s.major == "mathematics" and s.year < 2015]
    assert old
    for code in old:
        reply = build("{{KQ1}}", [course_text({"mon": [code]}, scope)], scope).reply
        assert reply.startswith("Phần nội dung môn") and "tài liệu đã cũ" in reply.split("\n")[0]
