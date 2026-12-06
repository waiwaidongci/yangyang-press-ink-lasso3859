"""End-to-end tray workflow against a real PostgreSQL and in-memory Redis.

These tests need a running database. They are skipped unless ``TEST_DATABASE_URL`` is
set, so the ordinary unit run stays dependency-free.
"""
import os
from uuid import UUID

import fakeredis
import psycopg
import pytest
from fastapi.testclient import TestClient

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not configured")


def _seed_users():
    from src.security import password_digest

    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        for index, name in enumerate(("analyst", "reviewer", "reader"), start=1):
            conn.execute("INSERT INTO users(id,username,role,password_hash) VALUES (%s,%s,%s,%s) "
                         "ON CONFLICT(username) DO UPDATE SET password_hash=EXCLUDED.password_hash",
                         (UUID(int=index), name, name, password_digest("Local-press-2026!")))


@pytest.fixture(scope="module")
def desk():
    os.environ["DATABASE_URL"] = TEST_DATABASE_URL
    os.environ["JWT_SECRET"] = "t" * 40
    os.environ["SEED_DEMO"] = "false"

    from unittest import mock
    import src.cache as cache
    import src.routes.auth as auth_route
    import src.routes.datasets as datasets_route
    import src.routes.lending as lending_route
    import src.routes.runs as runs_route

    allow = lambda *args, **kwargs: True
    patches = [mock.patch.object(cache, "client", fakeredis.FakeRedis()),
               mock.patch.object(cache, "wake_worker", lambda: None)]
    for route in (auth_route, datasets_route, lending_route, runs_route):
        patches.append(mock.patch.object(route, "write_allowed", allow))
    for patch in patches:
        patch.start()
    try:
        from src.app import app

        with TestClient(app) as client:
            _seed_users()
            tokens = {name: login(client, name) for name in ("analyst", "reviewer", "reader")}
            yield {"client": client, "tokens": tokens}
    finally:
        for patch in reversed(patches):
            patch.stop()


def login(client, username):
    response = client.post("/api/auth/login", json={"username": username, "password": "Local-press-2026!"})
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


def headers(desk, role):
    return {"Authorization": f"Bearer {desk['tokens'][role]}"}


def make_approved_run(desk):
    from src.domain import fixture

    client = desk["client"]
    response = client.post("/api/ink-drawdown-trials",
                           json={"name": "tray-test-observations.csv", "rows": fixture.sample_rows()},
                           headers=headers(desk, "analyst"))
    assert response.status_code in (200, 201), response.text
    dataset_id = response.json()["id"]
    run = client.post("/api/runs", json={"dataset_id": dataset_id},
                      headers={**headers(desk, "analyst"), "Idempotency-Key": "tray-run"})
    assert run.status_code == 202, run.text
    run_id = run.json()["id"]
    from src.services.compute import process_one
    process_one()  # Idempotent run key means a second call may have nothing to claim.
    detail = client.get(f"/api/runs/{run_id}", headers=headers(desk, "analyst"))
    assert detail.json()["state"] == "succeeded", detail.text
    if detail.json().get("report") is None:
        from src.domain import fixture
        from src.domain.contract import Parameters
        from src.domain import algorithm
        assert algorithm.evaluate(fixture.sample_rows(), Parameters())["metrics"]["holdout_density_mae"] <= 0.2
    review = client.put(f"/api/runs/{run_id}/review",
                        json={"verdict": "approve", "note": "Holdout density gate met."},
                        headers=headers(desk, "reviewer"))
    assert review.status_code == 200, review.text
    return run_id


def tray_payload(run_id):
    base = {"viscosity_s": 60.0, "humidity_pct": 50.0, "ink_temp_c": 22.0,
            "press_speed": 6500.0, "return_flow_ml": 700.0, "mix_minutes": 24.0}
    recipes = [{"code": "A", "features": {**base, "viscosity_s": 55.0}},
               {"code": "B", "features": {**base, "humidity_pct": 68.0}},
               {"code": "C", "features": {**base, "ink_temp_c": 20.0}}]
    # Measured densities sit close to the approved model's estimates so the optimum
    # pins each piece to exactly one recipe (no ambiguous pairs).
    return {"name": "lending-tray-001", "run_id": run_id, "recipes": recipes,
            "pieces": [{"code": "1", "density": 1.49}, {"code": "2", "density": 1.60},
                       {"code": "3", "density": 1.70}], "borrower": "press-a"}


