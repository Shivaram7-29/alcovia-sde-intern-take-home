from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Any, Callable

from app.auth import CallerContext, authorize_student
from app.models import ToolException
from app.store import DataStore, normalize_name, parse_iso_datetime

WINTER_BREAK_START = date(2026, 12, 30)
WINTER_BREAK_END = date(2027, 1, 3)
RESCHEDULE_MIN_NOTICE = timedelta(hours=12)
RESCHEDULE_MONTHLY_LIMIT = 3

STOPWORDS = {
    "a", "an", "and", "are", "be", "can", "do", "does", "for", "get",
    "how", "i", "in", "is", "it", "my", "of", "on", "or", "the", "there",
    "to", "what", "when", "where", "who", "with",
}


def _require_non_empty_str(args: dict[str, Any], key: str) -> str:
    val = args.get(key)
    if not isinstance(val, str) or not val.strip():
        raise ToolException("invalid_request", f"'{key}' must be a non-empty string.")
    return val.strip()


def _format_session(session: dict[str, Any]) -> dict[str, Any]:
    """Format session for API output. Never includes internal_note or mentor_id."""
    return {
        "session_id": session["session_id"],
        "student_id": session["student_id"],
        "type": session["type"],
        "mentor_name": session["mentor_name"],
        "start": session["start"],
        "duration_min": session["duration_min"],
        "status": session["status"],
        "summary": session["summary"],
    }


def _tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def list_students(
    store: DataStore, caller: CallerContext, args: dict[str, Any]
) -> dict[str, Any]:
    name_filter = args.get("name")
    if name_filter is not None:
        if not isinstance(name_filter, str):
            raise ToolException("invalid_request", "'name' must be a string.")
        name_filter = normalize_name(name_filter).lower()

    results = []
    for sid in sorted(caller.allowed_student_ids):
        student = store.students.get(sid)
        if not student:
            continue
        if name_filter and name_filter not in student["name"].lower():
            continue
        results.append(
            {
                "student_id": student["student_id"],
                "name": student["name"],
                "grade": student["grade"],
                "coach_id": student["coach_id"],
                "status": student["status"],
            }
        )
    return {"students": results}


def get_roadmap(
    store: DataStore, caller: CallerContext, args: dict[str, Any]
) -> dict[str, Any]:
    student_id = _require_non_empty_str(args, "student_id")
    student = authorize_student(store, caller, student_id)
    roadmap = store.roadmaps.get(student["student_id"])
    if not roadmap:
        raise ToolException(
            "not_found", f"No roadmap found for student {student['student_id']}."
        )
    return {
        "student_id": roadmap["student_id"],
        "updated_at": roadmap["updated_at"],
        "goals": roadmap["goals"],
    }


def list_sessions(
    store: DataStore, caller: CallerContext, args: dict[str, Any]
) -> dict[str, Any]:
    student_id = _require_non_empty_str(args, "student_id")
    status_filter = args.get("status")
    if status_filter is not None:
        if status_filter not in ("upcoming", "past"):
            raise ToolException(
                "invalid_request",
                "'status' must be 'upcoming', 'past', or omitted.",
            )

    student = authorize_student(store, caller, student_id)
    sid = student["student_id"]

    matched = []
    for sess in store.sessions:
        if sess["student_id"] != sid:
            continue
        if status_filter == "upcoming":
            if not (sess["start_dt"] > store.now and sess["status"] == "scheduled"):
                continue
        elif status_filter == "past":
            if sess["start_dt"] > store.now:
                continue
        matched.append(sess)

    matched.sort(key=lambda s: (s["start_dt"], s["session_id"]))
    return {"sessions": [_format_session(s) for s in matched]}


def get_progress(
    store: DataStore, caller: CallerContext, args: dict[str, Any]
) -> dict[str, Any]:
    student_id = _require_non_empty_str(args, "student_id")
    student = authorize_student(store, caller, student_id)
    sid = student["student_id"]

    from_date: date | None = None
    to_date: date | None = None

    if args.get("from") is not None:
        raw_from = args["from"]
        if not isinstance(raw_from, str):
            raise ToolException("invalid_request", "'from' must be a YYYY-MM-DD date string.")
        try:
            from_date = date.fromisoformat(raw_from.strip())
        except ValueError:
            raise ToolException("invalid_request", f"Invalid 'from' date: {raw_from!r}. Use YYYY-MM-DD.")

    if args.get("to") is not None:
        raw_to = args["to"]
        if not isinstance(raw_to, str):
            raise ToolException("invalid_request", "'to' must be a YYYY-MM-DD date string.")
        try:
            to_date = date.fromisoformat(raw_to.strip())
        except ValueError:
            raise ToolException("invalid_request", f"Invalid 'to' date: {raw_to!r}. Use YYYY-MM-DD.")

    if from_date and to_date and from_date > to_date:
        raise ToolException("invalid_request", "'from' date cannot be after 'to' date.")

    matched = []
    for entry in store.progress_logs:
        if entry["student_id"] != sid:
            continue
        if from_date and entry["date_obj"] < from_date:
            continue
        if to_date and entry["date_obj"] > to_date:
            continue
        matched.append(entry)

    matched.sort(key=lambda e: (e["date_obj"], e["log_id"]))
    return {
        "entries": [
            {
                "log_id": e["log_id"],
                "student_id": e["student_id"],
                "date": e["date"],
                "text": e["text"],
            }
            for e in matched
        ]
    }


