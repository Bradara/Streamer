# -*- coding: utf-8 -*-
"""Reading progress stored in SQLite. Pure Python (db path passed in)."""
import sqlite3
import threading
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS books (
    path     TEXT PRIMARY KEY,
    title    TEXT,
    position INTEGER NOT NULL DEFAULT 0,   -- char offset (text books) or page index (comics)
    percent  REAL    NOT NULL DEFAULT 0,
    updated  INTEGER NOT NULL DEFAULT 0
)
"""


class Progress(object):
    def __init__(self, db_path):
        # the reader saves progress from the UI thread and from the read-aloud thread
        self.conn = sqlite3.connect(db_path, check_same_thread=False)
        self.lock = threading.Lock()
        self.conn.execute(SCHEMA)
        self.conn.commit()

    def get(self, path):
        row = self.conn.execute(
            "SELECT position, percent FROM books WHERE path=?", (path,)).fetchone()
        return (row[0], row[1]) if row else (0, 0.0)

    def save(self, path, title, position, percent):
        with self.lock:
            self._save(path, title, position, percent)

    def _save(self, path, title, position, percent):
        self.conn.execute(
            "INSERT INTO books(path, title, position, percent, updated) VALUES(?,?,?,?,?) "
            "ON CONFLICT(path) DO UPDATE SET title=excluded.title, position=excluded.position, "
            "percent=excluded.percent, updated=excluded.updated",
            (path, title, int(position), float(percent), int(time.time())))
        self.conn.commit()

    def all(self):
        """{path: (title, percent, updated)}"""
        rows = self.conn.execute("SELECT path, title, percent, updated FROM books")
        return {r[0]: (r[1], r[2], r[3]) for r in rows}

    def last(self):
        row = self.conn.execute(
            "SELECT path, title, percent FROM books ORDER BY updated DESC LIMIT 1").fetchone()
        return row

    def delete(self, path):
        self.conn.execute("DELETE FROM books WHERE path=?", (path,))
        self.conn.commit()

    def close(self):
        self.conn.close()
