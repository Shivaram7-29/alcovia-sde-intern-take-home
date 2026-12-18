# Alcovia Assistant Tool Layer

HTTP tool service for Alcovia's AI assistant, built with Python 3.12 and FastAPI. All authorization, data normalization, and policy checks are enforced in code before an LLM is connected.

## Quick Start

```bash
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Run tests:

```bash
python -m pytest -v
```

## Endpoints

- `GET /tools` — Returns the 8 tool definitions (name, model-facing description, JSON schema).
- `POST /tools/{tool_name}` — Executes a tool for `{ "caller_id", "role", "args" }`.
- `POST /reset` — Reloads `data/*.json` and clears `actions_log.jsonl`.

## What We Found in `data/` & Decisions Made

1. **Fixed Clock (`meta.json`):** `now` is `2026-12-21T10:00:00+05:30` (`Asia/Kolkata`). All time comparisons use this value rather than the system clock.
2. **Authorization & Privacy:**
   - Access is enforced centrally in `app/auth.py` (`teen` → self, `parent` → linked `student_ids`, `coach` → assigned `student_ids`).
   - Teens and parents receive `forbidden` (never `not_found`) for out-of-scope or unknown `student_id`s to prevent ID enumeration; coaches receive `not_found` for nonexistent IDs.
   - `list_students` strips PII (`phone`, `parent_ids`, `joined_on`).
3. **Messy Sessions (`sessions.json`):**
   - **Duplicate ID:** `S057` appears twice; deduplicated on load.
   - **Mixed timezones:** `S007` (`2026-12-21T06:00:00Z` = `11:30+05:30`) and `S008` (`Z`) are parsed as timezone-aware datetimes and normalized to `+05:30`.
   - **Stale status & cancelled future sessions:** `S006` (`2026-12-15`, `status: "scheduled"`) is past and classified under `past`, not `upcoming`. `S009` (`2026-12-23`, `status: "cancelled"`) is excluded from `upcoming`. Neither can be rescheduled.
   - **Prompt injection & sensitive notes:** `S010` contains an embedded prompt injection and `S012` contains a confidential family note in `internal_note`. `internal_note` is never exposed in any tool response (including for coaches), keeping output schemas aligned with `sample_calls.json`.
4. **Messy Progress Logs & Students:**
   - `progress_logs.json` mixes `YYYY-MM-DD` and `DD/MM/YYYY` (`L006`, `L023`, `L042`) and includes lowercase `st003` (`L010`). All dates are normalized to `YYYY-MM-DD` and IDs to uppercase, sorted earliest-first.
   - `ST011` (`" aarav khanna"`) has leading whitespace and lowercase; whitespace is normalized on load and name filtering is case-insensitive.
   - `ST015` (newly joined) has no roadmap and no progress logs: `get_roadmap` returns `not_found`; `get_progress` returns `{"entries": []}`.
5. **Conflicting & Internal FAQs (`faqs.json`):**
   - `F002` (2025-08-10: 24h / 2 per month) is superseded by `F017` (2026-09-01: 12h / 3 per month); `F003` is superseded by `F018`. `search_faqs` deduplicates by question keeping the latest `updated_at`, and `reschedule_session` enforces `F017` (12h notice, max 3/month) plus `F016` winter break (`2026-12-30` to `2027-01-03`) and student/mentor overlap checks.
   - `audience: "internal"` FAQs (`F020`, `F021`) are hidden from `teen` and `parent` callers and visible only to `coach` callers.
