import hashlib
from datetime import date, datetime, time, timedelta
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .booking import BookingError, HOLD_SECONDS, WAITLIST_LIMIT
from .catalog import BERTHS, STATIONS, TRAINS

IST = ZoneInfo("Asia/Kolkata")
Coach = Literal["SL", "3AC", "CC"]
Berth = Literal["Lower", "Middle", "Upper", "Side lower", "Window", "Aisle"]


class SmartPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    origin: str
    destination: str
    day: date
    passengers: Annotated[int, Field(ge=1, le=4)]
    max_total: Annotated[int, Field(ge=1, le=100000)]
    classes: Annotated[list[Coach], Field(min_length=1, max_length=3)]
    preference: Berth | None = None
    allow_alternate_berths: bool = False
    allow_waitlist: bool = False
    mode: Literal["hold", "confirm"] = "hold"

    @model_validator(mode="after")
    def validate_constraints(self):
        if self.origin not in STATIONS or self.destination not in STATIONS or self.origin == self.destination:
            raise ValueError("Choose two different supported stations.")
        if len(set(self.classes)) != len(self.classes):
            raise ValueError("Each allowed class can appear only once.")
        if self.preference and self.allow_waitlist and not self.allow_alternate_berths:
            raise ValueError("Waitlist promotion can assign any berth. Allow alternate berths or turn off the waitlist.")
        return self


def candidates(engine, db, plan, now):
    day = str(plan.day)
    ranked = []
    for train, (name, origin, destination, departure, _, _, coaches) in TRAINS.items():
        if (origin, destination) != (plan.origin, plan.destination):
            continue
        departure_at = datetime.combine(plan.day, time.fromisoformat(departure), IST).timestamp()
        for priority, coach in enumerate(plan.classes):
            if coach not in coaches:
                continue
            _, fare = coaches[coach]
            total = fare * plan.passengers
            if total > plan.max_total:
                continue
            opens_at = datetime.combine(plan.day - timedelta(days=1), time(11 if coach == "SL" else 10), IST).timestamp()
            if now >= departure_at:
                continue
            supported = plan.preference in BERTHS[coach]
            if plan.preference and not supported and not plan.allow_alternate_berths:
                continue
            preference = plan.preference if supported else None
            service = (train, day, coach)
            seats = engine.free_seats(db, service, preference)
            queue = db.execute(
                "SELECT COUNT(*) FROM bookings WHERE train=? AND day=? AND coach=? AND status='WAITLISTED'",
                service,
            ).fetchone()[0]
            matches = not plan.preference or (
                supported and sum(seat["berth"] == preference for seat in seats) >= plan.passengers
            )
            available = len(seats) >= plan.passengers and not queue
            if now < opens_at:
                state = "opens_later"
            elif available and (matches or plan.allow_alternate_berths):
                state = "available"
            elif not available and plan.allow_waitlist and queue < WAITLIST_LIMIT:
                state = "waitlist"
            else:
                state = "unavailable"
            option = dict(train=train, name=name, coach=coach, total=total, state=state,
                          matches_preference=matches, opens_at=opens_at)
            rank = (not matches, priority, total, departure_at, train)
            ranked.append((rank, option, preference, seats))
    return sorted(ranked, key=lambda row: row[0])


def decision(rows):
    for state in ("available", "waitlist"):
        if selected := next((row for row in rows if row[1]["state"] == state), None):
            return selected
    return None


def preview_plan(engine, plan):
    day = str(plan.day)
    if not engine.is_seeded(day):
        engine.seed(day)
    engine.recover()
    with engine.connection() as db:
        db.execute("BEGIN")
        rows = candidates(engine, db, plan, engine.clock())
        selected = decision(rows)
        return {"options": [row[1] for row in rows], "selection": selected[1] if selected else None}


def run_plan(engine, owner, key, plan, validate_day):
    day = str(plan.day)
    # Seed valid departures before taking the booking lock. Completed retries can
    # still return the original ticket once its journey date has passed.
    try:
        validate_day(day)
        valid_day = True
    except ValueError:
        valid_day = False
    if valid_day and not engine.is_seeded(day):
        engine.seed(day)
    engine.recover()
    fingerprint = hashlib.sha256(("smart-booking:" + plan.model_dump_json()).encode()).hexdigest()
    with engine.transaction() as db:
        now = engine.clock()
        engine.sweep(db, now)
        prior = db.execute("SELECT * FROM requests WHERE owner=? AND request_key=?", (owner, key)).fetchone()
        if prior:
            if prior["fingerprint"] != fingerprint:
                raise BookingError("This request key has already been used for another selection.")
            return engine.view(db, prior["booking_id"])
        if not valid_day:
            raise BookingError("Choose a date between today and 30 days from today.", 422)
        rows = candidates(engine, db, plan, now)
        selected = decision(rows)
        if not selected:
            if any(row[1]["state"] == "opens_later" for row in rows):
                raise BookingError("A matching Tatkal window opens later. Review the opening times and try again.")
            raise BookingError("No seats or approved waitlist options match this plan. Review your limits and try again.")
        _, option, preference, seats = selected
        if option["state"] == "waitlist":
            status = "WAITLISTED"
        else:
            status = "CONFIRMED" if plan.mode == "confirm" else "HELD"
        expires = now + HOLD_SECONDS if status == "HELD" else None
        booking_id = engine.create_booking(db, owner, (option["train"], day, option["coach"]), plan.passengers,
                                           preference, status, expires, now, seats)
        db.execute("INSERT INTO requests VALUES (?,?,?,?)", (owner, key, fingerprint, booking_id))
        return engine.view(db, booking_id)
