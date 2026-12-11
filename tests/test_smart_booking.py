from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from threading import Barrier

import pytest
from fastapi.testclient import TestClient

from backend.booking import BookingEngine, BookingError
from backend.main import create_app
from backend.smart_booking import IST, SmartPlan, preview_plan, run_plan

DAY = date(2030, 1, 2)


def timestamp(day, hour):
    return datetime(2030, 1, day, hour, tzinfo=IST).timestamp()


@pytest.fixture
def simulator(tmp_path):
    now = [timestamp(2, 8)]
    return BookingEngine(tmp_path / "smart.db", clock=lambda: now[0]), now


def plan(**overrides):
    return SmartPlan.model_validate({
        "origin": "VSKP", "destination": "HYB", "day": DAY,
        "passengers": 2, "max_total": 2500, "classes": ["SL", "3AC"],
        "preference": "Lower", **overrides,
    })


def run(engine, selection, key="smart-key", owner="rider"):
    return run_plan(engine, owner, key, selection, lambda day: day)


def fill_sleeper(engine):
    for index, count in enumerate([4] * 7 + [2]):
        held = engine.reserve(f"filler-{index}", "fill", "12727", str(DAY), "SL", count)
        engine.confirm(f"filler-{index}", held["pnr"])
        yield held["pnr"]


def test_plan_waits_for_opening_and_then_respects_class_priority(simulator):
    engine, now = simulator
    now[0] = timestamp(1, 9)
    review = preview_plan(engine, plan())
    assert review["selection"] is None
    assert {row["opens_at"] for row in review["options"]} == {timestamp(1, 10), timestamp(1, 11)}
    with pytest.raises(BookingError, match="opens later"):
        run(engine, plan())
    assert engine.tickets("rider") == []
    now[0] = timestamp(1, 10)
    assert preview_plan(engine, plan())["selection"]["coach"] == "3AC"
    now[0] = timestamp(1, 11)
    assert preview_plan(engine, plan())["selection"]["coach"] == "SL"


def test_rechecks_ranking_at_execution_and_does_not_exceed_budget(simulator):
    engine, _ = simulator
    assert preview_plan(engine, plan())["selection"]["coach"] == "SL"
    list(fill_sleeper(engine))
    with pytest.raises(BookingError, match="No seats or approved waitlist"):
        run(engine, plan(max_total=1000))
    assert engine.tickets("rider") == []
    result = run(engine, plan(mode="confirm"))
    assert (result["train"], result["coach"], result["fare"], result["status"]) == ("12739", "3AC", 1780, "CONFIRMED")
    assert [seat["berth"] for seat in result["seats"]] == ["Lower", "Lower"]
    assert result["expires"] is None


def test_approved_berth_fallback_is_held_for_existing_checkout(simulator):
    engine, now = simulator
    for index in range(2):
        engine.reserve(f"lowers-{index}", "fill", "12727", str(DAY), "SL", 4, preference="Lower")
    with pytest.raises(BookingError):
        run(engine, plan(classes=["SL"]))
    result = run(engine, plan(classes=["SL"], allow_alternate_berths=True))
    assert result["status"] == "HELD"
    assert result["expires"] == now[0] + 120
    assert all(seat["berth"] != "Lower" for seat in result["seats"])
    assert engine.confirm("rider", result["pnr"])["status"] == "CONFIRMED"


def test_waitlist_requires_consent_and_promotes_with_same_ticket(simulator):
    engine, _ = simulator
    tickets = list(fill_sleeper(engine))
    with pytest.raises(BookingError):
        run(engine, plan(classes=["SL"], preference=None))
    result = run(engine, plan(classes=["SL"], preference=None, allow_waitlist=True, mode="confirm"))
    assert (result["status"], result["position"]) == ("WAITLISTED", 1)
    engine.cancel("filler-0", tickets[0])
    promoted = engine.tickets("rider")[0]
    assert (promoted["pnr"], promoted["status"], len(promoted["seats"])) == (result["pnr"], "CONFIRMED", 2)


def test_concurrent_replay_returns_only_one_ticket(simulator):
    engine, _ = simulator
    barrier = Barrier(6)

    def submit(_index):
        barrier.wait()
        return run(engine, plan(mode="confirm"))

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(submit, range(6)))
    assert len({ticket["pnr"] for ticket in results}) == 1
    assert len(engine.tickets("rider")) == 1
    with pytest.raises(BookingError, match="already been used"):
        run(engine, plan(mode="hold"))


def test_chat_drafts_a_plan_without_reserving_or_granting_waitlist_consent(tmp_path, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with TestClient(create_app(tmp_path / "chat.db")) as client:
        client.get("/api/session")
        reply = client.post("/api/assistant", json={
            "text": "Book two lower berths from Vizag to Hyderabad tomorrow; Sleeper or 3AC up to ₹2,500"
        })
        assert reply.status_code == 200
        draft = reply.json()["plan"]
        assert (draft["origin"], draft["destination"], draft["passengers"], draft["preference"]) == (
            "VSKP", "HYB", 2, "Lower",
        )
        assert (draft["classes"], draft["max_total"]) == (["SL", "3AC"], 2500)
        payload = draft | {"allow_alternate_berths": False, "allow_waitlist": True}
        assert client.post("/api/smart-booking/preview", json=payload).status_code == 422
        assert client.post("/api/smart-booking/preview", json=draft).status_code == 200
        assert client.get("/api/tickets").json() == []
