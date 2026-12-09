import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from secrets import token_urlsafe
from threading import Barrier

import pytest
from fastapi.testclient import TestClient

from src.studyspace import storage
from src.studyspace.api import create_app

START = "2030-09-09T10:00:00Z"
END = "2030-09-09T11:00:00Z"
SLOT = {"room_id": 1, "start_at": START, "end_at": END}


@pytest.fixture
def keys():
    return {user: token_urlsafe(32) for user in ("alice", "bob")}


@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "studyspace.db"


@pytest.fixture
def client(db_path, keys):
    with TestClient(create_app(db_path, keys)) as api:
        yield api


def authorization(keys, user="alice"):
    return {"X-API-Key": keys[user]}


def reserve(client, keys, user="alice", **overrides):
    return client.post(
        "/v1/bookings", json={**SLOT, **overrides}, headers=authorization(keys, user)
    )


def assert_error(response, status):
    assert response.status_code == status, response.text
    error = response.json()["error"]
    assert error["status"] == status
    assert error["message"]
    assert isinstance(error["issues"], list)


def test_docs_and_health(client):
    assert client.get("/docs").status_code == 200
    assert client.get("/v1/health").json() == {"status": "ok"}
    schema = client.get("/openapi.json").json()
    assert sorted(schema["paths"]) == [
        "/v1/bookings",
        "/v1/bookings/{booking_id}",
        "/v1/health",
        "/v1/rooms",
    ]
    assert schema["components"]["securitySchemes"]["APIKeyHeader"]["name"] == "X-API-Key"


def test_room_filters(client, keys):
    rooms = client.get("/v1/rooms").json()
    assert [room["capacity"] for room in rooms] == [4, 8, 12]
    assert reserve(client, keys, room_id=2).status_code == 201
    params = {"min_capacity": 8, "start_at": START, "end_at": END}
    assert [room["id"] for room in client.get("/v1/rooms", params=params).json()] == [3]
    adjacent = {**params, "start_at": END, "end_at": "2030-09-09T12:00:00Z"}
    assert [room["id"] for room in client.get("/v1/rooms", params=adjacent).json()] == [2, 3]


@pytest.mark.parametrize(
    "overrides",
    [
        {"end_at": START},
        {"end_at": "2030-09-09T09:59:59Z"},
        {"start_at": "2030-09-09T10:00:00"},
        {"start_at": "tomorrow"},
        {"start_at": 1_000_000_000},
        {"start_at": "0001-01-01T00:00:00+01:00"},
        {"room_id": 0},
        {"room_id": 2**63},
        {"owner": "bob"},
    ],
)
def test_invalid_booking(client, keys, overrides):
    response = reserve(client, keys, **overrides)
    assert_error(response, 422)
    assert response.json()["error"]["issues"]


@pytest.mark.parametrize(
    "params",
    [
        {"start_at": START},
        {"end_at": END},
        {"start_at": END, "end_at": START},
        {"start_at": START, "end_at": START},
        {"start_at": "2030-09-09T10:00:00", "end_at": END},
        {"min_capacity": -1},
        {"min_capacity": 2**63},
    ],
)
def test_invalid_room_query(client, params):
    assert_error(client.get("/v1/rooms", params=params), 422)


def test_conflict_adjacent_slots_and_rebooking(client, keys):
    first = reserve(client, keys)
    assert first.status_code == 201
    booking_id = first.json()["id"]

    assert_error(reserve(client, keys, "bob"), 409)
    assert_error(
        reserve(
            client,
            keys,
            "bob",
            start_at="2030-09-09T14:30:00+04:00",
            end_at="2030-09-09T16:00:00+04:00",
        ),
        409,
    )
    assert reserve(client, keys, "bob", room_id=2).status_code == 201
    assert (
        reserve(client, keys, "bob", start_at=END, end_at="2030-09-09T12:00:00Z").status_code == 201
    )
    assert (
        reserve(client, keys, "bob", start_at="2030-09-09T09:00:00Z", end_at=START).status_code
        == 201
    )
    assert (
        client.delete(f"/v1/bookings/{booking_id}", headers=authorization(keys)).status_code == 204
    )
    rebooked = reserve(client, keys, "bob")
    assert rebooked.status_code == 201
    assert rebooked.json()["id"] != booking_id


