"""Run one bounded article-only batch from the existing checkpoint."""
import json
from contextlib import closing

from bulk_pipeline import MANIFEST, connect, crawl_batch


def main():
    manifest = set(json.loads(MANIFEST.read_text(encoding="utf-8"))["articles"])
    with closing(connect()) as db:
        selected = db.execute("SELECT url,attempts FROM jobs WHERE status IN ('pending','failed') ORDER BY CASE status WHEN 'pending' THEN 0 ELSE 1 END,url LIMIT 10").fetchall()
        if not selected:
            print("No pending or failed checkpoint URLs; no requests made.")
            return
        if any(row["url"] not in manifest for row in selected):
            raise ValueError("Checkpoint includes URLs outside the existing manifest; no requests made")
        before = {row["url"]: row["attempts"] for row in selected}
        _, stopped = crawl_batch(db, limit=10)
        attempted, succeeded, failed, images = 0, 0, 0, set()
        for url, previous_attempts in before.items():
            job = db.execute("SELECT status,attempts FROM jobs WHERE url=?", (url,)).fetchone()
            if job["attempts"] == previous_attempts:
                continue
            attempted += 1
            if job["status"] == "done":
                succeeded += 1
                record = db.execute("SELECT record FROM articles WHERE url=?", (url,)).fetchone()
                for image in json.loads(record["record"]).get("screenshots", []):
                    if image.get("url"):
                        images.add(image["url"])
            else:
                failed += 1
        remaining = db.execute("SELECT COUNT(*) FROM jobs WHERE status != 'done'").fetchone()[0]
        print(f"Attempted: {attempted}; succeeded: {succeeded}; failed or stopped: {failed}; remaining: {remaining}.")
        print(f"Unique instructional screenshot URLs in successful trial articles: {len(images)}.")
        print(f"Quota stop: {stopped}. Checkpoint committed to crawl_state.sqlite3.")


if __name__ == "__main__":
    main()
