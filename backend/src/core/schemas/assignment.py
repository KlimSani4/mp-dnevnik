"""Assignment and task schemas."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator

from src.core.models.assignment import TaskState
from src.core.models.subject_content import WorkKind
from src.core.schemas.schedule import SubjectResponse

# Название по умолчанию для работы без названия: «Лабораторная работа №6»
KIND_TITLES: dict[WorkKind, str] = {
    WorkKind.LAB: "Лабораторная работа",
    WorkKind.PRACTICE: "Практическая работа",
    WorkKind.HOMEWORK: "Домашняя работа",
    WorkKind.TEST: "Контрольная работа",
    WorkKind.COURSEWORK: "Курсовая работа",
    WorkKind.OTHER: "Работа",
}


def auto_title(kind: WorkKind | str, number: int | None) -> str:
    base = KIND_TITLES[WorkKind(kind)]
    return f"{base} №{number}" if number is not None else base


class AssignmentBase(BaseModel):
    """Base assignment schema."""

    title: str = Field(..., min_length=1, max_length=255)
    description: str | None = None
    deadline: datetime | None = None
    priority: str = Field("normal", pattern="^(low|normal|high|urgent)$")
    link: str | None = Field(None, max_length=512)
    max_points: float | None = Field(None, ge=0, le=1000)
    # Тип работы: лаба, практика, ДЗ, КР…; None — обычное задание. Лабы идут в допуск
    kind: WorkKind | None = None
    number: int | None = Field(None, ge=0, le=999)


class AssignmentCreate(AssignmentBase):
    """Assignment creation schema.

    У работы (лаба, ДЗ…) название можно не писать: станет «Лабораторная работа №6».
    """

    title: str = Field("", max_length=255)
    group_id: uuid.UUID
    subject_id: uuid.UUID
    is_personal: bool = False

    @model_validator(mode="after")
    def _default_title(self) -> "AssignmentCreate":
        self.title = self.title.strip()
        if not self.title:
            if self.kind is None:
                raise ValueError("title is required for an assignment without a work type")
            self.title = auto_title(self.kind, self.number)
        return self


class AssignmentUpdate(BaseModel):
    """Assignment update schema."""

    # Пустая строка у работы — название по типу и номеру (см. AssignmentCreate)
    title: str | None = Field(None, max_length=255)
    description: str | None = None
    deadline: datetime | None = None
    priority: str | None = Field(None, pattern="^(low|normal|high|urgent)$")
    link: str | None = None
    is_personal: bool | None = None
    max_points: float | None = Field(None, ge=0, le=1000)
    kind: WorkKind | None = None
    number: int | None = Field(None, ge=0, le=999)


class AssignmentResponse(AssignmentBase):
    """Assignment response schema."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    group_id: uuid.UUID
    subject_id: uuid.UUID
    author_id: uuid.UUID
    votes_up: int
    votes_down: int
    is_verified: bool
    is_personal: bool
    semester: int | None = None
    created_at: datetime
    updated_at: datetime


class AssignmentWithSubject(AssignmentResponse):
    """Assignment with subject info."""

    subject: SubjectResponse


class VoteCreate(BaseModel):
    """Vote creation schema."""

    vote: int = Field(..., ge=-1, le=1)


class VoteResponse(BaseModel):
    """Vote response schema."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    assignment_id: uuid.UUID
    user_id: uuid.UUID
    vote: int


class TaskStatusBase(BaseModel):
    """Base task status schema."""

    state: TaskState = TaskState.TODO
    points: float | None = None


class TaskStatusUpdate(BaseModel):
    """Task status update schema.

    points: полученный балл. Не передан — не трогаем, null — стереть (#165).
    """

    state: TaskState
    points: float | None = Field(None, ge=0, le=1000)


class TaskStatusResponse(TaskStatusBase):
    """Task status response schema."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    student_id: uuid.UUID
    assignment_id: uuid.UUID
    created_at: datetime
    updated_at: datetime


class TaskWithAssignment(TaskStatusResponse):
    """Task with assignment info."""

    assignment: AssignmentWithSubject


class BulkTaskUpdateItem(BaseModel):
    """Single item in bulk task update."""

    assignment_id: uuid.UUID
    state: TaskState


class BulkTaskUpdate(BaseModel):
    """Bulk task update request."""

    updates: list[BulkTaskUpdateItem] = Field(..., min_length=1, max_length=50)
