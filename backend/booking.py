import hashlib
import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from .catalog import BERTHS, CLASSES, STATIONS, TRAINS

SCHEMA = """
CREATE TABLE IF NOT EXISTS departures (
    train TEXT NOT NULL, day TEXT NOT NULL, PRIMARY KEY(train, day)
);
CREATE TABLE IF NOT EXISTS bookings (
    id INTEGER PRIMARY KEY, pnr TEXT NOT NULL UNIQUE, owner TEXT NOT NULL,
    train TEXT NOT NULL, day TEXT NOT NULL, coach TEXT NOT NULL,
    passengers INTEGER NOT NULL CHECK(passengers BETWEEN 1 AND 4),
    preference TEXT, fare INTEGER NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('HELD','CONFIRMED','WAITLISTED','CANCELLED','EXPIRED','REBOOKED')),
    expires REAL, created REAL NOT NULL, replaces INTEGER REFERENCES bookings(id),
    FOREIGN KEY(train, day) REFERENCES departures(train, day)
);
CREATE INDEX IF NOT EXISTS queue ON bookings(train, day, coach, status, id);
CREATE INDEX IF NOT EXISTS owner_tickets ON bookings(owner, id);
CREATE UNIQUE INDEX IF NOT EXISTS replacement_hold ON bookings(replaces) WHERE status = 'HELD';
CREATE TABLE IF NOT EXISTS seats (
    train TEXT NOT NULL, day TEXT NOT NULL, coach TEXT NOT NULL, number INTEGER NOT NULL,
    berth TEXT NOT NULL, booking_id INTEGER REFERENCES bookings(id),
    PRIMARY KEY(train, day, coach, number), FOREIGN KEY(train, day) REFERENCES departures(train, day)
);
CREATE INDEX IF NOT EXISTS seat_assignment ON seats(booking_id);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY, booking_id INTEGER NOT NULL REFERENCES bookings(id),
    type TEXT NOT NULL, created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS requests (
    owner TEXT NOT NULL, request_key TEXT NOT NULL, fingerprint TEXT NOT NULL,
    booking_id INTEGER NOT NULL REFERENCES bookings(id), PRIMARY KEY(owner, request_key)
);
"""
HOLD_SECONDS = 120
WAITLIST_LIMIT = 15


class BookingError(Exception):
    def __init__(self, message, status=409):
        super().__init__(message)
        self.status = status


