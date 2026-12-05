"""Build AI/PDF/web/file citations from the selected release, not generated URLs."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Literal
import json
import re
from urllib.parse import urlsplit

from pydantic import ValidationError

from app.hus.citation_assets import CitationAssetError, CitationAssets, DEFAULT_ASSET_ROOT
from app.hus.rag_loader import MAJOR_CODES, F2Course, HUSRAGData, RAGChunk, RAGDataError
from app.hus.release_text import display_text
from app.schemas.hus import HUSCitation
from app.schemas.metadata import FieldEvidenceItem, Hours


_COURSE_FIELD_LOCATOR = re.compile(
    r"PDF page=(?P<page>[1-9]\d*); printed page=(?P<printed>[1-9]\d*); "
    r"row=(?P<row>[1-9]\d*|None); code=(?P<code>[A-Z]{3}\d{4}[A-Z]?); column=(?P<field>name_en|hours)"
)
_PDF_FOOTER = re.compile(
    r'(?m)^[ \t]*(?P<number>[0-9]{1,3})[ \t]*\r?\n(?:[ \t]*\r?\n)*'
    r'[ \t]*<!-- Page (?P<next_page>[1-9][0-9]*) -->[ \t]*$'
)

# These crawl pages link to PDFs whose bytes match the canonical release hashes.
_MIM_SITE = "http://mim.hus.vnu.edu.vn"
_PROGRAM_PUBLICATIONS = {
    "e6e33a8a489f7ab77f3db0c727cc4c837ba86f8f17a7eae17c9da08d3c066bd0": (
        "toanhoc", "101.%20To%C3%83%C2%A1n%20h%C3%A1%C2%BB%C2%8Dc-chu%C3%A1%C2%BA%C2%A9n%20final%20QD%203565%20Scan.pdf",
    ),
    "6c19e390ba61c1766e2826b055fe39b3987db25ef707263f60ce337347d87df8": (
        "toantin", "103.%20To%C3%83%C2%A1n%20tin-chu%C3%A1%C2%BA%C2%A9n%20final%20QD%203567%20Scan.pdf",
    ),
    "bc070d7ae3713f77c36817d960b73dec53dcdeacda5e25e557c37a732abe09ab": (
        "khmt-tt", "104.-KHMTTT-chu%C3%A1%C2%BA%C2%A9n%20final%20QD%203568%20Scan%20final.pdf",
    ),
    "b4b0289701a6c1e2b7d288ea880970a2a9f49d680dc6c3986d9b840d93083ab2": (
        "khoa-hoc-du-lieu", "105.-Khoa-h%C3%A1%C2%BB%C2%8Dc-d%C3%A1%C2%BB%C2%AF-li%C3%A1%C2%BB%C2%87u-"
        "chu%C3%A1%C2%BA%C2%A9n%20final%20Q%C3%84%C2%90%203569%20Scan.pdf",
    ),
}


def _compact(value):
    # Retain Vietnamese letters/accents so a different word cannot establish a page.
    return re.sub(r"[\W_]", "", display_text(value)[0].casefold())


def _web_url(value):
    if not isinstance(value, str) or any(c.isspace() for c in value):
        return None
    url = urlsplit(value)
    if url.scheme not in {"http", "https"} or not url.hostname or url.username or url.password:
        return None
    return value


class CitationResolver:
    def __init__(self, data: HUSRAGData, asset_root: Path = DEFAULT_ASSET_ROOT):
        self._data = data
        context = data.citation_context
        self.release_identity = data.release_identity
        self.sources = context["sources"]
        self.pdfs = {p["source_ref"]: p for p in context["canonical_pdfs"]}
        allowed = {p["sha256"] for p in self.pdfs.values()}
        allowed.update(c["sha256"] for s in self.sources.values()
                       if (c := s.get("recovered_capture")) and c["file_type"] in {"pdf", "docx"})
        asset_release = context.get('asset_release_sha256', data.release_identity['release_sha256'])
        self.assets = CitationAssets(asset_root, asset_release, allowed)
        pages = defaultdict(list)
        for page in context["recovered_pages"]:
            pages[page["document_id"]].append(page)
        self.pages = {key: sorted(values, key=lambda v: v["page"]) for key, values in pages.items()}

    def _file(self, base, sha, kind, pages=None, note=None):
        pages = pages or []
        if base["dataset"] == "f2" and kind == "pdf" and sha in _PROGRAM_PUBLICATIONS:
            slug, filename = _PROGRAM_PUBLICATIONS[sha]
            base["source_url"] = f"{_MIM_SITE}/sites/default/files/{filename}"
            base["metadata"] = {**base["metadata"], "source_page_url": f"{_MIM_SITE}/vi/{slug}"}
        base.update(evidence_kind=kind, display_label=base["label"], document_sha256=sha,
                    pdf_page=pages[0] if pages else None, pdf_pages=pages,
                    open_url=None, availability="missing", availability_note=note)
        try:
            if not sha:
                raise CitationAssetError(404, "missing", "Chưa có bản nguồn đã kiểm để mở.")
            info = self.assets.inspect(sha, base["pdf_page"])
            if pages and pages[-1] > info["page_count"]:
                raise CitationAssetError(422, "invalid_page", "Trang PDF không khớp văn bản.")
            url = f"/hus/sources/{sha}"
            if pages:
                url += f"?page={pages[0]}#page={pages[0]}"
            if kind == "pdf" and not pages:
                note = "Chưa xác định được trang trích dẫn; mở toàn văn PDF." + (" " + note if note else "")
            base.update(open_url=url, availability="available", media_type=info["media_type"], availability_note=note)
        except CitationAssetError as exc:
            base.update(availability=exc.availability, availability_note=str(exc))
        return HUSCitation(**base)

    def _quote_pages(self, source_id, quote):
        needle = _compact(quote)
        pages = self.pages.get(source_id, [])
        values = [_compact(p["text"]) for p in pages]
        joined = "".join(values)
        if not needle:
            return []
        matches = []
        start = joined.find(needle)
        while start >= 0:
            end, cursor, found = start + len(needle), 0, []
            for page, value in zip(pages, values):
                if cursor < end and cursor + len(value) > start:
                    found.append(page["page"])
                cursor += len(value)
            matches.append(found)
            start = joined.find(needle, start + 1)
        return matches[0] if matches and all(m == matches[0] for m in matches) else []

    def _pdf_footer_numbers(self, source_id, sha, quote, physical_pages):
        """Identify export-only numbers at PDF page boundaries with matching recovered prose."""
        if len(physical_pages) < 2:
            return {}
        recovered = {p['page']: p['text'] for p in self.pages.get(source_id, ())
                     if p['raw_sha256'] == sha and p['page'] in physical_pages}
        footers = {}
        for boundary in _PDF_FOOTER.finditer(quote):
            next_page = int(boundary['next_page'])
            if next_page - 1 not in recovered or next_page not in recovered:
                continue
            left = quote[:boundary.start()].rstrip().rsplit('\n', 1)[-1]
            right = quote[boundary.end():].lstrip().split('\n', 1)[0]
            before, after = _compact(left), _compact(right)
            last = recovered[next_page - 1].rstrip().rsplit('\n', 1)[-1]
            if (len(before) >= 12 and len(after) >= 12
                    and _compact(last).endswith(before) and _compact(recovered[next_page]).startswith(after)):
                footers[str(next_page)] = int(boundary['number'])
        return footers

    def chunk(self, chunk: RAGChunk, quote: str, number: int, *,
              quote_span: tuple[int, int] | None = None) -> HUSCitation:
        meta = chunk.metadata
        locator = meta["locator"]
        if quote_span is not None:
            start, end = quote_span
            body = meta.get("source_quote", chunk.text)
            if (chunk.dataset != "f1" or not 0 <= start < end <= len(body)
                    or quote != body[start:end] or type(locator.get("start_char")) is not int):
                raise RAGDataError("Invalid F1 excerpt span")
            offset = locator["start_char"]
            locator = {**locator, "start_char": offset + start, "end_char": offset + end}
        label = meta.get("citation_title", meta.get("citation_label", meta.get("title", chunk.chunk_id)))
        base = dict(citation_id=str(number), dataset=chunk.dataset, label=label,
                    source_url=_web_url(meta.get("source_url")), quote=quote, locator=locator,
                    review_status=meta["review_status"], content_origin=meta["content_origin"],
                    metadata={**meta, "locator": locator, "package_path": chunk.package_path,
                              "package_sha256": chunk.package_sha256})
        if meta["content_origin"] == "generated":
            base.update(label=f"kiến thức AI — {meta.get('course_code', '')} — {meta.get('course_name', '')}",
                        display_label="kiến thức AI", evidence_kind="ai", source_url=None,
                        source_id=meta.get("record_id"), availability="available", open_url=None)
            return HUSCitation(**base)
        sid = meta.get("document_id")
        source = self.sources.get(sid, meta.get("source_record", {}))
        capture = source.get("recovered_capture") or {}
        kind = capture.get("file_type")
        suffix = urlsplit(base["source_url"] or "").path.casefold()
        base["source_id"] = sid
        if kind == "pdf" or suffix.endswith(".pdf"):
            note = "Bản PDF khôi phục; chưa xác minh tương đương bản gốc lịch sử." if capture else None
            base["metadata"]["page_locator_basis"] = "normalized_quote_match_in_hash_bound_capture_not_visual_review"
            pages = self._quote_pages(sid, quote)
            sha = capture.get("sha256")
            if footers := self._pdf_footer_numbers(sid, sha, quote, pages):
                base["metadata"]["pdf_footer_numbers"] = footers
            return self._file(base, sha, "pdf", pages, note)
        if kind == "docx" or suffix.endswith((".docx", ".doc")):
            return self._file(base, capture.get("sha256"), "file", note="Tệp DOCX nguồn; không phải PDF.")
        return HUSCitation(**base, evidence_kind="web" if base["source_url"] else "unavailable",
                           display_label=label, open_url=base["source_url"],
                           availability="unverified" if base["source_url"] else "unavailable",
                           availability_note="URL web nguồn; chưa kiểm tra truy cập lại trong request.")

    def _program_document(self, base: dict, program: dict | None) -> HUSCitation:
        note = (program or {}).get("source_note") or ""
        matches = [name for name in self.pdfs if note.endswith(f": {name}")]
        if program is not None and base["metadata"]["scope"] == program["scope"] and len(matches) == 1:
            sha = self.pdfs[matches[0]]["sha256"]
            label = f"Quyết định {program['scope']['curriculum_version']} — {program['major_name']}"
            return self._file({**base, "label": label}, sha, "pdf")
        return HUSCitation(**base, evidence_kind="unavailable", display_label=base["label"],
                           availability="unavailable", availability_note="Chưa có PDF đúng phạm vi chương trình.")

    def program_record(self, record: dict, value: dict, number: int) -> HUSCitation:
        """Attach the decision PDF while keeping the canonical row as provenance."""
        citation = record["citation"]
        scope = record["scope"]
        program = self._data.get_f2_program(major=scope["major"], version=scope["curriculum_version"])
        base = dict(citation_id=str(number), dataset="f2", label=citation["title"],
                    source_id=citation["source_id"], source_url=None,
                    quote=json.dumps(value, ensure_ascii=False),
                    locator={"evidence_path": citation["evidence_path"], "json_pointer": citation["json_pointer"]},
                    review_status=record["catalog_review"]["status"], content_origin="structured_source_draft",
                    metadata={"scope": scope, "source_sha256": citation["source_sha256"],
                              "source_git_blob": citation["source_git_blob"],
                              "catalog_review": record["catalog_review"], **self.release_identity})
        return self._program_document(base, program)

    def refresh_program_link(self, citation: dict, major: str) -> dict:
        """Repair saved links only when the stored provenance matches this program."""
        metadata = citation.get("metadata")
        scope = metadata.get("scope") if isinstance(metadata, dict) else None
        if not isinstance(scope, dict) or scope.get("major") != major:
            return citation
        version = scope.get("curriculum_version")
        if not isinstance(version, str):
            return citation
        program = self._data.get_f2_program(major=major, version=version)
        if program is None or scope != program["scope"] or any(
            metadata.get(key) != program["citation"][key] for key in ("source_sha256", "source_git_blob")
        ):
            return citation
        try:
            saved = HUSCitation.model_validate(citation)
        except ValidationError:
            return citation
        base = saved.model_dump(exclude={"display_label", "evidence_kind", "open_url", "document_sha256",
                                         "pdf_page", "pdf_pages", "availability", "availability_note", "media_type"})
        base["source_url"] = None
        return self._program_document(base, program).model_dump(mode="json")

    def course_metadata(
        self, course: F2Course, field: Literal["name_en", "hours"], *, program_scope: dict | None,
    ) -> tuple[str | dict[str, int | None], list[HUSCitation]] | None:
        """Cite the transcribed field only after binding its locator to the selected course."""
        metadata = course.course_metadata
        if not isinstance(metadata, dict):
            return None
        values, fields = metadata.get("values"), metadata.get("field_evidence")
        if metadata.get("code") != course.course_code or not isinstance(values, dict) or not isinstance(fields, dict):
            return None
        record = course.provenance.get("portable_record", {})
        program_id = metadata.get("program_id")
        curriculum = course.curriculum
        major_code, cohort = curriculum["major_code"], curriculum["cohort_year"]
        if (not isinstance(program_id, str) or not program_id.endswith(f"_{major_code.lower()}_{cohort}")
                or MAJOR_CODES.get(major_code) != course.major or curriculum["curriculum_version"] != course.version):
            return None
        if program_scope is not None and (record.get("scope") != program_scope
                or record.get("course_code") != course.course_code
                or record.get("program_id") != program_id
                or program_scope.get("program_id") != program_id):
            return None
        evidence = fields.get(field)
        if not isinstance(evidence, list) or not evidence:
            return None
        value = values.get(field)
        try:
            if field == "hours":
                value = Hours.model_validate(value).model_dump(exclude_unset=True)
                if not any(hours is not None for hours in value.values()):
                    return None
            elif not isinstance(value, str) or not value.strip() or (record and record.get("name_en") != value):
                return None
            entries = [FieldEvidenceItem.model_validate(item) for item in evidence]
        except ValidationError:
            return None
        scope = program_scope or {"major": course.major, "curriculum_version": course.version}
        citations = []
        for number, item in enumerate(entries, 1):
            citation = self._course_field_citation(course, field, value, item, number, scope)
            if citation is None:
                return None
            citations.append(citation)
        return value, citations

    def _course_field_citation(
        self, course: F2Course, field: str, value: str | dict[str, int | None],
        item: FieldEvidenceItem, number: int, scope: dict,
    ) -> HUSCitation | None:
        match = _COURSE_FIELD_LOCATOR.fullmatch(item.locator)
        if (match is None or match["code"] != course.course_code or match["field"] != field
                or item.method != "transcription" or item.status == "conflict"):
            return None
        page = int(match["page"])
        row_number = None if match["row"] == "None" else int(match["row"])
        document = item.source_ref
        rows = [row for row in course.source_rows if (
            row["curriculum_id"], row["course_code"], row["pdf_document"], row["pdf_page"], row["source_row_number"],
        ) == (course.curriculum["curriculum_id"], course.course_code, document, page, row_number)]
        manifests = [
            source for source in course.provenance.get("source_manifests", ())
            if source["source_ref"] == document and source["decision"] == course.version
            and source["cohort_year"] == course.curriculum["cohort_year"]
            and page in source["pdf_table_pages"] and field in source["scope"]
        ]
        if len(rows) != 1 or len(manifests) != 1:
            return None
        sha = manifests[0]["sha256"]
        if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{64}", sha):
            return None
        record = course.provenance.get("portable_record", {})
        locators = record.get("citation", {}).get("pdf_locators", ())
        pdf = next((locator for locator in locators if (
            locator["document"], locator["page"], locator["row"], locator["sha256"],
        ) == (document, page, row_number, sha)), None)
        if record and (pdf is None or self.pdfs.get(document, {}).get("sha256") != sha):
            return None
        base = dict(
            citation_id=str(number), dataset="f2", label=document, source_id="canonical_f2:" + document,
            source_url=_web_url(pdf.get("url")) if pdf else None,
            quote=json.dumps({field: value}, ensure_ascii=False),
            locator={"source_ref": document, "pdf_page": page, "source_row_number": row_number,
                     "course_code": course.course_code, "field": field, "field_locator": item.locator},
            review_status=item.status, content_origin="structured_source_draft",
            metadata={"scope": scope, "course_code": course.course_code,
                      "field": "name" if field == "name_en" else field,
                      "field_evidence": item.model_dump(exclude_none=True), **self.release_identity},
        )
        return self._file(base, sha, "pdf", [page], "Trang và cột theo bản chép dữ kiện học phần.")

    def course_row(self, course: F2Course, row: dict, number: int, quote: str) -> HUSCitation:
        record = course.provenance.get("portable_record", {})
        locators = record.get("citation", {}).get("pdf_locators", [])
        pdf = next((p for p in locators if p["document"] == row["pdf_document"] and p["page"] == row["pdf_page"]), {})
        source = self.pdfs.get(row["pdf_document"], {})
        sha = pdf.get("sha256", source.get("sha256"))
        base = dict(citation_id=str(number), dataset="f2", label=row["pdf_document"],
                    source_id="canonical_f2:" + row["pdf_document"], source_url=_web_url(pdf.get("url")),
                    quote=quote, locator=row, review_status=course.review_status,
                    content_origin="structured_source_draft",
                    metadata={"provenance": course.provenance, "course_metadata": course.course_metadata,
                              "source_row_pointer": course.provenance["source_row_pointers"][number - 1]})
        return self._file(base, sha, "pdf", [row["pdf_page"]],
                          "Trang vật lý theo bản chép nguồn; giữ nguyên trạng thái review học vụ.")


def citation_line(citation: HUSCitation) -> str:
    label = citation.label
    if citation.evidence_kind == "file":
        label = "Tệp DOCX — " + label
    if citation.pdf_pages:
        label += "; trang PDF " + ", ".join(map(str, citation.pdf_pages))
    if citation.open_url:
        label += "; " + citation.open_url
    if citation.availability_note:
        label += "; " + citation.availability_note
    return f"Nguồn [{citation.citation_id}]: {label}"
