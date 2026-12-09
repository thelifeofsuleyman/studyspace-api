import json
import sqlite3
from contextlib import closing
from pathlib import Path

from .models import BookingRequest, RoomFilters, utc_text

BUSY_TIMEOUT_SECONDS = 2.0

SCHEMA = """
CREATE TABLE IF NOT EXISTS rooms (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    building TEXT NOT NULL,
    capacity INTEGER NOT NULL CHECK (capacity > 0)
);
CREATE TABLE IF NOT EXISTS bookings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    room_id INTEGER NOT NULL REFERENCES rooms(id),
    owner TEXT NOT NULL,
    start_at TEXT NOT NULL,
    end_at TEXT NOT NULL,
    CHECK (start_at < end_at)
);
CREATE INDEX IF NOT EXISTS bookings_by_room_time ON bookings(room_id, start_at, end_at);
CREATE INDEX IF NOT EXISTS bookings_by_owner ON bookings(owner, start_at, id);
"""

OVERLAP = "bookings.start_at < :end_at AND bookings.end_at > :start_at"


class RoomNotFound(Exception):
    pass


class SlotTaken(Exception):
    pass


class Storage:
    def __init__(self, path: Path):
        self.path = path

    def connect(self):
        connection = sqlite3.connect(self.path, timeout=BUSY_TIMEOUT_SECONDS)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return closing(connection)

    def initialize(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        rooms = json.loads(Path(__file__).with_name("rooms.json").read_text(encoding="utf-8"))
        with self.connect() as db, db:
            db.executescript(SCHEMA)
            db.executemany(
                """
                INSERT INTO rooms (id, name, building, capacity)
                VALUES (:id, :name, :building, :capacity)
                ON CONFLICT(id) DO NOTHING
                """,
                rooms,
            )

    def check_health(self):
        with self.connect() as db:
            db.execute("SELECT id FROM bookings LIMIT 1").fetchone()

    def rooms(self, filters: RoomFilters):
        query = "SELECT id, name, building, capacity FROM rooms WHERE capacity >= :capacity"
        params = {"capacity": filters.min_capacity or 1}
        if filters.start_at is not None and filters.end_at is not None:
            query += f"""
                AND NOT EXISTS (
                    SELECT 1 FROM bookings WHERE bookings.room_id = rooms.id AND {OVERLAP}
                )
            """
            params.update(start_at=utc_text(filters.start_at), end_at=utc_text(filters.end_at))
        with self.connect() as db:
            return [dict(row) for row in db.execute(query + " ORDER BY id", params)]

    def bookings(self, owner: str):
        with self.connect() as db:
            rows = db.execute(
                """
                SELECT id, room_id, start_at, end_at FROM bookings
                WHERE owner = ? ORDER BY start_at, id
                """,
                (owner,),
            )
            return [dict(row) for row in rows]

    def reserve(self, owner: str, booking: BookingRequest):
        params = {
            "room_id": booking.room_id,
            "start_at": utc_text(booking.start_at),
            "end_at": utc_text(booking.end_at),
        }
        with self.connect() as db, db:
            # Acquire the database write lock before checking the slot.
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM rooms WHERE id = :room_id", params).fetchone() is None:
                raise RoomNotFound
            if db.execute(
                f"SELECT 1 FROM bookings WHERE room_id = :room_id AND {OVERLAP} LIMIT 1", params
            ).fetchone():
                raise SlotTaken
            cursor = db.execute(
                """
                INSERT INTO bookings (owner, room_id, start_at, end_at)
                VALUES (:owner, :room_id, :start_at, :end_at)
                """,
                {**params, "owner": owner},
            )
            return {"id": cursor.lastrowid, **params}

    def cancel(self, owner: str, booking_id: int):
        with self.connect() as db, db:
            cursor = db.execute(
                "DELETE FROM bookings WHERE id = ? AND owner = ?", (booking_id, owner)
            )
            return cursor.rowcount == 1
