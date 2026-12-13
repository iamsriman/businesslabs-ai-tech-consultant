"""Resume only article fetches from the existing manifest checkpoint."""
import json
from contextlib import closing

from bulk_pipeline import MANIFEST, connect, crawl_batch
from pathlib import Path


def mark_unavailable(db, url):
    """Preserve the missing-URL report and exclude stale article passages."""
    index_exists = Path("knowledge_index.sqlite3").exists()
    if index_exists:
        db.execute("ATTACH DATABASE ? AS retrieval", ("knowledge_index.sqlite3",))
    try:
        with db:
            db.execute("UPDATE jobs SET status='unavailable' WHERE url=? AND status='failed'", (url,))
            db.execute("UPDATE articles SET deleted=1 WHERE url=?", (url,))
            if index_exists:
                db.execute("DELETE FROM retrieval.passages WHERE json_extract(document, '$.url')=? AND json_extract(document, '$.kind') != 'expert_answer'", (url,))
            db.execute("INSERT INTO events(kind,url,detail) VALUES ('unavailable',?,'Confirmed HTTP 404 or 410')", (url,))
    finally:
        if index_exists:
            db.execute("DETACH DATABASE retrieval")


def report(db):
    counts = dict(db.execute("SELECT status, COUNT(*) FROM jobs GROUP BY status").fetchall())
    images = db.execute("SELECT COUNT(DISTINCT i.image_url) FROM image_jobs i JOIN jobs j ON j.url=i.article_url WHERE j.status='done'").fetchone()[0]
    print(f"Completed={counts.get('done', 0)} unavailable={counts.get('unavailable', 0)} failed={counts.get('failed', 0)} pending={counts.get('pending', 0)} unique_screenshot_urls={images}", flush=True)


def main():
    manifest = set(json.loads(MANIFEST.read_text(encoding="utf-8"))["articles"])
    with closing(connect()) as db:
        jobs = db.execute("SELECT url,status FROM jobs").fetchall()
        if not jobs or {r['url'] for r in jobs} != manifest:
            raise RuntimeError("Checkpoint does not match the existing manifest; no requests made")
        known = "https://support.brilliantdirectories.com/support/solutions/articles/12000030833-800-essential-business-categories"
        prior = db.execute("SELECT status FROM jobs WHERE url=?", (known,)).fetchone()
        evidence = db.execute("SELECT detail FROM events WHERE url=? AND kind='fetch_failure' ORDER BY id DESC LIMIT 1", (known,)).fetchone()
        if prior and prior['status'] == 'failed' and evidence and evidence['detail'] == 'HTTP 404':
            mark_unavailable(db, known)
        if db.execute("SELECT 1 FROM jobs WHERE status='failed' LIMIT 1").fetchone():
            print("Existing failed article requires review; stopping without requests.", flush=True)
            report(db)
            return 1
        while True:
            for _ in range(10):
                if not db.execute("SELECT 1 FROM jobs WHERE status='pending' LIMIT 1").fetchone():
                    print("All manifest articles completed.", flush=True)
                    report(db)
                    return 0
                _, stopped = crawl_batch(db, limit=1)
                failed = db.execute("SELECT url FROM jobs WHERE status='failed' LIMIT 1").fetchone()
                if failed:
                    failure = db.execute("SELECT detail FROM events WHERE url=? AND kind='fetch_failure' ORDER BY id DESC LIMIT 1", (failed['url'],)).fetchone()
                    if failure and failure['detail'] in ('HTTP 404', 'HTTP 410'):
                        mark_unavailable(db, failed['url'])
                        print(f"Unavailable: {failed['url']} ({failure['detail']})", flush=True)
                        failed = None
                if stopped or failed:
                    print("Stopped on rate limit/denial or repeated failure.", flush=True)
                    if failed:
                        print(f"Failed article: {failed['url']}", flush=True)
                    report(db)
                    return 1
            report(db)


if __name__ == '__main__':
    raise SystemExit(main())