class BookingEngine:
    def __init__(self, path, clock=time.time):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.clock = clock
        with self.connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path, timeout=20, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            yield db
        finally:
            db.close()

    @contextmanager
    def transaction(self):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
                db.commit()
            except BaseException:
                db.rollback()
                raise

    def seed(self, day):
        with self.transaction() as db:
            for train, details in TRAINS.items():
                inserted = db.execute("INSERT OR IGNORE INTO departures VALUES (?,?)", (train, day))
                if inserted.rowcount:
                    db.executemany(
                        "INSERT INTO seats(train,day,coach,number,berth) VALUES (?,?,?,?,?)",
                        ((train, day, coach, n + 1, BERTHS[coach][n % len(BERTHS[coach])])
                         for coach, (capacity, _) in details[-1].items() for n in range(capacity)),
                    )

    def event(self, db, booking_id, kind, now):
        db.execute("INSERT INTO events(booking_id,type,created) VALUES (?,?,?)", (booking_id, kind, now))

    def free_seats(self, db, service, preference=None):
        return db.execute(
            """SELECT number, berth FROM seats WHERE train=? AND day=? AND coach=?
               AND booking_id IS NULL ORDER BY (berth = ?) DESC, number""", (*service, preference or "")
        ).fetchall()

    def assign(self, db, service, seats, booking_id):
        for seat in seats:
            updated = db.execute(
                """UPDATE seats SET booking_id=? WHERE train=? AND day=? AND coach=? AND number=?
                   AND booking_id IS NULL""", (booking_id, *service, seat["number"])
            )
            if updated.rowcount != 1:
                raise BookingError("Availability changed. Refresh your search.")

    def promote(self, db, service, now):
        queue = db.execute(
            "SELECT * FROM bookings WHERE train=? AND day=? AND coach=? AND status='WAITLISTED' ORDER BY id",
            service,
        ).fetchall()
        for booking in queue:
            available = self.free_seats(db, service, booking["preference"])
            if len(available) < booking["passengers"]:
                break
            self.assign(db, service, available[:booking["passengers"]], booking["id"])
            db.execute("UPDATE bookings SET status='CONFIRMED' WHERE id=?", (booking["id"],))
            self.event(db, booking["id"], "WAITLIST_PROMOTED", now)

    def release(self, db, booking, status, now):
        db.execute("UPDATE seats SET booking_id=NULL WHERE booking_id=?", (booking["id"],))
        db.execute("UPDATE bookings SET status=?,expires=NULL WHERE id=?", (status, booking["id"]))
        self.event(db, booking["id"], status, now)
        self.promote(db, tuple(booking[key] for key in ("train", "day", "coach")), now)

    def sweep(self, db, now):
        expired = db.execute("SELECT * FROM bookings WHERE status='HELD' AND expires<=? ORDER BY id", (now,)).fetchall()
        for booking in expired:
            self.release(db, booking, "EXPIRED", now)
        return len(expired)

    def recover(self):
        with self.connection() as db:
            pending = db.execute("SELECT 1 FROM bookings WHERE status='HELD' AND expires<=? LIMIT 1",
                                 (self.clock(),)).fetchone()
        if pending:
            with self.transaction() as db:
                return self.sweep(db, self.clock())
        return 0

    def owned(self, db, owner, pnr):
        row = db.execute("SELECT * FROM bookings WHERE owner=? AND pnr=?", (owner, pnr.upper())).fetchone()
        if row is None:
            raise BookingError("Ticket not found in your session.", 404)
        return row

    def view(self, db, booking_id):
        row = db.execute("SELECT * FROM bookings WHERE id=?", (booking_id,)).fetchone()
        result = {key: row[key] for key in
                  ("pnr", "train", "day", "coach", "passengers", "fare", "status", "expires", "preference")}
        result["train_name"] = TRAINS[row["train"]][0]
        result["seats"] = [dict(seat) for seat in db.execute(
            "SELECT number,berth FROM seats WHERE booking_id=? ORDER BY number", (booking_id,)
        )]
        result["events"] = [dict(event) for event in db.execute(
            "SELECT type,created FROM events WHERE booking_id=? ORDER BY id", (booking_id,)
        )]
        if row["status"] == "WAITLISTED":
            result["position"] = db.execute(
                "SELECT COUNT(*) FROM bookings WHERE train=? AND day=? AND coach=? AND status='WAITLISTED' AND id<=?",
                (row["train"], row["day"], row["coach"], booking_id),
            ).fetchone()[0]
        if row["replaces"]:
            previous = db.execute("SELECT pnr,fare FROM bookings WHERE id=?", (row["replaces"],)).fetchone()
            result["replaces"] = previous["pnr"]
            result["fare_difference"] = row["fare"] - previous["fare"]
        return result

    def reserve(self, owner, key, train, day, coach, passengers, preference=None,
                waitlist=False, replaces=None, accept_alternatives=False):
        if train not in TRAINS or coach not in TRAINS[train][-1]:
            raise BookingError("Choose a valid train and class.", 422)
        if not 1 <= passengers <= 4 or (preference and preference not in BERTHS[coach]):
            raise BookingError("Choose a supported passenger count and berth preference.", 422)
        if waitlist and replaces:
            raise BookingError("A replacement requires available seats.", 422)
        service = (train, day, coach)
        fingerprint = hashlib.sha256(json.dumps([*service, passengers, preference, waitlist, replaces,
                                                 accept_alternatives]).encode()).hexdigest()
        if not self.is_seeded(day):
            self.seed(day)
        # Commit elapsed holds separately so rejected operations also retain recovery.
        self.recover()
        with self.transaction() as db:
            now = self.clock()
            self.sweep(db, now)
            prior = db.execute("SELECT * FROM requests WHERE owner=? AND request_key=?", (owner, key)).fetchone()
            if prior:
                if prior["fingerprint"] != fingerprint:
                    raise BookingError("This request key has already been used for another selection.")
                return self.view(db, prior["booking_id"])
            original = self.owned(db, owner, replaces) if replaces else None
            if original:
                if original["status"] != "CONFIRMED" or original["passengers"] != passengers:
                    raise BookingError("Only a confirmed ticket can be replaced for the same group.")
                if db.execute("SELECT 1 FROM bookings WHERE replaces=? AND status='HELD'", (original["id"],)).fetchone():
                    raise BookingError("A replacement is already held for this ticket.")
            available = self.free_seats(db, service, preference)
            count = db.execute(
                "SELECT COUNT(*) FROM bookings WHERE train=? AND day=? AND coach=? AND status='WAITLISTED'",
                service,
            ).fetchone()[0]
            if waitlist:
                if not count and len(available) >= passengers:
                    raise BookingError("Seats are available. Refresh and reserve them directly.")
                if count >= WAITLIST_LIMIT:
                    raise BookingError("The waitlist is full. Try another departure or class.")
                status, expires = "WAITLISTED", None
            else:
                if count or len(available) < passengers:
                    raise BookingError("These seats are no longer available. Refresh or join the waitlist.")
                if preference and not accept_alternatives and any(
                    seat["berth"] != preference for seat in available[:passengers]
                ):
                    raise BookingError("The preferred berths are unavailable. Review the proposed alternatives first.")
                status, expires = "HELD", now + HOLD_SECONDS
            booking_id = self.create_booking(
                db, owner, service, passengers, preference, status, expires, now, available,
                original["id"] if original else None,
            )
            db.execute("INSERT INTO requests VALUES (?,?,?,?)", (owner, key, fingerprint, booking_id))
            return self.view(db, booking_id)

    def create_booking(self, db, owner, service, passengers, preference, status, expires, now,
                       available, replaces=None):
        train, _, coach = service
        booking_id = db.execute(
            """INSERT INTO bookings(pnr,owner,train,day,coach,passengers,preference,fare,status,expires,created,replaces)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            ("BW" + uuid4().hex[:12].upper(), owner, *service, passengers, preference,
             passengers * TRAINS[train][-1][coach][1], status, expires, now, replaces),
        ).lastrowid
        if status != "WAITLISTED":
            self.assign(db, service, available[:passengers], booking_id)
        self.event(db, booking_id, status, now)
        return booking_id

    def confirm(self, owner, pnr):
        self.recover()
        with self.transaction() as db:
            now = self.clock()
            booking = self.owned(db, owner, pnr)
            status = booking["status"]
            if status == "HELD" and booking["expires"] <= now:
                self.release(db, booking, "EXPIRED", now)
            elif status == "HELD":
                if booking["replaces"]:
                    original = db.execute("SELECT * FROM bookings WHERE id=?", (booking["replaces"],)).fetchone()
                    if original["status"] != "CONFIRMED":
                        raise BookingError("The original ticket has changed. Review your tickets.")
                    self.release(db, original, "REBOOKED", now)
                db.execute("UPDATE bookings SET status='CONFIRMED',expires=NULL WHERE id=?", (booking["id"],))
                self.event(db, booking["id"], "CONFIRMED", now)
            elif status not in ("CONFIRMED", "EXPIRED"):
                raise BookingError("This ticket can no longer be confirmed.")
            return self.view(db, booking["id"])

    def cancel(self, owner, pnr):
        self.recover()
        with self.transaction() as db:
            now = self.clock()
            booking = self.owned(db, owner, pnr)
            if booking["status"] in ("HELD", "CONFIRMED", "WAITLISTED"):
                replacement = db.execute(
                    "SELECT * FROM bookings WHERE replaces=? AND status='HELD'", (booking["id"],)
                ).fetchone()
                if replacement:
                    self.release(db, replacement, "CANCELLED", now)
                self.release(db, booking, "CANCELLED", now)
            return self.view(db, booking["id"])

    def is_seeded(self, day):
        with self.connection() as db:
            return db.execute("SELECT 1 FROM departures WHERE day=? LIMIT 1", (day,)).fetchone() is not None

    def tickets(self, owner):
        self.recover()
        with self.connection() as db:
            db.execute("BEGIN")
            ids = db.execute("SELECT id FROM bookings WHERE owner=? ORDER BY id DESC", (owner,)).fetchall()
            return [self.view(db, row["id"]) for row in ids]

    def search(self, day, origin=None, destination=None, passengers=1, preference=None):
        if not self.is_seeded(day):
            self.seed(day)
        self.recover()
        options = []
        with self.connection() as db:
            db.execute("BEGIN")
            for train, (name, start, end, leaves, arrives, next_day, classes) in TRAINS.items():
                if (origin and origin != start) or (destination and destination != end):
                    continue
                coaches = []
                for coach, (capacity, fare) in classes.items():
                    service = (train, day, coach)
                    free = self.free_seats(db, service, preference)
                    queue = db.execute(
                        "SELECT COUNT(*) FROM bookings WHERE train=? AND day=? AND coach=? AND status='WAITLISTED'",
                        service,
                    ).fetchone()[0]
                    supported = not preference or preference in BERTHS[coach]
                    seat_map = db.execute(
                        """SELECT s.number,s.berth,COALESCE(b.status,'AVAILABLE') AS status
                           FROM seats s LEFT JOIN bookings b ON b.id=s.booking_id
                           WHERE s.train=? AND s.day=? AND s.coach=? ORDER BY s.number""", service
                    ).fetchall()
                    coaches.append(dict(code=coach, name=CLASSES[coach], capacity=capacity, fare=fare,
                                        available=len(free), waitlist=queue,
                                        bookable=len(free) >= passengers and not queue,
                                        seat_map=[dict(seat) for seat in seat_map],
                                        preview_seats=[dict(seat) for seat in free[:passengers]],
                                        preference_met=supported and (not preference or
                                            sum(seat["berth"] == preference for seat in free) >= passengers)))
                options.append(dict(train=train, name=name, origin=start, destination=end,
                                    origin_name=STATIONS[start], destination_name=STATIONS[end],
                                    departure=leaves, arrival=arrives, next_day=bool(next_day), classes=coaches))
        return options

    def audit(self, day):
        with self.connection() as db:
            return dict(db.execute(
                """SELECT COUNT(*) AS capacity, COALESCE(SUM(booking_id IS NULL),0) AS available,
                      COALESCE(SUM(status='HELD'),0) AS held, COALESCE(SUM(status='CONFIRMED'),0) AS confirmed,
                      COALESCE(SUM(booking_id IS NOT NULL AND (bookings.id IS NULL OR
                          status NOT IN ('HELD','CONFIRMED') OR bookings.train<>seats.train
                          OR bookings.day<>seats.day OR bookings.coach<>seats.coach)),0) AS invalid_assignments
                   FROM seats LEFT JOIN bookings ON bookings.id=seats.booking_id WHERE seats.day=?""", (day,)
            ).fetchone()) | {"invalid_group_sizes": db.execute(
                """SELECT COUNT(*) FROM bookings b WHERE b.day=? AND b.status IN ('HELD','CONFIRMED')
                   AND passengers<>(SELECT COUNT(*) FROM seats s WHERE s.booking_id=b.id)""", (day,)
            ).fetchone()[0], "double_bookings": db.execute(
                """SELECT COUNT(*) FROM (SELECT train,day,coach,number FROM seats WHERE day=?
                   AND booking_id IS NOT NULL GROUP BY train,day,coach,number HAVING COUNT(*)>1)""", (day,)
            ).fetchone()[0]}
