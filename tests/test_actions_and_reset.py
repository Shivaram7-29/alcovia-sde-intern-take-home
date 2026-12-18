from __future__ import annotations

import json
from pathlib import Path
from fastapi.testclient import TestClient


def test_reschedule_policy_refusals(client: TestClient) -> None:
    # 1. Less than 12 hours' notice (S007 is 1.5h from now)
    r_short = client.post(
        "/tools/reschedule_session",
        json={
            "caller_id": "ST007",
            "role": "teen",
            "args": {"session_id": "S007", "new_datetime": "2026-12-28T16:00:00+05:30"},
        },
    )
    assert r_short.json()["ok"] is False
    assert r_short.json()["error"]["code"] == "invalid_request"

    # 2. Past session with stale 'scheduled' status (S006)
    r_past = client.post(
        "/tools/reschedule_session",
        json={
            "caller_id": "ST002",
            "role": "teen",
            "args": {"session_id": "S006", "new_datetime": "2026-12-28T16:00:00+05:30"},
        },
    )
    assert r_past.json()["error"]["code"] == "invalid_request"

    # 3. Cancelled session (S009)
    r_cancel = client.post(
        "/tools/reschedule_session",
        json={
            "caller_id": "ST004",
            "role": "teen",
            "args": {"session_id": "S009", "new_datetime": "2026-12-28T16:00:00+05:30"},
        },
    )
    assert r_cancel.json()["error"]["code"] == "invalid_request"

    # 4. Winter break blackout (2026-12-30 to 2027-01-03)
    r_break = client.post(
        "/tools/reschedule_session",
        json={
            "caller_id": "P014",
            "role": "parent",
            "args": {"session_id": "S005", "new_datetime": "2026-12-31T17:00:00+05:30"},
        },
    )
    assert r_break.json()["error"]["code"] == "invalid_request"

    # 5. Unauthorized caller
    r_auth = client.post(
        "/tools/reschedule_session",
        json={
            "caller_id": "P001",
            "role": "parent",
            "args": {"session_id": "S005", "new_datetime": "2026-12-28T17:30:00+05:30"},
        },
    )
    assert r_auth.json()["error"]["code"] == "forbidden"

    # 6. Conflict with existing session (ST006 has S003 at 2026-12-23T17:00+05:30)
    r_conflict = client.post(
        "/tools/reschedule_session",
        json={
            "caller_id": "P004",
            "role": "parent",
            "args": {"session_id": "S004", "new_datetime": "2026-12-23T17:15:00+05:30"},
        },
    )
    assert r_conflict.json()["error"]["code"] == "invalid_request"


def test_reschedule_monthly_limit_and_persistence_and_reset(
    client: TestClient, tmp_path: Path
) -> None:
    # ST014 has S005; reschedule 3 times (allowed), 4th must fail
    for dt in (
        "2026-12-28T16:00:00+05:30",
        "2026-12-28T17:00:00+05:30",
        "2026-12-28T18:00:00+05:30",
    ):
        r = client.post(
            "/tools/reschedule_session",
            json={"caller_id": "P014", "role": "parent", "args": {"session_id": "S005", "new_datetime": dt}},
        )
        assert r.json()["ok"] is True

    r_4th = client.post(
        "/tools/reschedule_session",
        json={
            "caller_id": "P014",
            "role": "parent",
            "args": {"session_id": "S005", "new_datetime": "2026-12-28T19:00:00+05:30"},
        },
    )
    assert r_4th.json()["ok"] is False
    assert r_4th.json()["error"]["code"] == "invalid_request"

    # Verify list_sessions reflects the updated time
    r_list = client.post(
        "/tools/list_sessions",
        json={"caller_id": "P014", "role": "parent", "args": {"student_id": "ST014", "status": "upcoming"}},
    )
    s005 = [s for s in r_list.json()["data"]["sessions"] if s["session_id"] == "S005"][0]
    assert s005["start"] == "2026-12-28T18:00:00+05:30"

    # Verify actions_log.jsonl has 3 entries
    log_path = tmp_path / "actions_log.jsonl"
    lines = [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(lines) == 3

    # Reset and verify restoration
    r_reset = client.post("/reset")
    assert r_reset.json()["ok"] is True
    assert log_path.read_text(encoding="utf-8") == ""

    r_list_after = client.post(
        "/tools/list_sessions",
        json={"caller_id": "P014", "role": "parent", "args": {"student_id": "ST014", "status": "upcoming"}},
    )
    s005_after = [s for s in r_list_after.json()["data"]["sessions"] if s["session_id"] == "S005"][0]
    assert s005_after["start"] == "2026-12-29T16:30:00+05:30"


def test_get_tools_endpoint_and_unknown_tool(client: TestClient) -> None:
    r = client.get("/tools")
    assert r.status_code == 200
    tools = r.json()["tools"]
    names = {t["name"] for t in tools}
    assert names == {
        "list_students",
        "get_roadmap",
        "list_sessions",
        "get_progress",
        "search_faqs",
        "reschedule_session",
        "escalate_to_coach",
        "log_feedback",
    }
    for t in tools:
        assert isinstance(t["description"], str) and len(t["description"]) > 20
        assert t["arguments"]["type"] == "object"

    r_unknown = client.post(
        "/tools/nonexistent_tool",
        json={"caller_id": "ST001", "role": "teen", "args": {}},
    )
    assert r_unknown.status_code == 404
    assert r_unknown.json()["error"]["code"] == "not_found"


def test_malformed_request_and_null_args(client: TestClient) -> None:
    r_malformed = client.post("/tools/list_students", json={"role": "teen"})
    assert r_malformed.status_code == 400
    assert r_malformed.json()["ok"] is False
    assert r_malformed.json()["error"]["code"] == "invalid_request"

    r_null_args = client.post(
        "/tools/list_students",
        json={"caller_id": "P001", "role": "parent", "args": None},
    )
    assert r_null_args.status_code == 200
    assert r_null_args.json()["ok"] is True
    assert len(r_null_args.json()["data"]["students"]) == 1
