"""Plan safe refresh deltas from an explicitly completed baseline.

The interrupted jobs table is never treated as a baseline. A baseline is
written only after a refresh finishes successfully; otherwise planning stops
or returns a bounded conditional-revalidation plan.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import asdict, dataclass, field


@dataclass
class RefreshPlan:
    status: str
    reason: str
    additions: list[str]
    changed: list[str]
    removed: list[str]
    unchanged: list[str]
    conditional: list[str]
    metadata_reliable: bool
    validators: dict[str, dict] = field(default_factory=dict)

    def to_dict(self):
        result = asdict(self)
        result["queued"] = sorted(set(self.additions) | set(self.changed) | set(self.conditional))
        return result


def ensure_tables(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS refresh_baseline (
      id INTEGER PRIMARY KEY CHECK (id=1), manifest_hash TEXT NOT NULL,
      completed_at TEXT NOT NULL, article_count INTEGER NOT NULL, complete INTEGER NOT NULL
    );
    CREATE TABLE IF NOT EXISTS refresh_baseline_articles (
      url TEXT PRIMARY KEY, lastmod TEXT, content_hash TEXT,
      etag TEXT, last_modified TEXT
    );
    """)
    db.commit()


def manifest_hash(manifest):
    payload = {
        "articles": sorted(set(manifest.get("articles", []))),
        "article_lastmod": {k: manifest.get("article_lastmod", {}).get(k) for k in sorted(set(manifest.get("articles", [])))},
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def baseline_rows(db, create_tables=True):
    if create_tables:
        ensure_tables(db)
    try:
        row = db.execute("SELECT * FROM refresh_baseline WHERE id=1 AND complete=1").fetchone()
    except sqlite3.OperationalError:
        return None, {}
    if not row:
        return None, {}
    rows = {r[0]: {"lastmod": r[1], "content_hash": r[2], "etag": r[3], "last_modified": r[4]} for r in db.execute("SELECT url,lastmod,content_hash,etag,last_modified FROM refresh_baseline_articles")}
    if row[3] != len(rows):
        return None, {}
    return dict(row), rows


def save_baseline(db, manifest):
    """Persist a baseline only after all planned work has completed."""
    ensure_tables(db)
    urls = sorted(set(manifest.get("articles", [])))
    db.execute("DELETE FROM refresh_baseline_articles")
    for url in urls:
        article = db.execute("SELECT content_hash,lastmod FROM articles WHERE url=? AND deleted=0", (url,)).fetchone()
        if article:
            db.execute("INSERT INTO refresh_baseline_articles(url,lastmod,content_hash,etag,last_modified) VALUES (?,?,?,?,?)", (url, manifest.get("article_lastmod", {}).get(url), article[0], None, None))
    count = db.execute("SELECT COUNT(*) FROM refresh_baseline_articles").fetchone()[0]
    if count != len(urls):
        db.rollback()
        raise ValueError("Cannot save baseline: not every sitemap article has a successful saved record")
    db.execute("INSERT OR REPLACE INTO refresh_baseline VALUES (1,?,?,?,1)", (manifest_hash(manifest), "CURRENT_TIMESTAMP", count))
    db.commit()


def plan_refresh(db, manifest, conditional_limit=10, create_tables=True):
    urls = set(manifest.get("articles", []))
    if manifest.get("failed_sitemaps") or not urls:
        return RefreshPlan("blocked_discovery", "sitemap failed or empty", [], [], [], [], [], False)
    baseline, previous = baseline_rows(db, create_tables=create_tables)
    active = db.execute("SELECT COUNT(*) FROM jobs WHERE status IN ('pending','failed')").fetchone()[0]
    if not baseline:
        reason = "interrupted snapshot is not a baseline" if active else "no completed refresh baseline exists"
        return RefreshPlan("blocked_baseline", reason, [], [], [], [], [], False)
    old_urls = set(previous)
    additions = sorted(urls - old_urls)
    removed = sorted(old_urls - urls)
    current_lastmod = manifest.get("article_lastmod", {})
    reliable = len(current_lastmod) == len(urls) and all(current_lastmod.get(url) for url in urls) and all(previous[url].get("lastmod") for url in old_urls & urls)
    if reliable:
        changed = sorted(url for url in urls & old_urls if current_lastmod.get(url) != previous[url].get("lastmod"))
        unchanged = sorted((urls & old_urls) - set(changed))
        return RefreshPlan("delta", "reliable sitemap lastmod metadata", additions, changed, removed, unchanged, [], True)
    validators = sorted(url for url in urls & old_urls if previous[url].get("etag") or previous[url].get("last_modified"))
    conditional = validators[:max(0, conditional_limit)]
    reason = "sitemap lastmod missing or unreliable"
    if not conditional:
        reason += "; no stored conditional validators"
    return RefreshPlan("conditional" if conditional else "blocked_metadata", reason, additions, [], removed, [], conditional, False, {url: previous[url] for url in conditional})


def apply_plan(db, manifest, plan):
    """Queue only the plan's additions/changes/conditional URLs."""
    if plan.status not in {"delta", "conditional"}:
        raise ValueError("refresh plan is not executable: " + plan.status)
    ensure_tables(db)
    urls = plan.to_dict()["queued"]
    db.execute("DELETE FROM jobs")
    db.executemany("INSERT INTO jobs(url,lastmod,status,etag,last_modified) VALUES (?,?,'pending',?,?)", [(url, manifest.get("article_lastmod", {}).get(url), plan.validators.get(url, {}).get("etag"), plan.validators.get(url, {}).get("last_modified")) for url in urls])
    db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES ('refresh_manifest',?)", (json.dumps(manifest, sort_keys=True),))
    db.commit()
