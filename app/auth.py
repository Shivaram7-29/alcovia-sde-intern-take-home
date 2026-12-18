from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.models import ToolException
from app.store import DataStore

VALID_ROLES = {"teen", "parent", "coach"}


@dataclass(frozen=True)
class CallerContext:
    caller_id: str
    role: str
    allowed_student_ids: set[str]
    record: dict[str, Any]


def authenticate_caller(store: DataStore, caller_id: str, role: str) -> CallerContext:
    """Validate caller identity and resolve their authorized student scope."""
    if not isinstance(caller_id, str) or not caller_id.strip():
        raise ToolException("invalid_request", "caller_id must be a non-empty string.")
    if role not in VALID_ROLES:
        raise ToolException(
            "invalid_request",
            f"Invalid role {role!r}. Must be one of: teen, parent, coach.",
        )

    cid = caller_id.strip().upper()

    if role == "teen":
        record = store.students.get(cid)
        if not record:
            raise ToolException("forbidden", f"Unknown teen caller_id: {cid}.")
        return CallerContext(
            caller_id=cid,
            role=role,
            allowed_student_ids={cid},
            record=record,
        )

    if role == "parent":
        record = store.parents.get(cid)
        if not record:
            raise ToolException("forbidden", f"Unknown parent caller_id: {cid}.")
        return CallerContext(
            caller_id=cid,
            role=role,
            allowed_student_ids=set(record["student_ids"]),
            record=record,
        )

    record = store.coaches.get(cid)
    if not record:
        raise ToolException("forbidden", f"Unknown coach caller_id: {cid}.")
    return CallerContext(
        caller_id=cid,
        role=role,
        allowed_student_ids=set(record["student_ids"]),
        record=record,
    )


def authorize_student(
    store: DataStore, caller: CallerContext, student_id: Any
) -> dict[str, Any]:
    """Ensure the caller is permitted to view or act for the target student_id."""
    if not isinstance(student_id, str) or not student_id.strip():
        raise ToolException("invalid_request", "student_id must be a non-empty string.")

    sid = student_id.strip().upper()
    if sid not in caller.allowed_student_ids:
        # Coaches may get not_found for nonexistent IDs; teens/parents always get
        # forbidden so student IDs cannot be enumerated.
        if caller.role == "coach" and sid not in store.students:
            raise ToolException("not_found", f"Student {sid} not found.")
        raise ToolException(
            "forbidden",
            f"Caller {caller.caller_id} ({caller.role}) is not authorized to access student {sid}.",
        )

    student = store.students.get(sid)
    if not student:
        raise ToolException("not_found", f"Student {sid} not found.")
    return student
