"""The optional one-tap question shown once a payment is confirmed.

Only anonymous totals are kept: how many times each answer was chosen, per
day (UTC) and per purchase source. No payment, session, file, IP or exact
time is stored, so a total can never be traced back to a customer.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

ANSWERS = ("edited_photo", "product_photo", "ai_image", "other")


def create_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS survey_totals ("
        "  day TEXT NOT NULL,"
        "  src TEXT NOT NULL,"  # '' when the purchase source is unknown
        "  answer TEXT NOT NULL,"
        "  n INTEGER NOT NULL,"
        "  PRIMARY KEY (day, src, answer))"
    )


def add_answer(conn: sqlite3.Connection, *, day: str, src: str, answer: str) -> None:
    conn.execute(
        "INSERT INTO survey_totals (day, src, answer, n) VALUES (?, ?, ?, 1)"
        " ON CONFLICT (day, src, answer) DO UPDATE SET n = n + 1",
        (day, src, answer),
    )


def read_totals(db_path: str) -> list[tuple[str, str, int]]:
    """(src, answer, count) rows, all days together. Opens the DB read-only."""

    with closing(sqlite3.connect(f"{Path(db_path).resolve().as_uri()}?mode=ro", uri=True)) as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'survey_totals'").fetchone():
            return []
        return conn.execute(
            "SELECT src, answer, SUM(n) FROM survey_totals GROUP BY src, answer ORDER BY src, SUM(n) DESC, answer"
        ).fetchall()
