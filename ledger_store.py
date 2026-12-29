#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SQLite storage for the local LedgerTalk agent.

One database holds every hirer's ledger (keyed by the verified sender
address) plus the replies already sent for each (sender, msg_id), so a
redelivered chat message is answered with the original reply instead of
being recorded twice. Entries and the reply are written in one transaction.
"""

import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner TEXT NOT NULL,
    date TEXT NOT NULL,
    type TEXT NOT NULL,
    amount TEXT NOT NULL,
    category TEXT NOT NULL,
    note TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS entries_owner ON entries(owner);
CREATE TABLE IF NOT EXISTS processed (
    owner TEXT NOT NULL,
    msg_id TEXT NOT NULL,
    reply TEXT NOT NULL,
    created REAL NOT NULL,
    PRIMARY KEY (owner, msg_id)
);
"""

PROCESSED_TTL_SECONDS = 7 * 24 * 3600


class LedgerStore:
    def __init__(self, path):
        self.path = str(path)
        self._lock = threading.Lock()
        if self.path != ":memory:":
            parent = Path(self.path).parent
            parent.mkdir(parents=True, exist_ok=True)
            if not Path(self.path).exists():
                fd = os.open(self.path, os.O_WRONLY | os.O_CREAT, 0o600)
                os.close(fd)
        self._conn = sqlite3.connect(self.path, check_same_thread=False, timeout=30)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.executescript(SCHEMA)
        self._conn.commit()

    @contextmanager
    def _tx(self):
        with self._lock:
            try:
                self._conn.execute("BEGIN IMMEDIATE")
                yield self._conn
                self._conn.commit()
            except BaseException:
                self._conn.rollback()
                raise

    def load_entries(self, owner):
        with self._lock:
            rows = self._conn.execute(
                "SELECT date, type, amount, category, note FROM entries WHERE owner = ? ORDER BY id",
                (owner,),
            ).fetchall()
        return [
            {"date": r[0], "type": r[1], "amount": r[2], "category": r[3], "note": r[4]}
            for r in rows
        ]

    def append(self, owner, entries, msg_id=None, reply=None):
        with self._tx() as conn:
            conn.executemany(
                "INSERT INTO entries(owner, date, type, amount, category, note) VALUES (?, ?, ?, ?, ?, ?)",
                [
                    (owner, e["date"], e["type"], str(e["amount"]), e["category"], e["note"])
                    for e in entries
                ],
            )
            if msg_id is not None:
                conn.execute(
                    "INSERT OR REPLACE INTO processed(owner, msg_id, reply, created) VALUES (?, ?, ?, ?)",
                    (owner, str(msg_id), reply or "", time.time()),
                )

    def previous_reply(self, owner, msg_id):
        with self._lock:
            row = self._conn.execute(
                "SELECT reply FROM processed WHERE owner = ? AND msg_id = ?",
                (owner, str(msg_id)),
            ).fetchone()
        return None if row is None else row[0]

    def remember_reply(self, owner, msg_id, reply):
        with self._tx() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO processed(owner, msg_id, reply, created) VALUES (?, ?, ?, ?)",
                (owner, str(msg_id), reply or "", time.time()),
            )
            conn.execute(
                "DELETE FROM processed WHERE created < ?",
                (time.time() - PROCESSED_TTL_SECONDS,),
            )

    def close(self):
        self._conn.close()
