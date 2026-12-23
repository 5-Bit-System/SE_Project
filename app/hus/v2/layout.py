"""The one place that turns answer fields into Markdown: same spacing and numbering for every answer.

    Summary sentence. [1]

    - **Title:** text [2]        or, for steps,        1. **Title:** text [2]

    Dữ liệu chưa có: ...

The chat screen draws bold, bullets with two indent levels and numbered steps, but no italics or tables.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

from app.hus.v2.contracts import AnswerParts, Point

_MARKER = re.compile(r"\s*\[[1-9]\d*(?:\s*,\s*[1-9]\d*)*\]")
_MARKER_BEFORE_SIGN = re.compile(r"\s*((?:\[\d+\])+)([.:,])(?=\s|$)")
# Chinese, Japanese, Korean, Cyrillic, Thai and Arabic letters; Greek stays, formulas use it.
_FOREIGN = re.compile("[\u0400-\u052f\u0600-\u06ff\u0e00-\u0e7f\u1100-\u11ff\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")
_LEAD = re.compile(r"^(?:#{1,6}\s+|[-*•+]\s+|\d{1,2}[.)]\s+)+")
_INLINE_ITEM = re.compile(r"\s+(?=\d{1,2}[.)]\s+\S)")


def plain_line(text: str) -> str:
    """One line without list signs, bold signs or typed source markers."""
    text = _MARKER.sub("", " ".join(text.split()).replace("**", "").replace("__", ""))
    text = _LEAD.sub("", text).strip()
    return text[:1].upper() + text[1:]


def tidy_markers(reply: str) -> str:
    """'... tín chỉ [1].' -> '... tín chỉ. [1]'; source lines ('Nguồn [1]: ...') stay as they are."""
    return "\n".join(line if line.startswith("Nguồn [") else _MARKER_BEFORE_SIGN.sub(r"\2 \1", line)
                     for line in reply.split("\n"))


def badly_written_text(text: str) -> bool:
    """The model sometimes drops the accents ('Hoc may nghien cuu...') or slips into Chinese ('phân类')."""
    letters = [c for c in text if c.isalpha()]
    # Accented letters are about a quarter of normal Vietnamese text.
    return bool(_FOREIGN.search(text)) or (
        len(letters) >= 40 and sum(not c.isascii() for c in letters) < 0.08 * len(letters))


def badly_written(parts: AnswerParts) -> bool:
    return badly_written_text(" ".join([parts.summary, *(f"{p.title} {p.text}" for p in parts.points)]))


def _split_inline_list(text: str) -> tuple[str, list[Point]]:
    """'Intro: 1. A: x 2. B: y' was typed as one paragraph; give the items back their own lines."""
    head, *items = _INLINE_ITEM.split(" ".join(text.split()))
    if len(items) < 2:
        return text, []
    points = []
    for item in items:
        title, colon, body = plain_line(item).partition(":")
        points.append(Point(title=title, text=body.strip()) if colon and body.strip() and len(title) <= 80
                      else Point(text=plain_line(item)[:700]))
    return head, points


def render(parts: AnswerParts, numbers: Mapping[int, int] | None = None, *, missing: str = "") -> str:
    """`numbers` maps a candidate number to its final citation number; without it no marker is shown."""
    def marks(sources: list[int]) -> str:
        found = sorted({numbers[n] for n in sources}) if numbers else []
        return " " + "".join(f"[{n}]" for n in found) if found else ""

    summary, extra = _split_inline_list(parts.summary)
    blocks = [plain_line(summary) + marks(parts.summary_sources)]
    lines = []
    for point in [*extra, *parts.points]:
        title, text = plain_line(point.title).rstrip(":."), plain_line(point.text)
        if text:
            lines.append((f"**{title}:** " if title else "") + text + marks(point.sources))
    ordered = parts.ordered or bool(extra)
    if lines:
        blocks.append("\n".join(f"{f'{i}.' if ordered else '-'} {line}" for i, line in enumerate(lines, 1)))
    if plain_line(missing):
        blocks.append(f"**Dữ liệu chưa có:** {plain_line(missing)}")
    return "\n\n".join(block for block in blocks if block.strip())
