from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path
from typing import Any


def parse_flexible_date(value: str) -> date:
    """Parse YYYY-MM-DD or DD/MM/YYYY into a date object."""
    text = value.strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Unsupported date format: {value!r}")


def parse_iso_datetime(value: str, default_tz: Any) -> datetime:
    """Parse an ISO-8601 datetime string (handling 'Z') into a tz-aware datetime."""
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=default_tz)
    return dt.astimezone(default_tz)


def normalize_name(name: str) -> str:
    """Collapse internal/leading/trailing whitespace while preserving characters."""
    return " ".join(name.split())


class DataStore:
    """In-memory normalized store backed by data/*.json and actions_log.jsonl."""

    def __init__(
        self,
        data_dir: Path | str = "data",
        actions_log_path: Path | str = "actions_log.jsonl",
    ) -> None:
        self.data_dir = Path(data_dir)
        self.actions_log_path = Path(actions_log_path)
        self.now: datetime
        self.tz: Any
        self.students: dict[str, dict[str, Any]] = {}
        self.parents: dict[str, dict[str, Any]] = {}
        self.coaches: dict[str, dict[str, Any]] = {}
        self.roadmaps: dict[str, dict[str, Any]] = {}
        self.sessions: list[dict[str, Any]] = []
        self.sessions_by_id: dict[str, dict[str, Any]] = {}
        self.progress_logs: list[dict[str, Any]] = []
        self.faqs: list[dict[str, Any]] = []
        self.reschedule_counts: dict[tuple[str, str], int] = {}
        self._task_seq = 0
        self._feedback_seq = 0
        self.load()

    def _read_json(self, filename: str) -> Any:
        with (self.data_dir / filename).open("r", encoding="utf-8") as f:
            return json.load(f)

    def load(self) -> None:
        meta = self._read_json("meta.json")
        raw_now = meta["now"]
        if raw_now.endswith("Z"):
            raw_now = raw_now[:-1] + "+00:00"
        self.now = datetime.fromisoformat(raw_now)
        self.tz = self.now.tzinfo

        self.students = {}
        for row in self._read_json("students.json"):
            sid = row["student_id"].strip().upper()
            self.students[sid] = {
                **row,
                "student_id": sid,
                "name": normalize_name(row["name"]),
                "coach_id": row["coach_id"].strip().upper(),
                "parent_ids": [p.strip().upper() for p in row.get("parent_ids", [])],
            }

        self.parents = {}
        for row in self._read_json("parents.json"):
            pid = row["parent_id"].strip().upper()
            self.parents[pid] = {
                **row,
                "parent_id": pid,
                "name": normalize_name(row["name"]),
                "student_ids": [s.strip().upper() for s in row.get("student_ids", [])],
            }

        self.coaches = {}
        for row in self._read_json("coaches.json"):
            cid = row["coach_id"].strip().upper()
            self.coaches[cid] = {
                **row,
                "coach_id": cid,
                "name": normalize_name(row["name"]),
                "student_ids": [s.strip().upper() for s in row.get("student_ids", [])],
            }

        self.roadmaps = {}
        for row in self._read_json("roadmaps.json"):
            sid = row["student_id"].strip().upper()
            self.roadmaps[sid] = {**row, "student_id": sid}

        self.sessions = []
        self.sessions_by_id = {}
        for row in self._read_json("sessions.json"):
            sess_id = row["session_id"].strip().upper()
            if sess_id in self.sessions_by_id:
                continue  # Deduplicate exact/repeated session entries (e.g., S057)
            start_dt = parse_iso_datetime(row["start"], self.tz)
            summary = row.get("summary_for_family")
            if summary == "":
                summary = None
            normalized = {
                "session_id": sess_id,
                "student_id": row["student_id"].strip().upper(),
                "mentor_id": row["mentor_id"].strip().upper(),
                "mentor_name": normalize_name(row["mentor_name"]),
                "type": row["type"],
                "start": start_dt.isoformat(),
                "start_dt": start_dt,
                "duration_min": int(row["duration_min"]),
                "status": row["status"],
                "summary": summary,
            }
            self.sessions.append(normalized)
            self.sessions_by_id[sess_id] = normalized

        self.progress_logs = []
        for row in self._read_json("progress_logs.json"):
            parsed_date = parse_flexible_date(row["date"])
            self.progress_logs.append(
                {
                    "log_id": row["log_id"].strip().upper(),
                    "student_id": row["student_id"].strip().upper(),
                    "date": parsed_date.isoformat(),
                    "date_obj": parsed_date,
                    "text": row["text"],
                }
            )

        self.faqs = []
        for row in self._read_json("faqs.json"):
            updated_date = parse_flexible_date(row["updated_at"])
            self.faqs.append(
                {
                    **row,
                    "updated_date": updated_date,
                }
            )

        self.reschedule_counts = {}
        self._task_seq = 0
        self._feedback_seq = 0

    def reset(self) -> None:
        self.load()
        self.actions_log_path.write_text("", encoding="utf-8")

    def next_task_id(self) -> str:
        self._task_seq += 1
        return f"T-{self._task_seq:04d}"

    def next_feedback_id(self) -> str:
        self._feedback_seq += 1
        return f"FB-{self._feedback_seq:04d}"

    def append_action(self, record: dict[str, Any]) -> None:
        with self.actions_log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