def test_booking_ownership(client, keys):
    booking = reserve(client, keys).json()
    path = f"/v1/bookings/{booking['id']}"
    bob = authorization(keys, "bob")
    alice = authorization(keys)
    assert client.get("/v1/bookings", headers=bob).json() == []
    assert_error(client.delete(path, headers=bob), 404)
    assert client.get("/v1/bookings", headers=alice).json() == [booking]
    cancelled = client.delete(path, headers=alice)
    assert cancelled.status_code == 204 and cancelled.content == b""
    assert client.get("/v1/bookings", headers=alice).json() == []
    assert_error(client.delete(path, headers=alice), 404)


def test_auth_and_missing_resources(client, keys):
    assert_error(client.get("/v1/bookings"), 401)
    assert_error(client.get("/v1/bookings", headers={"X-API-Key": token_urlsafe(32)}), 401)
    assert_error(client.post("/v1/bookings", json=SLOT), 401)
    assert_error(client.delete("/v1/bookings/1"), 401)
    assert_error(client.delete("/v1/bookings/0", headers=authorization(keys)), 422)
    assert_error(reserve(client, keys, room_id=99), 404)
    assert_error(client.get("/missing"), 404)


def test_two_concurrent_requests_get_one_booking(db_path, keys, monkeypatch):
    barrier = Barrier(2, timeout=5)
    original_reserve = storage.Storage.reserve

    def synchronized_reserve(self, owner, booking):
        barrier.wait()
        return original_reserve(self, owner, booking)

    # Synchronize inside the request handlers so success cannot be explained
    # by one HTTP client completing its entire request before the other starts.
    monkeypatch.setattr(storage.Storage, "reserve", synchronized_reserve)
    with (
        TestClient(create_app(db_path, keys)) as first,
        TestClient(create_app(db_path, keys)) as second,
        ThreadPoolExecutor(max_workers=2) as pool,
    ):
        alice = pool.submit(reserve, first, keys)
        bob = pool.submit(reserve, second, keys, "bob")
        assert sorted(
            [alice.result(timeout=10).status_code, bob.result(timeout=10).status_code]
        ) == [201, 409]
        bookings = [
            *first.get("/v1/bookings", headers=authorization(keys)).json(),
            *second.get("/v1/bookings", headers=authorization(keys, "bob")).json(),
        ]
        assert len(bookings) == 1


def test_booking_survives_restart(db_path, keys):
    with TestClient(create_app(db_path, keys)) as first:
        booking = reserve(first, keys).json()
    with TestClient(create_app(db_path, keys)) as second:
        assert second.get("/v1/bookings", headers=authorization(keys)).json() == [booking]


def test_database_busy_returns_retryable_error(client, db_path, keys, monkeypatch):
    monkeypatch.setattr(storage, "BUSY_TIMEOUT_SECONDS", 0.05)
    lock = sqlite3.connect(db_path)
    try:
        lock.execute("BEGIN IMMEDIATE")
        response = reserve(client, keys)
        assert_error(response, 503)
        assert response.headers["Retry-After"] == "1"
    finally:
        lock.close()
    assert reserve(client, keys).status_code == 201


def test_unavailable_database_is_unhealthy(client, db_path):
    db_path.unlink()
    assert_error(client.get("/v1/health"), 503)


def test_missing_credentials_fail_startup(db_path):
    with (
        pytest.raises(RuntimeError, match="STUDYSPACE_ALICE_KEY"),
        TestClient(create_app(db_path, {})),
    ):
        pytest.fail("Opened service without configured credentials")


def test_log_contains_request_id_but_no_key(client, keys, caplog, monkeypatch):
    import logging

    monkeypatch.setattr(logging.getLogger("studyspace"), "propagate", True)
    with caplog.at_level(logging.INFO, logger="studyspace"):
        response = client.get("/v1/bookings", headers=authorization(keys))
    event = json.loads(caplog.messages[-1])
    assert event["request_id"] == response.headers["X-Request-ID"]
    assert event["route"] == "/v1/bookings"
    assert event["status"] == 200
    assert event["duration_ms"] >= 0
    assert keys["alice"] not in caplog.text
