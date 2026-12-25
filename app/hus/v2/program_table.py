"""One programme as a table in memory: the text the model reads, and the rules code applies to it."""

from __future__ import annotations

import re

from app.hus.f2_lookup import _course_name, _prerequisite_lines, prerequisite_status, title_norm
from app.hus.rag_loader import F2Course, HUSRAGData
from app.hus.v2.f2_answer import TYPE_LABELS, group_order, parent_groups

CODE = re.compile(r"\b[A-Z]{3}\d{4}[A-Z]?\b")


class ProgramTable:
    def __init__(self, data: HUSRAGData, major: str, version: str):
        self.program = data.get_f2_program(major=major, version=version)
        self.data, self.major, self.version = data, major, version
        self.courses = {c.course_code: c for c in data.f2_courses(major=major, version=version)}
        rules = sorted(data.f2_group_rules(major=major, version=version), key=lambda r: group_order(r["group_key"]))
        self.rules = {r["group_key"]: r for r in rules}
        self.members: dict[str, list[F2Course]] = {k: [] for k in self.rules}
        self.needed_by: dict[str, list[str]] = {}
        for c in self.courses.values():
            for key in dict.fromkeys(r["group_key"] for r in c.source_rows):
                self.members.setdefault(key, []).append(c)
            for p in c.prerequisites:
                self.needed_by.setdefault(p["prerequisite_course_code"], []).append(c.course_code)

    def children(self, key: str) -> list[str]:
        return [k for k in self.rules if k.startswith(key + ".")]

    def title(self, key: str) -> str:
        return self.rules[key]["group_title"].split(";")[0].strip()

    def count(self, key: str) -> str:
        found = self.members[key]
        required = sum(c.membership.get("course_type") == "required" for c in found)
        return f"{len(found)} môn, trong đó {required} bắt buộc, {len(found) - required} tự chọn"

    def minimum(self, key: str) -> str:
        value = self.rules[key].get("min_credits_if_selected")
        return "không ghi mức tối thiểu" if value is None else f"cần tối thiểu {value} tín chỉ"

    def groups_of(self, c: F2Course) -> list[str]:
        return list(dict.fromkeys(r["group_key"] for r in c.source_rows))

    def before(self, c: F2Course) -> str:
        """Courses to take first, worded like the fixed answer: "và" for all of them, "hoặc" for any of them."""
        if prerequisite_status(c) == "unknown":
            return "không ghi"
        rows = []
        for text in dict.fromkeys(r.get("prerequisite_source_text") or "" for r in c.source_rows):
            conditions = _prerequisite_lines(text, self.data, major=self.major, version=self.version)
            conditions = [line.replace("Một trong các môn: ", "") for line in conditions]
            rows.append(" và ".join(f"({x})" if " hoặc " in x and len(conditions) > 1 else x for x in conditions))
        shown = "; dòng nguồn khác ghi: ".join(r for r in rows if r) or "không ghi"
        return re.sub(CODE.pattern + r"(?: \(([^()]*)\))?", self._mark_missing, shown)

    def _mark_missing(self, match: re.Match[str]) -> str:
        if CODE.match(match[0])[0] in self.courses:
            return match[0]
        name = f"{match[1]}, " if match[1] else ""
        return f"{CODE.match(match[0])[0]} ({name}không có trong danh mục ngành)"

    def _elective_minimum(self) -> tuple[int, str]:
        """Credits a student must take in blocks that hold electives only; a choice between blocks counts once."""
        total, parts, seen = 0, [], set()
        for key, rule in self.rules.items():
            kinds = {c.membership.get("course_type") for c in self.members[key]}
            if self.children(key) or kinds != {"elective"} or "thay the khoa luan" in title_norm(rule["group_title"]):
                continue
            choice = next((s for s in (rule.get("group_note") or "").split(";") if "chon mot" in title_norm(s)), key)
            if choice in seen or rule.get("min_credits_if_selected") is None:
                continue
            seen.add(choice)
            total += rule["min_credits_if_selected"]
            parts.append(f"{key} ({rule['min_credits_if_selected']})")
        return total, ", ".join(parts)

    def text(self) -> str:
        source = (self.program.get("source_note") or "").split(" Nguồn:")[0]
        kinds = [c.membership.get("course_type") for c in self.courses.values()]
        total, parts = self._elective_minimum()
        lines = [
            f"Chương trình {self.program['major_name']} ({self.version}). {source}",
            # The faculty site lists these decisions "dành cho K67 trở đi"; K67 is the 2022 intake.
            "Áp dụng cho K67 (tuyển sinh 2022) và các khóa sau: K68, K69, K70, K71. Không áp dụng cho K66, K65, K64 và "
            "các khóa trước.",
            f"Tổng yêu cầu {self.program['credits_required']} tín chỉ. Không tính vào tổng: "
            f"{', '.join(sorted(self.not_counted()))}. Mọi môn khác đều tính, kể cả ngoại ngữ FLF ở khối I.",
            f"Danh mục có {len(kinds)} môn: {kinds.count('required')} bắt buộc, {kinds.count('elective')} tự chọn, "
            f"{kinds.count('thesis')} khóa luận.",
            f"Tín chỉ tự chọn phải tích lũy ở các khối chỉ gồm môn tự chọn: {total}, từ các khối {parts}; "
            "chưa kể một môn ngoại ngữ 5 tín chỉ chọn ở khối I.",
            "", "CÁC KHỐI",
        ]
        for key, rule in self.rules.items():
            note = (rule.get("group_note") or "").strip()
            extra = f" Ghi chú: {note}" if note and note != self.title(key) else ""
            inside = f" Gồm các khối {', '.join(self.children(key))}." if self.children(key) else ""
            lines.append(f"- {key} | {self.title(key)} | {self.minimum(key)} | {self.count(key)}.{inside}{extra}")
        for parent in parent_groups(self.rules):
            lines.append(f"- {parent} | khối cha, gồm {', '.join(self.children(parent))}")
        lines += ["", "CÁC MÔN (mã | tên | tín chỉ | loại | khối | học trước | mở ra)"]
        for c in self.courses.values():
            kind = c.membership.get("course_type")
            lines.append(" | ".join([
                f"- {c.course_code}", c.course["course_name"], str(c.course.get("credits")),
                TYPE_LABELS.get(kind, str(kind)), ", ".join(self.groups_of(c)), self.before(c),
                ", ".join(self.needed_by.get(c.course_code, [])) or "không",
            ]))
        missing = sorted(set(self.needed_by) - set(self.courses))
        if missing:
            lines.append(f"Mã ở cột học trước nhưng không có trong danh mục ngành: {', '.join(missing)}")
        return "\n".join(lines)

    def not_counted(self) -> set[str]:
        """Courses the block notes leave out of the credit total."""
        return {code for rule in self.rules.values() for part in (rule.get("group_note") or "").split(";")
                if "khong tinh vao tong" in title_norm(part) for code in CODE.findall(part)}

    def outside_named(self, question: str) -> list[str]:
        """Courses of other programmes that conditions here accept and the question names ("lập trình Python")."""
        text = f" {title_norm(question)} "
        titles = {title_norm(c.course["course_name"]) for c in self.courses.values()}
        outside = sorted({p for c in self.courses for options in self.conditions(c) for p in options} - set(self.courses))
        found = {code: title_norm(name) for code in outside
                 if (name := _course_name(self.data, code, major=self.major, version=self.version))}
        return [code for code, name in found.items() if name not in titles and f" {name} " in text]

    # --- rules -------------------------------------------------------------

    def in_group(self, key: str) -> list[F2Course]:
        """Courses of a block and of the blocks under it."""
        codes = {c.course_code for k in [key, *self.children(key)] for c in self.members.get(k, [])}
        return [c for c in self.courses.values() if c.course_code in codes]

    def conditions(self, code: str) -> list[set[str]]:
        """Every set must be met by one of its courses."""
        if code not in self.courses:
            return []
        groups: dict[int, set[str]] = {}
        for p in self.courses[code].prerequisites:
            groups.setdefault(p["group_no"], set()).add(p["prerequisite_course_code"])
        return list(groups.values()) or self._written_conditions(code)

    def _written_conditions(self, code: str) -> list[set[str]]:
        """Read from the source cell when its codes were never split up (MAT3423): a new line is "và", "/" is "hoặc"."""
        text = next((r["prerequisite_source_text"] for r in self.courses[code].source_rows
                     if r.get("prerequisite_source_text")), "")
        return [set(found) for line in re.sub(r"/\s*", "/", text).splitlines() if (found := CODE.findall(line))]

    def _usual(self, options: set[str]) -> set[str]:
        """The options this programme offers; a course of another programme only counts when the student took it."""
        return {c for c in options if c in self.courses} or options

    def direct(self, code: str) -> set[str]:
        return {c for options in self.conditions(code) for c in options}

    def needed_directly(self, code: str) -> list[str]:
        """The courses that list this one as a condition."""
        return [c for c in self.courses if code in self.direct(c)]

    def with_earlier(self, codes: set[str]) -> set[str]:
        """Taking Giải tích 2 means Giải tích 1 was taken as well."""
        done, todo = set(), list(codes)
        while todo:
            code = todo.pop()
            if code not in done:
                done.add(code)
                todo += [c for options in self.conditions(code) if len(self._usual(options)) == 1
                         for c in self._usual(options)]
        return done

    def blocked_by(self, missing: set[str]) -> set[str]:
        """Courses that cannot be taken, directly or through another course, while `missing` are not done."""
        blocked = set(missing)
        while True:
            more = {code for code in self.courses if code not in blocked and any(
                self._usual(options) <= blocked for options in self.conditions(code))}
            if not more:
                return blocked
            blocked |= more

    def path_to(self, code: str) -> list[str]:
        """All courses to take before `code`, in an order that works; of alternatives, the first on offer."""
        order: list[str] = []

        def visit(current: str, above: frozenset[str]) -> None:
            for options in sorted(self.conditions(current), key=sorted):
                offered = [c for c in self.courses if c in options]
                if offered and not options & set(order) and offered[0] not in above:
                    visit(offered[0], above | {offered[0]})
                    order.append(offered[0])
        visit(code, frozenset({code}))
        return order

    def name(self, code: str) -> str:
        """Title of a course; one of another programme is marked, and a bare code stays a code."""
        if code in self.courses:
            return self.courses[code].course["course_name"]
        name = _course_name(self.data, code, major=self.major, version=self.version)
        return f"{name} (ngoài ngành)" if name else f"{code} (không có trong danh mục ngành)"

    def condition_text(self, conditions: list[set[str]], *, outside: bool = False) -> str:
        """'(A hoặc B) và C' by name. Courses of other programmes only show on request, and only with a title."""
        parts = []
        for options in conditions:
            shown = [c for c in self.courses if c in options]
            if outside or not shown:
                others = sorted(c for c in options if c not in self.courses)
                shown += [c for c in others if not self.name(c).startswith(c)] or ([] if shown else others)
            parts.append(" hoặc ".join(dict.fromkeys(self.name(c) for c in shown)))
        parts = list(dict.fromkeys(parts))
        return " và ".join(f"({p})" if " hoặc " in p and len(parts) > 1 else p for p in parts)

    def before_short(self, code: str) -> str:
        return self.condition_text(self.conditions(code), outside=True) or "không ghi"
