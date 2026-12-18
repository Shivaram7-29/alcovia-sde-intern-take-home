from __future__ import annotations

import json
from pathlib import Path
from fastapi.testclient import TestClient


def test_sample_calls_exact_match(client: TestClient) -> None:
    samples = json.loads(Path("data/sample_calls.json").read_text(encoding="utf-8"))
    for sample in samples:
        tool = sample["tool"]
        req = sample["request"]
        expected = sample["response"]

        resp = client.post(f"/tools/{tool}", json=req)
        assert resp.status_code == 200, f"{tool} failed with {resp.text}"
        body = resp.json()

        if tool == "search_faqs":
            assert body["ok"] is True
            results = body["data"]["results"]
            assert len(results) >= 1
            assert results[0] == expected["data"]["results"][0]
        else:
            assert body == expected, f"Mismatch for {tool}: {body} != {expected}"
