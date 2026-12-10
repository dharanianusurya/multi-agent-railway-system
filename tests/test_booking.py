import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from backend.booking import BookingEngine, BookingError
from backend.catalog import today
from backend.main import create_app

DAY = str(today())
TRAIN, COACH = "12739", "3AC"


@pytest.fixture
def engine(tmp_path):
    instance = BookingEngine(tmp_path / "seats.db")
    instance.seed(DAY)
    return instance


def reserve(engine, owner, key="key", passengers=1, **options):
    return engine.reserve(owner, key, TRAIN, DAY, COACH, passengers, **options)


def fill_coach(engine):
    tickets = [reserve(engine, f"owner-{index}", passengers=size) for index, size in enumerate((4, 4, 4, 3))]
    for index, ticket in enumerate(tickets):
        engine.confirm(f"owner-{index}", ticket["pnr"])
    return tickets


def test_concurrent_last_seat_and_idempotent_requests(engine):
    for index, group_size in enumerate((4, 4, 4, 2)):
        reserve(engine, f"existing-{index}", passengers=group_size)
    gate = threading.Barrier(16)

    def attempt(index):
        gate.wait()
        try:
            return reserve(engine, f"racer-{index}")
        except BookingError:
            return None

    with ThreadPoolExecutor(max_workers=16) as pool:
        results = list(pool.map(attempt, range(16)))
    winners = [(i, item) for i, item in enumerate(results) if item]
    assert len(winners) == 1
    index, ticket = winners[0]
    assert reserve(engine, f"racer-{index}")["pnr"] == ticket["pnr"]
    with pytest.raises(BookingError, match="already been used"):
        reserve(engine, f"racer-{index}", passengers=2)
    assert engine.audit(DAY) == {
        "capacity": 145, "available": 130, "held": 15, "confirmed": 0,
        "invalid_assignments": 0, "invalid_group_sizes": 0, "double_bookings": 0,
    }


def test_cancellation_promotes_fifo_group_and_repeat_is_safe(engine):
    seats = fill_coach(engine)
    first = reserve(engine, "group", passengers=4, waitlist=True)
    second = reserve(engine, "solo", waitlist=True)
    assert (first["position"], second["position"]) == (1, 2)
    engine.cancel("owner-3", seats[3]["pnr"])  # Three seats, insufficient for the group.
    assert engine.tickets("group")[0]["status"] == "WAITLISTED"
    assert engine.tickets("solo")[0]["position"] == 2
    with pytest.raises(BookingError, match="no longer available"):
        reserve(engine, "queue-jumper")
    engine.cancel("owner-0", seats[0]["pnr"])
    engine.cancel("owner-0", seats[0]["pnr"])
    for owner, original, size in (("group", first, 4), ("solo", second, 1)):
        ticket = engine.tickets(owner)[0]
        assert ticket["status"] == "CONFIRMED"
        assert ticket["pnr"] == original["pnr"]
        assert len(ticket["seats"]) == size
        assert [event["type"] for event in ticket["events"]] == ["WAITLISTED", "WAITLIST_PROMOTED"]


def test_expiry_at_payment_boundary_promotes_waitlist_after_restart(tmp_path):
    current = [10.0]
    database = tmp_path / "restart.db"
    engine = BookingEngine(database, clock=lambda: current[0])
    held = [reserve(engine, f"held-{index}", passengers=size) for index, size in enumerate((4, 4, 4, 3))]
    queued = reserve(engine, "queue", passengers=3, waitlist=True)
    current[0] = 130
    restarted = BookingEngine(database, clock=lambda: current[0])
    assert restarted.confirm("held-0", held[0]["pnr"])["status"] == "EXPIRED"
    new = restarted.tickets("queue")[0]
    assert new["pnr"] == queued["pnr"]
    assert new["status"] == "CONFIRMED"
    assert restarted.recover() == 0


def test_rebooking_is_atomic_and_owner_scoped(engine):
    original = reserve(engine, "traveler", passengers=2)
    engine.confirm("traveler", original["pnr"])
    with pytest.raises(BookingError, match="not found"):
        engine.cancel("other", original["pnr"])
    with pytest.raises(BookingError, match="same group"):
        engine.reserve("traveler", "wrong-size", "12727", DAY, "SL", 3, replaces=original["pnr"])
    for index in range(2):
        engine.reserve(f"booked-lowers-{index}", "lower-group", "12727", DAY, "SL", 4, preference="Lower")
    with pytest.raises(BookingError, match="preferred berths"):
        engine.reserve("traveler", "preference", "12727", DAY, "SL", 2, preference="Lower",
                       replaces=original["pnr"])
    assert engine.tickets("traveler")[0]["status"] == "CONFIRMED"
    proposed = engine.reserve("traveler", "replacement", "12727", DAY, "SL", 2, replaces=original["pnr"])
    held, valid = engine.tickets("traveler")
    assert held["status"] == "HELD" and valid["status"] == "CONFIRMED"
    new = engine.confirm("traveler", proposed["pnr"])
    assert new["fare_difference"] == 2 * (450 - 890)
    assert engine.confirm("traveler", new["pnr"])["status"] == "CONFIRMED"
    assert engine.tickets("traveler")[1]["status"] == "REBOOKED"


def test_same_train_on_a_different_day_has_independent_inventory(engine):
    from datetime import timedelta

    fill_coach(engine)
    tomorrow = str(today() + timedelta(days=1))
    next_day_booking = engine.reserve("tomorrow", "first", TRAIN, tomorrow, COACH, 4)
    assert len(next_day_booking["seats"]) == 4
    assert engine.audit(DAY)["confirmed"] == 15
    assert engine.audit(tomorrow)["held"] == 4


def test_api_review_and_assistant_edge_cases(tmp_path, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with TestClient(create_app(tmp_path / "api.db")) as client:
        assert client.get("/api/tickets").status_code == 401
        assert client.get("/api/session").status_code == 200
        payload = {"train": TRAIN, "day": DAY, "coach": COACH, "passengers": 2}
        headers = {"Idempotency-Key": "repeat-request"}
        booking = client.post("/api/reservations", json=payload, headers=headers).json()
        assert booking["status"] == "HELD"
        assert client.post("/api/reservations", json=payload, headers=headers).json()["pnr"] == booking["pnr"]
        for prompt in ("Did you cancel my ticket?", "Nope don't confirm the ticket"):
            assistant = client.post("/api/assistant", json={"text": prompt}).json()
            assert assistant["action"] == "tickets"
            assert assistant["tickets"][0]["status"] == "HELD"
        request = {"text": "Three lower berths from Vizg to Hyderabad tmrw, email me at rider@example.com"}
        answer = client.post("/api/assistant", json=request).json()
        assert answer["masked"]
        assert answer["context"]["passengers"] == 3
        assert answer["context"]["origin"] == "VSKP"
        assert answer["options"][0]["train"] == "12727"
        unclear = client.post("/api/assistant", json={"text": "Train from Somewhere to Hyderabad tomorrow"}).json()
        assert "Which station" in unclear["message"]
        blank = client.post("/api/assistant", json={"text": "  "})
        assert blank.status_code == 422
        token = client.cookies.get("berthwise_session")
        client.cookies.clear()
        client.get("/api/session")
        assert client.cookies.get("berthwise_session") != token
        assert client.post(f"/api/tickets/{booking['pnr']}/cancel").status_code == 404