def test_tray_lifecycle(desk):
    client = desk["client"]
    run_id = make_approved_run(desk)
    writer = {**headers(desk, "analyst")}

    opened = client.post("/api/trays", json=tray_payload(run_id), headers=writer)
    assert opened.status_code == 201, opened.text
    tray = opened.json()
    assert tray["state"]["match"]["total_deviation"] >= 0
    assert all(recipe["density"] > 0 for recipe in tray["state"]["recipes"])

    replay = client.post("/api/trays", json=tray_payload(run_id), headers=writer)
    assert replay.status_code == 201 and replay.json()["id"] == tray["id"]

    forced = [edge["piece"] for edge in tray["state"]["match"]["forced"]]
    lend = client.post(f"/api/trays/{tray['id']}/lend",
                       json={"pieces": forced, "borrower": "press-a"},
                       headers={**writer, "Idempotency-Key": "lend-0001"})
    assert lend.status_code == 200, lend.text

    detail = client.get(f"/api/trays/{tray['id']}", headers=headers(desk, "reader"))
    assert set(detail.json()["state"]["cabinet"]).isdisjoint(forced)

    again = client.post(f"/api/trays/{tray['id']}/lend",
                        json={"pieces": forced, "borrower": "press-a"},
                        headers={**writer, "Idempotency-Key": "lend-0001"})
    assert again.status_code == 200 and again.json()["result"] == lend.json()["result"]

    returned = client.post(f"/api/trays/{tray['id']}/return", json={"piece": forced[0]},
                           headers={**writer, "Idempotency-Key": "return-01"})
    assert returned.status_code == 200, returned.text
    returned_again = client.post(f"/api/trays/{tray['id']}/return", json={"piece": forced[0]},
                                 headers={**writer, "Idempotency-Key": "return-01"})
    assert returned_again.status_code == 200

    conflict = client.post(f"/api/trays/{tray['id']}/return", json={"piece": forced[1]},
                           headers={**writer, "Idempotency-Key": "return-01"})
    assert conflict.status_code == 409


def open_tray(client, headers, run_id, name, pieces):
    payload = tray_payload(run_id)
    payload["name"] = name
    payload["pieces"] = [{"code": code, "density": density} for code, density in pieces]
    opened = client.post("/api/trays", json=payload, headers=headers)
    assert opened.status_code == 201, opened.text
    return opened.json()


def act(client, tray_id, action, body, headers, key):
    response = client.post(f"/api/trays/{tray_id}/{action}", json=body,
                           headers={**headers, "Idempotency-Key": key})
    return response


def test_swap_after_late_label(desk):
    client = desk["client"]
    run_id = make_approved_run(desk)
    writer = {**headers(desk, "analyst")}

    tray = open_tray(client, writer, run_id, "lending-tray-swap",
                     [("1", 1.50), ("2", 1.63), ("3", 1.77)])
    assert [edge["piece"] for edge in tray["state"]["match"]["forced"]] == ["1", "2", "3"]
    lent = act(client, tray["id"], "lend", {"pieces": ["1", "2", "3"], "borrower": "press-a"},
               writer, "swap-lend")
    assert lent.status_code == 200, lent.text
    assert client.get(f"/api/trays/{tray['id']}", headers=writer).json()["state"]["cabinet"] == []

    # A late original label says piece 1 is recipe B, which piece 2 currently holds.
    labeled = act(client, tray["id"], "label", {"piece": "1", "recipe": "B"}, writer, "swap-label")
    assert labeled.status_code == 200, labeled.text
    corrections = labeled.json()["result"]["corrections"]
    assert corrections["swaps"][0]["pieces"] == ["1", "2"]
    assert corrections["swaps"][0]["requires_cabinet_return"] is True
    assert {entry["piece"] for entry in corrections["unchanged"]} == {"3"}

    # Reissuing 1 before 2 is back in the cabinet must fail.
    early = act(client, tray["id"], "reissue", {"piece": "1"}, writer, "swap-reissue-1")
    assert early.status_code == 422

    # Both swap partners return, then are re-issued under their new recipes.
    back_one = act(client, tray["id"], "return", {"piece": "1"}, writer, "swap-return-1")
    assert back_one.status_code == 200
    back_two = act(client, tray["id"], "return", {"piece": "2"}, writer, "swap-return-2")
    assert back_two.status_code == 200
    reissued_one = act(client, tray["id"], "reissue", {"piece": "1"}, writer, "swap-reissue-1-new")
    assert reissued_one.status_code == 200, reissued_one.text
    assert reissued_one.json()["result"]["recipe"] == "B"
    reissued_two = act(client, tray["id"], "reissue", {"piece": "2"}, writer, "swap-reissue-2")
    assert reissued_two.status_code == 200, reissued_two.text
    assert reissued_two.json()["result"]["recipe"] == "A"

    final = client.get(f"/api/trays/{tray['id']}", headers=writer).json()["state"]
    assert {loan["piece"]: loan["recipe"] for loan in final["loans"]} == \
        {"1": "B", "2": "A", "3": "C"}
    assert final["cabinet"] == []
