"""Resumable, deliberately sequential crawl, caption, and refresh commands."""
import argparse
import hashlib
import json
import sqlite3
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError

from article_extractor import extract_article, fetch
from caption_screenshot import caption_image, download, settings
from discover_sitemap import discover

STATE = Path("crawl_state.sqlite3")
MANIFEST = Path("sitemap_manifest.json")
BATCH = 10
PAUSE = 1.0
MAX_ATTEMPTS = 3


def connect(path=STATE):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.executescript("""
    CREATE TABLE IF NOT EXISTS articles (url TEXT PRIMARY KEY, content_hash TEXT, record TEXT, lastmod TEXT, deleted INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS jobs (url TEXT PRIMARY KEY, lastmod TEXT, status TEXT NOT NULL, attempts INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS captions (article_url TEXT, image_url TEXT, image_hash TEXT, provider TEXT, model TEXT, record TEXT, PRIMARY KEY(article_url,image_url,image_hash,provider,model));
    CREATE TABLE IF NOT EXISTS image_jobs (article_url TEXT, image_url TEXT, status TEXT NOT NULL, PRIMARY KEY(article_url,image_url));
    CREATE TABLE IF NOT EXISTS image_hashes (article_url TEXT, image_url TEXT, image_hash TEXT, PRIMARY KEY(article_url,image_url));
    CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, kind TEXT, url TEXT, detail TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
    """)
    return db


def event(db, kind, url, detail=""):
    db.execute("INSERT INTO events(kind,url,detail) VALUES (?,?,?)", (kind, url, detail))
    db.commit()


def seed(db):
    if db.execute("SELECT value FROM meta WHERE key='seeded'").fetchone():
        return
    records = json.loads(Path("brilliant_directories_articles.json").read_text(encoding="utf-8"))
    for record in records:
        body = json.dumps(record, ensure_ascii=False, sort_keys=True)
        db.execute("INSERT OR IGNORE INTO articles(url,content_hash,record) VALUES (?,?,?)", (record["source_url"], hashlib.sha256(body.encode()).hexdigest(), body))
    db.execute("INSERT INTO meta VALUES ('seeded','1')")
    db.commit()


def plan():
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    articles = json.loads(Path("brilliant_directories_articles.json").read_text(encoding="utf-8"))
    known = sum(len(a.get("screenshots", [])) for a in articles)
    print(f"Manifest: {len(set(manifest['articles']))} unique article URLs; sample: {len(articles)} articles, {known} image references.")
    print("Total image count and token cost are unknown until pages are fetched; no reliable upper bound can be inferred from the sample.")
    estimated_images = round(known / len(articles) * len(set(manifest['articles'])))
    print(f"Illustration only: {known / len(articles):.2f} images/article in the sample, approximately {estimated_images} images if representative.")
    print(f"Illustrative allowance at 1,000 input + 400 output tokens/image: {estimated_images * 1000:,} input + {estimated_images * 400:,} output tokens; not a provider quote or upper bound.")
    print("Budget formula: images × (provider image input tokens + prompt tokens + caption output tokens); provider-specific image token usage varies. Set account limits before running.")
    print("Resume articles: python bulk_pipeline.py crawl --go --all")
    print("Resume captions: python bulk_pipeline.py captions --go --all")


def start_snapshot(db, manifest):
    urls = sorted(set(manifest.get("articles", [])))
    previous = db.execute("SELECT COUNT(*) FROM articles WHERE deleted=0").fetchone()[0]
    # Large drops can reflect an incomplete but syntactically valid sitemap.
    if manifest.get("failed_sitemaps") or not urls or (previous >= 10 and len(urls) < previous * 0.9):
        event(db, "discovery_failure", "sitemap", "failed, empty, or suspiciously incomplete snapshot; no deletions")
        return False
    db.execute("DELETE FROM jobs")
    db.executemany("INSERT INTO jobs(url,lastmod,status) VALUES (?,?,'pending')", [(u, manifest.get("article_lastmod", {}).get(u)) for u in urls])
    db.execute("INSERT OR REPLACE INTO meta VALUES ('snapshot_complete','1')")
    db.commit()
    return True


