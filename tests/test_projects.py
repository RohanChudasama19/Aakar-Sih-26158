import pytest
from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app, raise_server_exceptions=False)

def test_project_crud():
    # 1. Create
    res = client.post("/api/projects", json={"name": "Test Proj", "location": "Test Loc"})
    assert res.status_code == 201
    pid = res.json()["id"]
    assert res.json()["name"] == "Test Proj"

    # 2. Get Listing
    res = client.get("/api/projects")
    assert res.status_code == 200
    pids = [p["id"] for p in res.json()]
    assert pid in pids
    assert "default-legacy-project" in pids

    # 3. Get Detail
    res = client.get(f"/api/projects/{pid}")
    assert res.status_code == 200
    assert res.json()["name"] == "Test Proj"

    # 4. Update
    res = client.patch(f"/api/projects/{pid}", json={"name": "Updated Proj"})
    assert res.status_code == 200
    assert res.json()["name"] == "Updated Proj"

    # 5. Archive (Delete)
    res = client.delete(f"/api/projects/{pid}")
    assert res.status_code == 200
    assert res.json()["archived_at"] is not None

    # Verify not in active listing
    res = client.get("/api/projects")
    pids = [p["id"] for p in res.json()]
    assert pid not in pids

    # 6. Restore
    res = client.post(f"/api/projects/{pid}/restore")
    assert res.status_code == 200
    assert res.json()["archived_at"] is None

    # Verify back in active listing
    res = client.get("/api/projects")
    pids = [p["id"] for p in res.json()]
    assert pid in pids

def test_project_missions():
    res = client.get("/api/projects/default-legacy-project/missions")
    assert res.status_code == 200
    assert isinstance(res.json(), list)
    # the legacy project should have mars and colorado (at least the ones present in test db setup)
