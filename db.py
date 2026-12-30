"""PostgreSQL holds business records. MongoDB holds flexible documents."""
import os
from datetime import datetime, timezone
from pathlib import Path

import mongomock
import psycopg
from pymongo import MongoClient

pg = mongo = None


def init():
    """Connect and reload the mock data."""
    global pg, mongo
    pg = psycopg.connect(os.getenv("DATABASE_URL",
                         "postgresql://postgres:postgres@localhost:5432/repair"), autocommit=True)
    pg.execute(Path(__file__).with_name("schema.sql").read_text())
    url = os.getenv("MONGO_URL", "mongodb://localhost:27017")
    client = mongomock.MongoClient() if url == "mock" else MongoClient(url)
    client.drop_database("repair")
    mongo = client["repair"]


def query(sql, *args):
    cur = pg.execute(sql, args)
    return cur.fetchall() if cur.description else []


def save(collection, doc):
    mongo[collection].insert_one({**doc, "at": datetime.now(timezone.utc)})


class SlotFull(Exception):
    pass


def book(slot, visit_id=None, waiting_id=None, state="confirmed"):
    """Book any free technician. The UNIQUE constraint makes this safe under concurrency."""
    with pg.transaction():  # if the new slot is full, the old booking is restored
        if visit_id:
            query("DELETE FROM schedule WHERE visit_id=%s", visit_id)
        for (tech,) in query("SELECT id FROM technicians ORDER BY id"):
            if query("""INSERT INTO schedule (technician_id, visit_date, slot, visit_id,
                        waiting_id, state) VALUES (%s, CURRENT_DATE + 1, %s, %s, %s, %s)
                        ON CONFLICT (technician_id, visit_date, slot) DO NOTHING RETURNING id""",
                     tech, slot, visit_id, waiting_id, state):
                return tech
        raise SlotFull(slot)


SCHEDULE_SQL = """
SELECT t.name, s.slot, c.name, s.state
FROM schedule s
JOIN technicians t ON t.id = s.technician_id
LEFT JOIN visits v ON v.id = s.visit_id
LEFT JOIN waiting_list w ON w.id = s.waiting_id
JOIN customers c ON c.id = COALESCE(v.customer_id, w.customer_id)
WHERE s.visit_date = CURRENT_DATE + 1
ORDER BY t.name, array_position(ARRAY['morning','noon','afternoon','evening'], s.slot)
"""
