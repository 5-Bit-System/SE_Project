"""Input contracts of the course-suggestion chat. The stored state is checked for shape and size only."""

import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

MAX_STATE_BYTES = 131072

Code = Annotated[str, Field(max_length=40)]
Id = Annotated[str, Field(max_length=100)]
TopicId = Annotated[str, Field(max_length=60)]
Text = Annotated[str, Field(max_length=300)]
LongText = Annotated[str, Field(max_length=2000)]
Year = Annotated[int, Field(ge=2000, le=2100)]
Semester = Annotated[int, Field(ge=1, le=3)]
ProgramId = Annotated[str, Field(min_length=1, max_length=100)]
QuestionKind = Literal["studying", "track", "path", "priority", "credits", "topics", "orientation"]
Studying = Annotated[list[Code], Field(max_length=30)]
Own = Annotated[list[Code], Field(max_length=20)]
Removed = Annotated[list[Code], Field(max_length=50)]
StudiedWith = Annotated[list[Code], Field(max_length=5)]  # prerequisites taken in the same term
Kinds = Annotated[list[QuestionKind], Field(max_length=10)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Settings(Strict):
    priority: Literal["balanced", "graduation", "direction"] = "balanced"
    credits: int = Field(default=16, ge=1, le=30)
    creditsTouched: bool = False
    light: bool = False
    topics: Annotated[list[TopicId], Field(max_length=2)] = []
    orientation: Literal["", "theory", "practice", "research"] = ""
    track: Id = ""
    path: Id = ""


class Reference(Strict):
    code: Code
    name: Text
    name_en: Text | None = None


class Course(Strict):
    """A row made by toCourse() in recommendation-planner-model.mjs."""

    code: Code
    credits: int = Field(ge=0, le=30)
    name: Text
    name_en: Text | None = None
    requirement_type: Code = ""
    group_name: Text | None = None
    needs_in_progress: Annotated[list[Reference], Field(max_length=100)] | None = None
    unlocks: Annotated[list[Reference], Field(max_length=100)] | None = None
    is_retake: bool = False
    is_improvement: bool = False
    fits_direction: bool | None = None
    studied_with: StudiedWith = []


Courses = Annotated[list[Course], Field(max_length=40)]


class HistoryEntry(Strict):
    """One undo step."""

    label: Text = ""
    settings: Settings
    studying: Studying = []
    list: Courses
    own: Own = []
    removed: Removed = []
    revision: Id = ""


class Saved(Strict):
    id: Id
    version: int = Field(ge=1)
    signature: str = Field(max_length=5000)


class Item(Strict):
    head: Text = ""
    text: LongText


class Message(Strict):
    who: Literal["bot", "user"]
    text: LongText = ""
    items: Annotated[list[Item], Field(max_length=40)] = []
    quiet: Annotated[list[LongText], Field(max_length=10)] = []
    line: str = Field(default="", max_length=700)
    card: Literal[True] = True
    edit: QuestionKind = "studying"  # Defaults are never stored: only what was sent is kept.
    q: Text = ""
    link: Literal["lookup", "tools", "profile", "path"] = "lookup"


History = Annotated[list[HistoryEntry], Field(max_length=10)]
Messages = Annotated[list[Message], Field(max_length=200)]


class ChatState(Strict):
    v: Literal[1]
    stage: Literal["intro", "chat"]
    step: str = Field(default="", max_length=20)
    answered: Kinds = []
    queue: Kinds = []
    settings: Settings
    draft: Settings | None = None
    studying: Studying = []
    list: Courses = []
    own: Own = []
    removed: Removed = []
    revision: Id = ""
    saved: Saved | None = None
    history: History = []
    messages: Messages = []


class TermQuery(BaseModel):
    """Query parameters arrive as text, so this one model is not strict."""

    model_config = ConfigDict(extra="forbid")
    academic_year_start: Year
    semester: Semester


class SaveChat(Strict):
    academic_year_start: Year
    semester: Semester
    program_id: ProgramId
    state: ChatState
    expected_version: Annotated[int, Field(ge=1, le=2_000_000_000)] | None

    def stored_state(self) -> str:
        """The text PostgreSQL keeps (`jsonb::text` uses the same spacing). Raises ValueError on bad text."""
        state = self.state.model_dump(mode="json", exclude_unset=True)
        if _has_nul(state) or "\x00" in self.program_id:
            raise ValueError("nul_character")
        text = json.dumps(state, ensure_ascii=False)
        text.encode()  # A lone surrogate cannot be stored.
        return text


def _has_nul(value) -> bool:
    """PostgreSQL text and jsonb cannot hold U+0000."""
    if isinstance(value, str):
        return "\x00" in value
    if isinstance(value, dict):
        value = value.values()
    elif not isinstance(value, list):
        return False
    return any(map(_has_nul, value))


class CatalogRequest(Strict):
    program_id: ProgramId
    selected_track_id: Id | None = None
    selected_graduation_path_id: Id | None = None


class OptionsRequest(CatalogRequest):
    course_codes: list[Code] = Field(max_length=200)


class QuestionOption(Strict):
    id: Id
    label: Text


class Question(Strict):
    kind: Code
    options: list[QuestionOption] = Field(default_factory=list, max_length=100)


class InterpretRequest(CatalogRequest):
    message: str = Field(min_length=1, max_length=500)
    language: Literal["vi", "en"] = "vi"
    list_codes: list[Code] = Field(default_factory=list, max_length=20)
    question: Question | None = None

    @model_validator(mode="after")
    def not_blank(self):
        if not self.message.strip():
            raise ValueError("blank_message")
        return self


ReplyCodes = Annotated[list[Code], Field(max_length=20)]


class ReplyCourse(Strict):
    code: Code
    kind: Literal["required", "elective", "graduation", "retake", "improvement", "other"]
    group: Id = ""
    topics: Annotated[list[TopicId], Field(max_length=2)] = []
    orientation: bool = False
    needs: ReplyCodes = []
    opens: Annotated[list[Code], Field(max_length=100)] = []
    studied_with: StudiedWith = []


class ReplyRequest(CatalogRequest):
    """Facts of the list on screen, as codes and ids only: no free text is accepted."""

    language: Literal["vi", "en"]
    event: Literal["first", "recomputed", "swapped", "dropped", "added"]
    priority: Literal["", "graduation", "direction", "light", "balanced"] = ""
    topics: Annotated[list[TopicId], Field(max_length=2)] = []
    orientation: Literal["", "theory", "practice", "research"] = ""
    courses: Annotated[list[ReplyCourse], Field(max_length=20)]
    added: ReplyCodes = []
    removed: ReplyCodes = []
    later: ReplyCodes = []
    thesis: Literal["", "now", "later"] = ""
