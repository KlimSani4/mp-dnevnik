"""Database models."""

from src.core.models.assignment import Assignment, AssignmentVote, TaskState, TaskStatus
from src.core.models.base import Base, TimestampMixin, UUIDMixin
from src.core.models.group import Group, GroupChat, Student, StudentRole
from src.core.models.moderation import (
    ApplicationStatus,
    SupportRequest,
    SupportStatus,
    TeacherApplication,
)
from src.core.models.notification import Notification, NotificationPreference, NotificationType
from src.core.models.queue import (
    LabQueue,
    LabQueueEntry,
    LabQueueSwap,
    QueueEntryStatus,
    QueueMode,
    QueueStatus,
    SwapStatus,
)
from src.core.models.schedule import (
    OverrideScope,
    OverrideType,
    ScheduleChange,
    ScheduleChangeKind,
    ScheduleEntry,
    ScheduleOverride,
    Subject,
)
from src.core.models.semester import ControlType, Semester, SubjectSemester
from src.core.models.subject_content import (
    ContentStatus,
    MaterialKind,
    SubjectMaterial,
    SubjectTag,
    WorkKind,
)
from src.core.models.user import AuditLog, ConsentRecord, Identity, User

__all__ = [
    # Subject content (#165)
    "ContentStatus",
    "MaterialKind",
    "SubjectMaterial",
    "SubjectTag",
    "WorkKind",
    # Base
    "Base",
    "UUIDMixin",
    "TimestampMixin",
    # User
    "User",
    "Identity",
    "AuditLog",
    "ConsentRecord",
    # Group
    # Moderation
    "SupportRequest",
    "SupportStatus",
    "TeacherApplication",
    "ApplicationStatus",
    "Group",
    "GroupChat",
    "Student",
    "StudentRole",
    # Schedule
    "Subject",
    "ScheduleEntry",
    "ScheduleOverride",
    "ScheduleChange",
    "ScheduleChangeKind",
    "OverrideScope",
    "OverrideType",
    # Assignment
    "Assignment",
    "AssignmentVote",
    "TaskStatus",
    "TaskState",
    # Semester
    "Semester",
    "SubjectSemester",
    "ControlType",
    # Notification
    "Notification",
    "NotificationPreference",
    "NotificationType",
    # Lab queue (#62)
    "LabQueue",
    "LabQueueEntry",
    "LabQueueSwap",
    "QueueMode",
    "QueueStatus",
    "QueueEntryStatus",
    "SwapStatus",
]
