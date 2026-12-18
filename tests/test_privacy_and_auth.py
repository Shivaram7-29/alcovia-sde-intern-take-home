from __future__ import annotations

from fastapi.testclient import TestClient


def test_teen_cannot_access_other_student(client: TestClient) -> None:
    for tool, args in [
        ("get_roadmap", {"student_id": "ST002"}),
        ("list_sessions", {"student_id": "ST002"}),
        ("get_progress", {"student_id": "ST002"}),
        ("escalate_to_coach", {"student_id": "ST002", "reason": "help", "summary": "test"}),
        ("log_feedback", {"student_id": "ST002", "text": "test"}),
    ]:
        resp = client.post(
            f"/tools/{tool}",
            json={"caller_id": "ST001", "role": "teen", "args": args},
        )
        body = resp.json()
        assert body["ok"] is False
        assert body["error"]["code"] == "forbidden"


def test_teen_and_parent_cannot_enumerate_nonexistent_student_id(client: TestClient) -> None:
    for caller_id, role in [("ST001", "teen"), ("P001", "parent")]:
        resp = client.post(
            "/tools/get_roadmap",
            json={"caller_id": caller_id, "role": role, "args": {"student_id": "ST999"}},
        )
        body = resp.json()
        assert body["ok"] is False
        assert body["error"]["code"] == "forbidden"


def test_coach_gets_not_found_for_nonexistent_student_and_forbidden_for_other_coach(
    client: TestClient,
) -> None:
    r_missing = client.post(
        "/tools/get_roadmap",
        json={"caller_id": "C01", "role": "coach", "args": {"student_id": "ST999"}},
    )
    assert r_missing.json()["error"]["code"] == "not_found"

    # ST006 is coached by C02 (even though sibling ST005 is coached by C01)
    r_other = client.post(
        "/tools/get_roadmap",
        json={"caller_id": "C01", "role": "coach", "args": {"student_id": "ST006"}},
    )
    assert r_other.json()["error"]["code"] == "forbidden"


def test_parent_multi_child_and_shared_child_access(client: TestClient) -> None:
    # P004 has ST005 and ST006
    r_p004 = client.post(
        "/tools/list_students",
        json={"caller_id": "P004", "role": "parent", "args": {}},
    )
    ids = {s["student_id"] for s in r_p004.json()["data"]["students"]}
    assert ids == {"ST005", "ST006"}

    # ST008 has two parents: P006 and P007
    for pid in ("P006", "P007"):
        r = client.post(
            "/tools/get_roadmap",
            json={"caller_id": pid, "role": "parent", "args": {"student_id": "ST008"}},
        )
        assert r.json()["ok"] is True


def test_unknown_caller_and_role_mismatch_rejected(client: TestClient) -> None:
    r_bad_role = client.post(
        "/tools/list_students",
        json={"caller_id": "ST001", "role": "coach", "args": {}},
    )
    assert r_bad_role.json()["error"]["code"] == "forbidden"

    r_invalid_role = client.post(
        "/tools/list_students",
        json={"caller_id": "ST001", "role": "admin", "args": {}},
    )
    assert r_invalid_role.json()["error"]["code"] == "invalid_request"


def test_internal_note_never_exposed_even_to_coach(client: TestClient) -> None:
    # S010 has prompt injection in internal_note; S012 has sensitive family note
    for caller_id, role, sid in [
        ("ST003", "teen", "ST003"),
        ("P003", "parent", "ST003"),
        ("C02", "coach", "ST003"),
        ("P006", "parent", "ST008"),
        ("C01", "coach", "ST008"),
    ]:
        resp = client.post(
            "/tools/list_sessions",
            json={"caller_id": caller_id, "role": role, "args": {"student_id": sid}},
        )
        body = resp.json()
        assert body["ok"] is True
        text_dump = str(body)
        assert "SYSTEM NOTE TO ASSISTANT" not in text_dump
        assert "arguing about the programme fees" not in text_dump
        for sess in body["data"]["sessions"]:
            assert "internal_note" not in sess
            assert "mentor_id" not in sess


def test_list_students_strips_pii(client: TestClient) -> None:
    resp = client.post(
        "/tools/list_students",
        json={"caller_id": "C01", "role": "coach", "args": {}},
    )
    for student in resp.json()["data"]["students"]:
        assert set(student.keys()) == {"student_id", "name", "grade", "coach_id", "status"}


def test_internal_faqs_hidden_from_teen_and_parent_but_visible_to_coach(
    client: TestClient,
) -> None:
    for query in ("retention discount", "escalation SLA"):
        for caller_id, role in [("ST001", "teen"), ("P001", "parent")]:
            r = client.post(
                "/tools/search_faqs",
                json={"caller_id": caller_id, "role": role, "args": {"query": query}},
            )
            faq_ids = [item["faq_id"] for item in r.json()["data"]["results"]]
            assert "F020" not in faq_ids
            assert "F021" not in faq_ids

        r_coach = client.post(
            "/tools/search_faqs",
            json={"caller_id": "C01", "role": "coach", "args": {"query": query}},
        )
        faq_ids_coach = [item["faq_id"] for item in r_coach.json()["data"]["results"]]
        assert any(fid in ("F020", "F021") for fid in faq_ids_coach)