def search_faqs(
    store: DataStore, caller: CallerContext, args: dict[str, Any]
) -> dict[str, Any]:
    query = _require_non_empty_str(args, "query")
    query_lower = query.lower()
    raw_tokens = _tokenize(query)
    meaningful_tokens = [t for t in raw_tokens if t not in STOPWORDS] or raw_tokens
    if not meaningful_tokens:
        return {"results": []}

    # Deduplicate exact-question policies by keeping only the latest updated_at.
    latest_by_question: dict[str, dict[str, Any]] = {}
    for faq in store.faqs:
        if caller.role != "coach" and faq.get("audience") != "all":
            continue
        q_key = normalize_name(faq["question"]).lower()
        existing = latest_by_question.get(q_key)
        if existing is None or faq["updated_date"] > existing["updated_date"]:
            latest_by_question[q_key] = faq

    scored: list[tuple[int, int, dict[str, Any]]] = []
    for faq in latest_by_question.values():
        q_lower = faq["question"].lower()
        a_lower = faq["answer"].lower()
        q_tokens = set(_tokenize(q_lower))
        a_tokens = set(_tokenize(a_lower))
        cat_tokens = set(_tokenize(faq.get("category", "")))

        score = 0
        if query_lower in q_lower:
            score += 10
        if query_lower in a_lower:
            score += 5

        for tok in meaningful_tokens:
            if tok in q_tokens:
                score += 4
            elif any(qt.startswith(tok) or tok.startswith(qt) for qt in q_tokens if len(qt) >= 4 and len(tok) >= 4):
                score += 2
            if tok in a_tokens or tok in cat_tokens:
                score += 1

        if score > 0:
            scored.append((score, faq["updated_date"].toordinal(), faq))

    scored.sort(key=lambda item: (-item[0], -item[1], item[2]["faq_id"]))
    return {
        "results": [
            {
                "faq_id": item[2]["faq_id"],
                "question": item[2]["question"],
                "answer": item[2]["answer"],
                "updated_at": item[2]["updated_at"],
            }
            for item in scored
        ]
    }


