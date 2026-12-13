"""Rebuild retrieval from completed saved manifest articles, without fetching."""
import json
import sqlite3
from contextlib import closing

from knowledge import build


def main():
    with closing(sqlite3.connect('file:crawl_state.sqlite3?mode=ro', uri=True)) as db:
        articles = [json.loads(row[0]) for row in db.execute("SELECT a.record FROM jobs j JOIN articles a ON a.url=j.url WHERE j.status='done' AND a.deleted=0 AND a.record IS NOT NULL")]
        captions = [json.loads(row[0]) for row in db.execute("SELECT record FROM captions")]
        hashes = {(row[0], row[1]): row[2] for row in db.execute("SELECT article_url,image_url,image_hash FROM image_hashes")}
        completed = db.execute("SELECT COUNT(*) FROM jobs WHERE status='done'").fetchone()[0]
        if len(articles) != completed:
            raise RuntimeError("A completed article record is missing; index not rebuilt")
    print(f"Rebuilding from {len(articles)} completed article records.", flush=True)
    build(articles, captions, hashes)
    with closing(sqlite3.connect('file:knowledge_index.sqlite3?mode=ro', uri=True)) as db:
        counts = db.execute("SELECT COUNT(DISTINCT json_extract(document,'$.url')), COUNT(*) FROM passages WHERE json_extract(document,'$.kind')='article'").fetchone()
        print(f"Indexed article URLs: {counts[0]}; article passages: {counts[1]}.", flush=True)


if __name__ == '__main__':
    main()
