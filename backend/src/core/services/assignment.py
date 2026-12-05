"""Assignment service."""

import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from src.core.models.assignment import Assignment, TaskState
from src.core.repositories.assignment import (
    AssignmentRepository,
    AssignmentVoteRepository,
    TaskStatusRepository,
)
from src.core.repositories.group import GroupRepository, StudentRepository
from src.core.repositories.schedule import SubjectRepository
from src.core.repositories.user import AuditLogRepository
from src.core.schemas.assignment import (
    AssignmentCreate,
    AssignmentUpdate,
    AssignmentWithSubject,
    BulkTaskUpdate,
    TaskStatusResponse,
    TaskWithAssignment,
    auto_title,
)
from src.core.schemas.dashboard import TaskProgress
from src.shared.exceptions import AuthorizationError, NotFoundError, ValidationError

logger = logging.getLogger(__name__)


class AssignmentService:
    """Assignment and task management service."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.assignment_repo = AssignmentRepository(session)
        self.vote_repo = AssignmentVoteRepository(session)
        self.task_repo = TaskStatusRepository(session)
        self.group_repo = GroupRepository(session)
        self.student_repo = StudentRepository(session)
        self.subject_repo = SubjectRepository(session)
        self.audit_repo = AuditLogRepository(session)

    async def _semester_for(self, group_id: uuid.UUID, deadline: datetime | None) -> int | None:
        """Семестр группы на дату дедлайна (по МСК), без дедлайна — на сегодня."""
        from src.core.academic import term_for
        from src.core.services.schedule import moscow_today

        group = await self.group_repo.get(group_id)
        if not group:
            return None
        day = (deadline + timedelta(hours=3)).date() if deadline else moscow_today()
        term = term_for(group.code, day)
        return term.semester if term else None

    async def create_assignment(
        self,
        data: AssignmentCreate,
        author_id: uuid.UUID,
    ) -> Assignment:
        """Create new assignment."""
        # Verify user is member of the group
        student = await self.student_repo.get_by_user_and_group(author_id, data.group_id)
        if not student:
            raise AuthorizationError("Not a member of this group")

        # Verify subject exists
        subject = await self.subject_repo.get(data.subject_id)
        if not subject:
            raise NotFoundError("Subject not found")
        # Задание на вариант по подгруппе («… 1 п/г») — к базовому предмету (#170)
        subject_id = subject.parent_id or subject.id

        assignment = await self.assignment_repo.create(
            group_id=data.group_id,
            subject_id=subject_id,
            title=data.title,
            description=data.description,
            deadline=data.deadline,
            priority=data.priority,
            link=data.link,
            author_id=author_id,
            is_personal=data.is_personal,
            max_points=data.max_points,
            kind=data.kind,
            number=data.number,
            semester=await self._semester_for(data.group_id, data.deadline),
        )

        await self.audit_repo.log(
            action="assignment_created",
            user_id=author_id,
            resource="assignment",
            resource_id=str(assignment.id),
        )
        await self.session.commit()

        logger.info(
            "Assignment created",
            extra={
                "assignment_id": str(assignment.id),
                "author_id": str(author_id),
            },
        )

        return assignment

    async def get_assignment(
        self,
        assignment_id: uuid.UUID,
    ) -> AssignmentWithSubject:
        """Get assignment by ID."""
        assignment = await self.assignment_repo.get_with_subject(assignment_id)
        if not assignment:
            raise NotFoundError("Assignment not found")
        return AssignmentWithSubject.model_validate(assignment)

    async def get_group_assignments(
        self,
        group_id: uuid.UUID,
        *,
        subject_id: uuid.UUID | None = None,
        upcoming_only: bool = False,
        search: str | None = None,
        priorities: list[str] | None = None,
        offset: int = 0,
        limit: int = 50,
        viewer_id: uuid.UUID | None = None,
    ) -> list[AssignmentWithSubject]:
        """Get assignments for a group.

        Personal assignments (is_personal=True) are only visible to their author.
        """
        assignments = await self.assignment_repo.get_group_assignments(
            group_id,
            subject_id=subject_id,
            upcoming_only=upcoming_only,
            search=search,
            priorities=priorities,
            offset=offset,
            limit=limit,
        )
        # Filter out personal assignments not belonging to the viewer
        if viewer_id is not None:
            assignments = [
                a
                for a in assignments
                if not getattr(a, "is_personal", False) or a.author_id == viewer_id
            ]
        return [AssignmentWithSubject.model_validate(a) for a in assignments]

    async def update_assignment(
        self,
        assignment_id: uuid.UUID,
        data: AssignmentUpdate,
        user_id: uuid.UUID,
    ) -> AssignmentWithSubject:
        """Update assignment."""
        assignment = await self.assignment_repo.get(assignment_id)
        if not assignment:
            raise NotFoundError("Assignment not found")

        # Only author or starosta can update
        if assignment.author_id != user_id:
            student = await self.student_repo.get_by_user_and_group(user_id, assignment.group_id)
            if not student or student.role == "student":
                raise AuthorizationError("Cannot update this assignment")

        update_data = data.model_dump(exclude_unset=True)
        if "title" in update_data and not (update_data["title"] or "").strip():
            kind = update_data.get("kind", assignment.kind)
            if not kind:
                raise ValidationError("Title is required for an assignment without a work type")
            number = update_data.get("number", assignment.number)
            update_data["title"] = auto_title(kind, number)
        elif (
            "title" not in update_data
            and ({"kind", "number"} & update_data.keys())
            and assignment.kind
            and assignment.title == auto_title(assignment.kind, assignment.number)
        ):
            # Название было автоматическим — следует за типом и номером
            kind = update_data.get("kind", assignment.kind)
            if kind:
                update_data["title"] = auto_title(
                    kind, update_data.get("number", assignment.number)
                )
        if "deadline" in update_data:
            update_data["semester"] = await self._semester_for(
                assignment.group_id, update_data["deadline"]
            )
        # Не через repo.update: тот пропускает None, а здесь null — осознанная очистка
        # (снять баллы, тип, дедлайн). Обязательные поля схема не даёт обнулить.
        for key, value in update_data.items():
            if value is None and key in ("title", "priority", "is_personal"):
                continue
            setattr(assignment, key, value)
        await self.session.commit()

        return await self.get_assignment(assignment_id)

    async def delete_assignment(
        self,
        assignment_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> None:
        """Delete assignment."""
        assignment = await self.assignment_repo.get(assignment_id)
        if not assignment:
            raise NotFoundError("Assignment not found")

        # Only author or starosta can delete
        if assignment.author_id != user_id:
            student = await self.student_repo.get_by_user_and_group(user_id, assignment.group_id)
            if not student or student.role == "student":
                raise AuthorizationError("Cannot delete this assignment")

        await self.assignment_repo.delete(assignment)
        await self.session.commit()

    async def vote_assignment(
        self,
        assignment_id: uuid.UUID,
        user_id: uuid.UUID,
        vote: int,
    ) -> None:
        """Vote on assignment (confirm/deny)."""
        assignment = await self.assignment_repo.get(assignment_id)
        if not assignment:
            raise NotFoundError("Assignment not found")

        # Verify user is member of the group
        student = await self.student_repo.get_by_user_and_group(user_id, assignment.group_id)
        if not student:
            raise AuthorizationError("Not a member of this group")

        # Normalize vote to -1 or 1
        normalized_vote = 1 if vote > 0 else -1

        await self.vote_repo.upsert_vote(assignment_id, user_id, normalized_vote)
        await self.assignment_repo.update_vote_counts(assignment_id)
        await self.session.commit()

    async def get_upcoming_deadlines(
        self,
        group_id: uuid.UUID,
        *,
        days: int = 7,
        limit: int = 10,
    ) -> list[AssignmentWithSubject]:
        """Get upcoming deadlines for notifications."""
        assignments = await self.assignment_repo.get_upcoming_deadlines(
            group_id, days=days, limit=limit
        )
        return [AssignmentWithSubject.model_validate(a) for a in assignments]

    async def get_user_tasks(
        self,
        user_id: uuid.UUID,
        group_id: uuid.UUID,
        *,
        state: TaskState | None = None,
    ) -> list[TaskWithAssignment]:
        """Get user's task statuses — merged with all group assignments.

        For every group assignment we return a task: an explicit TaskStatus row
        if the student has interacted with the assignment, or a synthesized
        TODO row otherwise. This way newly-created assignments immediately
        show up in the board without requiring eager TaskStatus creation.
        """
        import uuid as _uuid
        from datetime import datetime as _dt

        from src.core.models.assignment import TaskState as _TaskState

        student = await self.student_repo.get_by_user_and_group(user_id, group_id)
        if not student:
            raise NotFoundError("Not a member of this group")

        existing_tasks = await self.task_repo.get_student_tasks(
            student.id,
            state=None,  # fetch all, filter locally to correctly merge
            with_assignment=True,
        )
        by_assignment_id = {t.assignment_id: t for t in existing_tasks}

        assignments = await self.assignment_repo.get_group_assignments(
            group_id,
            limit=500,
        )
        # Filter personal assignments — only show to their author
        assignments = [
            a for a in assignments if not getattr(a, "is_personal", False) or a.author_id == user_id
        ]

        now = _dt.now(tz=UTC)
        result: list[TaskWithAssignment] = []
        for a in assignments:
            if a.id in by_assignment_id:
                t = by_assignment_id[a.id]
                if state is not None and t.state != state:
                    continue
                result.append(TaskWithAssignment.model_validate(t))
            else:
                if state is not None and state != _TaskState.TODO:
                    continue
                # Synthesize a TODO task pointing at this assignment.
                synthetic = {
                    "id": _uuid.uuid4(),
                    "student_id": student.id,
                    "assignment_id": a.id,
                    "state": _TaskState.TODO,
                    "created_at": a.created_at or now,
                    "updated_at": a.created_at or now,
                    "assignment": a,
                }
                result.append(TaskWithAssignment.model_validate(synthetic))

        # Sort by updated_at desc, matching prior behavior
        result.sort(key=lambda t: t.updated_at, reverse=True)
        return result

    async def update_task_status(
        self,
        user_id: uuid.UUID,
        assignment_id: uuid.UUID,
        state: TaskState,
        points: float | None = None,
        *,
        set_points: bool = False,
    ) -> TaskStatusResponse:
        """Update user's task status.

        set_points: менять ли полученный балл (points=None при этом стирает его, #165).
        """
        assignment = await self.assignment_repo.get(assignment_id)
        if not assignment:
            raise NotFoundError("Assignment not found")

        student = await self.student_repo.get_by_user_and_group(user_id, assignment.group_id)
        if not student:
            raise AuthorizationError("Not a member of this group")

        task = await self.task_repo.get_or_create(student.id, assignment_id)
        task = await self.task_repo.update_state(task, state)
        if set_points:
            task.points = points
        await self.session.commit()
        # updated_at обновляет БД: после UPDATE атрибут истёк, без refresh — MissingGreenlet
        await self.session.refresh(task)

        return TaskStatusResponse(
            id=task.id,
            student_id=task.student_id,
            assignment_id=task.assignment_id,
            state=task.state,
            points=task.points,
            created_at=task.created_at,
            updated_at=task.updated_at,
        )

    async def bulk_update_tasks(
        self,
        user_id: uuid.UUID,
        data: BulkTaskUpdate,
    ) -> list[TaskStatusResponse]:
        """Bulk update task statuses."""
        results: list[TaskStatusResponse] = []

        for item in data.updates:
            assignment = await self.assignment_repo.get(item.assignment_id)
            if not assignment:
                raise NotFoundError(f"Assignment {item.assignment_id} not found")

            student = await self.student_repo.get_by_user_and_group(user_id, assignment.group_id)
            if not student:
                raise AuthorizationError("Not a member of this group")

            task = await self.task_repo.get_or_create(student.id, item.assignment_id)
            task = await self.task_repo.update_state(task, item.state)
            await self.session.refresh(task)  # updated_at истёк после UPDATE
            results.append(TaskStatusResponse.model_validate(task))

        await self.session.commit()
        return results

    async def get_task_progress(
        self,
        user_id: uuid.UUID,
        group_id: uuid.UUID,
    ) -> TaskProgress:
        """Get task progress counters for user in a group."""
        student = await self.student_repo.get_by_user_and_group(user_id, group_id)
        if not student:
            return TaskProgress(total=0, done=0, doing=0, review=0, todo=0)

        tasks = await self.task_repo.get_student_tasks(student.id)

        counts = {"todo": 0, "doing": 0, "review": 0, "done": 0}
        for task in tasks:
            counts[task.state.value] = counts.get(task.state.value, 0) + 1

        total = sum(counts.values())
        return TaskProgress(
            total=total,
            done=counts["done"],
            doing=counts["doing"],
            review=counts["review"],
            todo=counts["todo"],
        )