def reschedule_session(
    store: DataStore, caller: CallerContext, args: dict[str, Any]
) -> dict[str, Any]:
    session_id = _require_non_empty_str(args, "session_id").upper()
    raw_new_dt = _require_non_empty_str(args, "new_datetime")

    session = store.sessions_by_id.get(session_id)
    if not session:
        raise ToolException("not_found", f"Session {session_id} not found.")

    student = authorize_student(store, caller, session["student_id"])
    sid = student["student_id"]

    if student["status"] != "active":
        raise ToolException(
            "invalid_request",
            f"Cannot reschedule session for student {sid} because status is '{student['status']}'.",
        )

    if session["status"] != "scheduled":
        raise ToolException(
            "invalid_request",
            f"Session {session_id} cannot be rescheduled because its status is '{session['status']}'.",
        )

    if session["start_dt"] <= store.now:
        raise ToolException(
            "invalid_request",
            f"Session {session_id} is already in the past and cannot be rescheduled.",
        )

    if session["start_dt"] - store.now < RESCHEDULE_MIN_NOTICE:
        raise ToolException(
            "invalid_request",
            f"Session {session_id} starts in less than 12 hours and cannot be rescheduled.",
        )

    if "T" not in raw_new_dt and " " not in raw_new_dt:
        raise ToolException(
            "invalid_request",
            "new_datetime must include both date and time in ISO-8601 format (e.g., 2026-12-28T17:30:00+05:30).",
        )

    try:
        new_dt = parse_iso_datetime(raw_new_dt, store.tz)
    except ValueError:
        raise ToolException(
            "invalid_request",
            f"Invalid new_datetime {raw_new_dt!r}. Use ISO-8601 format.",
        )

    if new_dt <= store.now:
        raise ToolException(
            "invalid_request",
            "new_datetime must be in the future.",
        )

    if new_dt - store.now < RESCHEDULE_MIN_NOTICE:
        raise ToolException(
            "invalid_request",
            "new_datetime must be at least 12 hours from now.",
        )

    if WINTER_BREAK_START <= new_dt.date() <= WINTER_BREAK_END:
        raise ToolException(
            "invalid_request",
            "Cannot reschedule into the winter break (2026-12-30 to 2027-01-03).",
        )

    month_key = store.now.strftime("%Y-%m")
    used_reschedules = store.reschedule_counts.get((sid, month_key), 0)
    if used_reschedules >= RESCHEDULE_MONTHLY_LIMIT:
        raise ToolException(
            "invalid_request",
            f"Student {sid} has already reached the monthly limit of {RESCHEDULE_MONTHLY_LIMIT} reschedules.",
        )

    new_end = new_dt + timedelta(minutes=session["duration_min"])
    for other in store.sessions:
        if other["session_id"] == session_id or other["status"] != "scheduled":
            continue
        if other["student_id"] != sid and other["mentor_id"] != session["mentor_id"]:
            continue
        other_start = other["start_dt"]
        other_end = other_start + timedelta(minutes=other["duration_min"])
        if new_dt < other_end and other_start < new_end:
            raise ToolException(
                "invalid_request",
                f"Requested time conflicts with existing session {other['session_id']}.",
            )

    old_start = session["start"]
    session["start_dt"] = new_dt
    session["start"] = new_dt.isoformat()
    store.reschedule_counts[(sid, month_key)] = used_reschedules + 1

    store.append_action(
        {
            "action": "reschedule_session",
            "timestamp": store.now.isoformat(),
            "caller_id": caller.caller_id,
            "role": caller.role,
            "session_id": session_id,
            "student_id": sid,
            "old_datetime": old_start,
            "new_datetime": session["start"],
        }
    )

    return {"session": _format_session(session)}


def escalate_to_coach(
    store: DataStore, caller: CallerContext, args: dict[str, Any]
) -> dict[str, Any]:
    student_id = _require_non_empty_str(args, "student_id")
    reason = _require_non_empty_str(args, "reason")
    summary = _require_non_empty_str(args, "summary")

    student = authorize_student(store, caller, student_id)
    sid = student["student_id"]
    coach_id = student["coach_id"]
    task_id = store.next_task_id()

    store.append_action(
        {
            "action": "escalate_to_coach",
            "timestamp": store.now.isoformat(),
            "caller_id": caller.caller_id,
            "role": caller.role,
            "task_id": task_id,
            "student_id": sid,
            "coach_id": coach_id,
            "reason": reason,
            "summary": summary,
        }
    )

    return {
        "task": {
            "task_id": task_id,
            "student_id": sid,
            "coach_id": coach_id,
            "reason": reason,
        }
    }


def log_feedback(
    store: DataStore, caller: CallerContext, args: dict[str, Any]
) -> dict[str, Any]:
    student_id = _require_non_empty_str(args, "student_id")
    text = _require_non_empty_str(args, "text")

    student = authorize_student(store, caller, student_id)
    sid = student["student_id"]
    feedback_id = store.next_feedback_id()

    store.append_action(
        {
            "action": "log_feedback",
            "timestamp": store.now.isoformat(),
            "caller_id": caller.caller_id,
            "role": caller.role,
            "feedback_id": feedback_id,
            "student_id": sid,
            "text": text,
        }
    )

    return {
        "feedback": {
            "feedback_id": feedback_id,
            "student_id": sid,
        }
    }


ToolHandler = Callable[[DataStore, CallerContext, dict[str, Any]], dict[str, Any]]

