from __future__ import annotations

from pathlib import Path
import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture()
def client(tmp_path: Path) -> TestClient:
    log_file = tmp_path / "actions_log.jsonl"
    app = create_app(data_dir="data", actions_log_path=str(log_file))
    return TestClient(app)
