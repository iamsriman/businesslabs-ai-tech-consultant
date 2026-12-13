"""Durable human review queue; only approved answers have embeddings."""
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import numpy as np

DB = Path("expert_reviews.sqlite3")


def connect():
    db = sqlite3.connect(DB, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("""CREATE TABLE IF NOT EXISTS tickets (
      id INTEGER PRIMARY KEY, question TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
      answer TEXT, source_title TEXT, source_url TEXT, reviewer TEXT,
      created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, approved_at TEXT, vector BLOB)""")
    return db


def create(question):
    with closing(connect()) as db, db:
        db.execute("INSERT INTO tickets(question) VALUES (?)", (question,))
        return db.execute("SELECT last_insert_rowid()").fetchone()[0]


def listing():
    with closing(connect()) as db:
        return [dict(r) for r in db.execute("SELECT id,question,status,answer,source_title,source_url,reviewer,created_at,approved_at FROM tickets ORDER BY id DESC")]


def draft(ticket_id, answer, title, url, reviewer):
    with closing(connect()) as db, db:
        cur = db.execute("UPDATE tickets SET answer=?,source_title=?,source_url=?,reviewer=? WHERE id=? AND status='pending'", (answer, title, url, reviewer, ticket_id))
        return cur.rowcount == 1


def approve(ticket_id):
    from knowledge import embedding_model
    with closing(connect()) as db:
        row = db.execute("SELECT * FROM tickets WHERE id=? AND status='pending'", (ticket_id,)).fetchone()
        if not row or not all(row[k] for k in ('answer', 'source_title', 'source_url', 'reviewer')):
            return False
        vector = embedding_model().encode([row['question'] + ' ' + row['answer']], normalize_embeddings=True, show_progress_bar=False)[0]
        with db:
            cur = db.execute("UPDATE tickets SET status='approved',approved_at=CURRENT_TIMESTAMP,vector=? WHERE id=? AND status='pending' AND answer=? AND source_title=? AND source_url=? AND reviewer=?", (np.asarray(vector, dtype=np.float32).tobytes(), ticket_id, row['answer'], row['source_title'], row['source_url'], row['reviewer']))
            return cur.rowcount == 1


def approved():
    if not DB.exists():
        return []
    with closing(connect()) as db:
        return [dict(r) for r in db.execute("SELECT * FROM tickets WHERE status='approved' AND vector IS NOT NULL")]