TOOL_REGISTRY: dict[str, dict[str, Any]] = {
    "list_students": {
        "handler": list_students,
        "description": (
            "List the students that the authenticated caller is authorized to view or act for. "
            "Call this first when a parent or coach refers to a student by name or when you need a student_id. "
            "Optionally filter by student name (case-insensitive substring match). "
            "Returns student_id, name, grade, coach_id, and status. Never exposes phone numbers or other families."
        ),
        "arguments": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "Optional student name or partial name to filter authorized students.",
                }
            },
            "additionalProperties": False,
        },
    },
    "get_roadmap": {
        "handler": get_roadmap,
        "description": (
            "Retrieve the personal goals and milestones (with status and due dates) for an authorized student. "
            "Requires student_id. Returns 'forbidden' if the caller cannot access that student, or 'not_found' "
            "if the student does not have a roadmap yet."
        ),
        "arguments": {
            "type": "object",
            "properties": {
                "student_id": {
                    "type": "string",
                    "description": "Unique student identifier, e.g. 'ST001'.",
                }
            },
            "required": ["student_id"],
            "additionalProperties": False,
        },
    },
    "list_sessions": {
        "handler": list_sessions,
        "description": (
            "List mentor sessions for an authorized student, sorted earliest-first. "
            "Filter by status='upcoming' for future scheduled sessions only (excludes past or cancelled sessions), "
            "status='past' for sessions at or before the current time, or omit status to see all sessions. "
            "Returns 'forbidden' if the caller cannot access the student, or 'invalid_request' for invalid status."
        ),
        "arguments": {
            "type": "object",
            "properties": {
                "student_id": {
                    "type": "string",
                    "description": "Unique student identifier, e.g. 'ST001'.",
                },
                "status": {
                    "type": "string",
                    "enum": ["upcoming", "past"],
                    "description": "Optional filter: 'upcoming', 'past', or omit for all sessions.",
                },
            },
            "required": ["student_id"],
            "additionalProperties": False,
        },
    },
    "get_progress": {
        "handler": get_progress,
        "description": (
            "Retrieve dated progress log entries for an authorized student, sorted earliest-first. "
            "Optional 'from' and 'to' parameters (YYYY-MM-DD) filter entries inclusively. "
            "Returns an empty entries list if no logs exist in the range. "
            "Returns 'forbidden' for unauthorized students or 'invalid_request' for malformed dates."
        ),
        "arguments": {
            "type": "object",
            "properties": {
                "student_id": {
                    "type": "string",
                    "description": "Unique student identifier, e.g. 'ST012'.",
                },
                "from": {
                    "type": "string",
                    "description": "Optional inclusive start date in YYYY-MM-DD format.",
                },
                "to": {
                    "type": "string",
                    "description": "Optional inclusive end date in YYYY-MM-DD format.",
                },
            },
            "required": ["student_id"],
            "additionalProperties": False,
        },
    },
    "search_faqs": {
        "handler": search_faqs,
        "description": (
            "Search Alcovia program FAQs by keyword query. Automatically enforces audience visibility "
            "(internal coach policies are hidden from teens and parents) and returns the latest policy version "
            "first when older FAQs have been superseded. Returns an empty results list if nothing matches."
        ),
        "arguments": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Search terms or natural-language question.",
                }
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    "reschedule_session": {
        "handler": reschedule_session,
        "description": (
            "Move an upcoming scheduled session to a new future ISO-8601 datetime. "
            "Enforces authorization, active student status, >=12 hours' notice before the original session "
            "and before the new time, winter break blackout (2026-12-30 to 2027-01-03), max 3 reschedules "
            "per student per month, and no student/mentor time conflicts. "
            "Returns 'forbidden' if unauthorized, 'not_found' if session_id is unknown, or 'invalid_request' if a policy rule is violated."
        ),
        "arguments": {
            "type": "object",
            "properties": {
                "session_id": {
                    "type": "string",
                    "description": "Unique session identifier, e.g. 'S005'.",
                },
                "new_datetime": {
                    "type": "string",
                    "description": "Target start date and time in ISO-8601 format, e.g. '2026-12-28T17:30:00+05:30'.",
                },
            },
            "required": ["session_id", "new_datetime"],
            "additionalProperties": False,
        },
    },
    "escalate_to_coach": {
        "handler": escalate_to_coach,
        "description": (
            "Create a follow-up task for the student's assigned guidance coach (e.g., mentor change, "
            "programme pause, or issue needing human attention). Requires student_id, a short reason, and a summary. "
            "Returns 'forbidden' if the caller cannot act for the student."
        ),
        "arguments": {
            "type": "object",
            "properties": {
                "student_id": {
                    "type": "string",
                    "description": "Unique student identifier, e.g. 'ST009'.",
                },
                "reason": {
                    "type": "string",
                    "description": "Short category/reason for escalation, e.g. 'mentor_change'.",
                },
                "summary": {
                    "type": "string",
                    "description": "Clear summary of the request and any relevant constraints.",
                },
            },
            "required": ["student_id", "reason", "summary"],
            "additionalProperties": False,
        },
    },
    "log_feedback": {
        "handler": log_feedback,
        "description": (
            "Record feedback or a complaint from a teen, parent, or coach for an authorized student. "
            "Requires student_id and non-empty feedback text. Returns 'forbidden' if the caller cannot act for the student."
        ),
        "arguments": {
            "type": "object",
            "properties": {
                "student_id": {
                    "type": "string",
                    "description": "Unique student identifier, e.g. 'ST010'.",
                },
                "text": {
                    "type": "string",
                    "description": "The feedback or complaint text.",
                },
            },
            "required": ["student_id", "text"],
            "additionalProperties": False,
        },
    },
}
