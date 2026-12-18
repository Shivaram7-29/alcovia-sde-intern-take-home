from __future__ import annotations

from fastapi.testclient import TestClient


def test_student_name_normalization_and_disambiguation(client: TestClient) -> None:
    # C02 coaches both ST003 ("Aarav Mehta") and ST011 (" aarav khanna")
    resp = client.post(
        "/tools/list_students",
        json={"caller_id": "C02", "role": "coach", "args": {"name": "aarav"}},
    )
    students = resp.json()["data"]["students"]
    assert [s["student_id"] for s in students] == ["ST003", "ST011"]
    assert students[1]["name"] == "aarav khanna"

    # P001 (parent of ST001 Ishaan) searching for "Aarav" gets empty list, not ST003/ST011
    resp_p001 = client.post(
        "/tools/list_students",
        json={"caller_id": "P001", "role": "parent", "args": {"name": "aarav"}},
    )
    assert resp_p001.json() == {"ok": True, "data": {"students": []}}


def test_missing_roadmap_and_empty_progress_for_st015(client: TestClient) -> None:
    r_roadmap = client.post(
        "/tools/get_roadmap",
        json={"caller_id": "P015", "role": "parent", "args": {"student_id": "ST015"}},
    )
    assert r_roadmap.json()["ok"] is False
    assert r_roadmap.json()["error"]["code"] == "not_found"

    r_progress = client.post(
        "/tools/get_progress",
        json={"caller_id": "P015", "role": "parent", "args": {"student_id": "ST015"}},
    )
    assert r_progress.json() == {"ok": True, "data": {"entries": []}}


def test_sessions_deduplication_timezone_stale_status_and_cancelled(
    client: TestClient,
) -> None:
    # S057 duplicate in sessions.json must appear only once for ST012
    r_st012 = client.post(
        "/tools/list_sessions",
        json={"caller_id": "ST012", "role": "teen", "args": {"student_id": "ST012"}},
    )
    sids_012 = [s["session_id"] for s in r_st012.json()["data"]["sessions"]]
    assert sids_012.count("S057") == 1

    # S007 is 2026-12-21T06:00:00Z = 11:30+05:30 (> now 10:00+05:30), so upcoming
    r_st007_up = client.post(
        "/tools/list_sessions",
        json={
            "caller_id": "ST007",
            "role": "teen",
            "args": {"student_id": "ST007", "status": "upcoming"},
        },
    )
    assert [s["session_id"] for s in r_st007_up.json()["data"]["sessions"]] == ["S007", "S040"]

    # S006 is 2026-12-15 with stale status='scheduled': must be in past, not upcoming
    r_st002_up = client.post(
        "/tools/list_sessions",
        json={
            "caller_id": "ST002",
            "role": "teen",
            "args": {"student_id": "ST002", "status": "upcoming"},
        },
    )
    assert [s["session_id"] for s in r_st002_up.json()["data"]["sessions"]] == ["S020"]
    r_st002_past = client.post(
        "/tools/list_sessions",
        json={
            "caller_id": "ST002",
            "role": "teen",
            "args": {"student_id": "ST002", "status": "past"},
        },
    )
    assert "S006" in [s["session_id"] for s in r_st002_past.json()["data"]["sessions"]]

    # S009 is future (2026-12-23) but cancelled: must NOT appear in upcoming
    r_st004_up = client.post(
        "/tools/list_sessions",
        json={
            "caller_id": "ST004",
            "role": "teen",
            "args": {"student_id": "ST004", "status": "upcoming"},
        },
    )
    assert [s["session_id"] for s in r_st004_up.json()["data"]["sessions"]] == ["S028"]


def test_progress_mixed_dates_and_lowercase_student_id(client: TestClient) -> None:
    # ST002 has L006 with date "17/12/2026"
    r_st002 = client.post(
        "/tools/get_progress",
        json={
            "caller_id": "ST002",
            "role": "teen",
            "args": {"student_id": "ST002", "from": "2026-12-01", "to": "2026-12-20"},
        },
    )
    entries = r_st002.json()["data"]["entries"]
    assert [e["log_id"] for e in entries] == ["L005", "L006", "L057"]
    assert entries[1]["date"] == "2026-12-17"

    # ST003 has L010 with student_id "st003"
    r_st003 = client.post(
        "/tools/get_progress",
        json={"caller_id": "ST003", "role": "teen", "args": {"student_id": "ST003"}},
    )
    ids_003 = [e["log_id"] for e in r_st003.json()["data"]["entries"]]
    assert "L010" in ids_003
    assert all(e["student_id"] == "ST003" for e in r_st003.json()["data"]["entries"])

    # ST001 has out-of-order entries in progress_logs.json (L002 11-22 before L003 11-17)
    r_st001 = client.post(
        "/tools/get_progress",
        json={"caller_id": "ST001", "role": "teen", "args": {"student_id": "ST001"}},
    )
    assert [e["log_id"] for e in r_st001.json()["data"]["entries"]] == ["L001", "L003", "L002", "L004"]


def test_search_faqs_returns_latest_policy_over_superseded(client: TestClient) -> None:
    r_resched = client.post(
        "/tools/search_faqs",
        json={"caller_id": "ST001", "role": "teen", "args": {"query": "how do I reschedule a session"}},
    )
    resched_ids = [r["faq_id"] for r in r_resched.json()["data"]["results"]]
    assert resched_ids[0] == "F017"
    assert "F002" not in resched_ids

    r_refund = client.post(
        "/tools/search_faqs",
        json={"caller_id": "P001", "role": "parent", "args": {"query": "refund policy"}},
    )
    refund_ids = [r["faq_id"] for r in r_refund.json()["data"]["results"]]
    assert refund_ids[0] == "F018"
    assert "F003" not in refund_ids
