from datetime import date, time

from pydantic import BaseModel, ConfigDict, Field, model_validator


class LessonCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=240)
    topic: str | None = Field(default=None, max_length=500)
    lesson_date: date
    time_from: time
    time_to: time
    status: str = Field(default="PLANNED", min_length=1, max_length=80)
    subject_name: str | None = Field(default=None, max_length=240)
    room_name: str | None = Field(default=None, max_length=240)
    teacher_names: list[str] = Field(default_factory=list, max_length=50)
    #: Native teacher ids. `teacher_names` remains the display copy an
    #: import fills in; this is what survives a teacher being renamed.
    teacher_ids: list[str] = Field(default_factory=list, max_length=50)
    group_names: list[str] = Field(default_factory=list, max_length=50)
    customer_names: list[str] = Field(default_factory=list, max_length=500)
    note: str | None = Field(default=None, max_length=4000)

    @model_validator(mode="after")
    def valid_time_range(self) -> "LessonCreate":
        if self.time_to <= self.time_from:
            raise ValueError("time_to must be later than time_from")
        return self


class LessonUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=1, max_length=240)
    topic: str | None = Field(default=None, max_length=500)
    lesson_date: date | None = None
    time_from: time | None = None
    time_to: time | None = None
    status: str | None = Field(default=None, min_length=1, max_length=80)
    subject_name: str | None = Field(default=None, max_length=240)
    room_name: str | None = Field(default=None, max_length=240)
    teacher_names: list[str] | None = Field(default=None, max_length=50)
    teacher_ids: list[str] | None = Field(default=None, max_length=50)
    group_names: list[str] | None = Field(default=None, max_length=50)
    customer_names: list[str] | None = Field(default=None, max_length=500)
    note: str | None = Field(default=None, max_length=4000)