def crawl_batch(db, limit=BATCH, sleep=time.sleep):
    jobs = db.execute("SELECT * FROM jobs WHERE status IN ('pending','failed') ORDER BY CASE status WHEN 'pending' THEN 0 ELSE 1 END,url LIMIT ?", (limit,)).fetchall()
    quota = False
    for job in jobs:
        url = job["url"]
        for attempt in range(MAX_ATTEMPTS):
            db.execute("UPDATE jobs SET attempts=attempts+1 WHERE url=?", (url,)); db.commit()
            try:
                raw = fetch(url)
                record = extract_article(raw, url)
                body = json.dumps(record, ensure_ascii=False, sort_keys=True)
                digest = hashlib.sha256(body.encode()).hexdigest()
                previous = db.execute("SELECT content_hash FROM articles WHERE url=?", (url,)).fetchone()
                db.execute("INSERT OR REPLACE INTO articles(url,content_hash,record,lastmod,deleted) VALUES (?,?,?,?,0)", (url, digest, body, job["lastmod"]))
                for image in record.get("screenshots", []):
                    if image.get("url"):
                        db.execute("INSERT OR IGNORE INTO image_jobs VALUES (?,?,'pending')", (url, image["url"]))
                db.execute("UPDATE jobs SET status='done' WHERE url=?", (url,))
                db.commit()
                event(db, "new" if not previous else "unchanged" if previous[0] == digest else "edited", url)
                break
            except (HTTPError, URLError, TimeoutError, ValueError, OSError) as error:
                code = error.code if isinstance(error, HTTPError) else None
                if code in (402, 403, 429):
                    event(db, "quota_skip", url, f"HTTP {code}; stopped")
                    quota = True
                    break
                if attempt + 1 < MAX_ATTEMPTS:
                    event(db, "retry", url, f"article attempt {attempt + 1}")
                    sleep(2 ** attempt)
                else:
                    db.execute("UPDATE jobs SET status='failed' WHERE url=?", (url,)); db.commit()
                    event(db, "fetch_failure", url, f"HTTP {code}" if code else type(error).__name__)
        if quota:
            break
        sleep(PAUSE)
    return len(jobs), quota


def confirm_deletions(db, sleep=time.sleep):
    if not db.execute("SELECT 1 FROM meta WHERE key='snapshot_complete' AND value='1'").fetchone():
        return
    if db.execute("SELECT 1 FROM jobs WHERE status != 'done' LIMIT 1").fetchone():
        return
    missing = db.execute("SELECT url FROM articles WHERE deleted=0 AND url NOT IN (SELECT url FROM jobs)").fetchall()
    for row in missing:
        try:
            fetch(row["url"])
            event(db, "deletion_unconfirmed", row["url"], "still reachable")
        except HTTPError as error:
            if error.code in (404, 410):
                db.execute("UPDATE articles SET deleted=1 WHERE url=?", (row["url"],)); db.commit()
                event(db, "removed", row["url"], f"HTTP {error.code}")
            else:
                event(db, "deletion_unconfirmed", row["url"], f"HTTP {error.code}")
                if error.code in (402, 403, 429):
                    event(db, "quota_skip", row["url"], f"HTTP {error.code}; stopped")
                    break
        except (URLError, TimeoutError, OSError) as error:
            event(db, "deletion_unconfirmed", row["url"], type(error).__name__)
        sleep(PAUSE)


def caption_batch(db, limit=BATCH, sleep=time.sleep):
    provider, model, key = settings()
    if provider == "mock":
        event(db, "quota_skip", "captions", "No configured vision key; stopped")
        return 0, True
    done = 0
    for row in db.execute("SELECT url,record FROM articles WHERE deleted=0 AND record IS NOT NULL ORDER BY url").fetchall():
        article = json.loads(row["record"])
        for image in article.get("screenshots", []):
            url = image.get("url")
            if not url:
                event(db, "missing_image", row["url"], "No image URL")
                continue
            job = db.execute("SELECT status FROM image_jobs WHERE article_url=? AND image_url=?", (row["url"], url)).fetchone()
            if not job:
                db.execute("INSERT INTO image_jobs VALUES (?,?,'pending')", (row["url"], url)); db.commit()
            elif job[0] != "pending":
                if job[0] == "done" and not db.execute("SELECT 1 FROM captions WHERE article_url=? AND image_url=? AND provider=? AND model=?", (row["url"], url, provider, model)).fetchone():
                    db.execute("UPDATE image_jobs SET status='pending' WHERE article_url=? AND image_url=?", (row["url"], url)); db.commit()
                else:
                    continue
            if done >= limit:
                return done, False
            for attempt in range(MAX_ATTEMPTS):
                try:
                    data, mime = download(url)
                    digest = hashlib.sha256(data).hexdigest()
                    db.execute("INSERT OR REPLACE INTO image_hashes VALUES (?,?,?)", (row["url"], url, digest)); db.commit()
                    cached = db.execute("SELECT 1 FROM captions WHERE article_url=? AND image_url=? AND image_hash=? AND provider=? AND model=?", (row["url"], url, digest, provider, model)).fetchone()
                    if cached:
                        db.execute("UPDATE image_jobs SET status='done' WHERE article_url=? AND image_url=?", (row["url"], url)); db.commit()
                        break
                    db.execute("DELETE FROM captions WHERE article_url=? AND image_url=? AND image_hash != ?", (row["url"], url, digest)); db.commit()
                    text = caption_image(data, mime, provider, model, key)
                    if not text:
                        raise ValueError("Empty caption")
                    record = {"article_url": row["url"], "section": image.get("section_heading"), "image_url": url, "image_sha256": digest, "provider": provider, "model_id": model, "caption": text, "is_mock": False}
                    db.execute("INSERT OR REPLACE INTO captions VALUES (?,?,?,?,?,?)", (row["url"], url, digest, provider, model, json.dumps(record, ensure_ascii=False))); db.commit()
                    db.execute("UPDATE image_jobs SET status='done' WHERE article_url=? AND image_url=?", (row["url"], url)); db.commit()
                    break
                except (HTTPError, URLError, TimeoutError, ValueError, OSError, KeyError) as error:
                    code = error.code if isinstance(error, HTTPError) else None
                    if code in (402, 403, 429):
                        event(db, "quota_skip", url, f"HTTP {code}; stopped")
                        return done, True
                    if code in (404, 410):
                        event(db, "missing_image", url, f"HTTP {code}")
                        db.execute("UPDATE image_jobs SET status='failed' WHERE article_url=? AND image_url=?", (row["url"], url)); db.commit()
                        break
                    if attempt + 1 < MAX_ATTEMPTS:
                        event(db, "retry", url, f"image attempt {attempt + 1}"); sleep(2 ** attempt)
                    else:
                        event(db, "image_failure", url, f"HTTP {code}" if code else type(error).__name__)
                        db.execute("UPDATE image_jobs SET status='failed' WHERE article_url=? AND image_url=?", (row["url"], url)); db.commit()
            done += 1
            sleep(PAUSE)
    return done, False


def sync_index(db):
    from knowledge import build
    articles = [json.loads(r[0]) for r in db.execute("SELECT record FROM articles WHERE deleted=0 AND record IS NOT NULL")]
    captions = [json.loads(r[0]) for r in db.execute("SELECT record FROM captions")]
    hashes = {(r[0], r[1]): r[2] for r in db.execute("SELECT article_url,image_url,image_hash FROM image_hashes")}
    if articles:
        build(articles, captions, hashes)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["plan", "crawl", "captions", "refresh", "report"])
    parser.add_argument("--go", action="store_true")
    parser.add_argument("--all", action="store_true", help="Continue sequential batches until finished or stopped")
    args = parser.parse_args()
    if args.command == "plan":
        plan(); return 0
    if args.command in ("crawl", "captions", "refresh") and not args.go:
        print("Live processing requires --go after reviewing the plan."); return 2
    with connect() as db:
        seed(db)
        if args.command == "report":
            for kind, count in db.execute("SELECT kind,COUNT(*) FROM events GROUP BY kind ORDER BY kind"):
                print(kind, count)
            for row in db.execute("SELECT url,status,attempts FROM jobs WHERE status != 'done' ORDER BY url"):
                print(dict(row))
            for row in db.execute("SELECT article_url,image_url,status FROM image_jobs WHERE status != 'done' ORDER BY article_url,image_url"):
                print(dict(row))
            for row in db.execute("SELECT kind,url,detail FROM events WHERE kind IN ('fetch_failure','image_failure','missing_image','quota_skip','discovery_failure','deletion_unconfirmed') ORDER BY id"):
                print(dict(row))
            return 0
        active = db.execute("SELECT 1 FROM meta WHERE key='snapshot_complete' AND value='1'").fetchone()
        if (args.command == "refresh" and not active) or (args.command == "crawl" and not db.execute("SELECT 1 FROM jobs LIMIT 1").fetchone()):
            snapshot = discover() if args.command == "refresh" else json.loads(MANIFEST.read_text(encoding="utf-8"))
            if not start_snapshot(db, snapshot):
                print("Discovery incomplete; existing index retained, no deletions."); return 1
            if args.command == "refresh":
                db.execute("UPDATE image_jobs SET status='pending'"); db.commit()
        if args.command in ("crawl", "refresh"):
            while True:
                count, quota = crawl_batch(db)
                sync_index(db)
                remaining = db.execute("SELECT COUNT(*) FROM jobs WHERE status='pending'").fetchone()[0]
                print(f"Batch examined {count}; pending {remaining}; quota stop {quota}.")
                if quota or not args.all or not remaining:
                    break
            if not quota:
                confirm_deletions(db)
                complete = not db.execute("SELECT 1 FROM jobs WHERE status != 'done' LIMIT 1").fetchone()
                if complete:
                    db.execute("UPDATE meta SET value='finished' WHERE key='snapshot_complete'"); db.commit()
                sync_index(db)
                if complete and args.command == "refresh":
                    db.execute("UPDATE image_jobs SET status='pending' WHERE status='failed'"); db.commit()
                    while True:
                        count, quota = caption_batch(db)
                        sync_index(db)
                        print(f"Caption batch processed {count}; quota stop {quota}.")
                        if quota or not args.all or count < BATCH:
                            break
            return int(quota or db.execute("SELECT 1 FROM jobs WHERE status != 'done' LIMIT 1").fetchone() is not None or (args.command == "refresh" and db.execute("SELECT 1 FROM image_jobs WHERE status != 'done' LIMIT 1").fetchone() is not None))
        db.execute("UPDATE image_jobs SET status='pending' WHERE status='failed'"); db.commit()
        while True:
            count, quota = caption_batch(db)
            sync_index(db)
            print(f"Caption batch processed {count}; quota stop {quota}.")
            if quota or not args.all or count < BATCH:
                break
        return int(quota or db.execute("SELECT 1 FROM image_jobs WHERE status != 'done' LIMIT 1").fetchone() is not None)


if __name__ == "__main__":
    sys.exit(main())
