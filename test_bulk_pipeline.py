import io
import sqlite3
from contextlib import closing
import json
import unittest
import tempfile
from pathlib import Path
from urllib.error import HTTPError, URLError
from unittest.mock import patch

from bulk_pipeline import connect, crawl_batch, start_snapshot, confirm_deletions, caption_batch
from discover_sitemap import discover
from refresh_planner import apply_plan, plan_refresh, save_baseline


def html(title, content):
    return f'<article class="article-body" id="article-body"><h1>{title}</h1><h2>Setup</h2><p>{content}</p></article>'.encode()


class RefreshFixtures(unittest.TestCase):
    def setUp(self):
        self.db = connect(":memory:")
        self.a = "https://support.brilliantdirectories.com/support/solutions/articles/1"
        self.b = "https://support.brilliantdirectories.com/support/solutions/articles/2"
        self.sleep = lambda _: None

    def tearDown(self):
        self.db.close()

    def snapshot(self, urls):
        return {"articles": urls, "failed_sitemaps": [], "article_lastmod": {u: "2026-01-01" for u in urls}}

    def test_new_edited_unchanged_and_confirmed_removed(self):
        self.assertTrue(start_snapshot(self.db, self.snapshot([self.a, self.b])))
        with patch("bulk_pipeline.fetch", side_effect=lambda u: html(u[-1], "original")):
            crawl_batch(self.db, sleep=self.sleep)
        self.assertTrue(start_snapshot(self.db, self.snapshot([self.a, self.b])))
        with patch("bulk_pipeline.fetch", side_effect=lambda u: html(u[-1], "changed" if u == self.b else "original")):
            crawl_batch(self.db, sleep=self.sleep)
        kinds = [r[0] for r in self.db.execute("SELECT kind FROM events")]
        self.assertEqual(kinds.count("new"), 2)
        self.assertIn("edited", kinds)
        self.assertIn("unchanged", kinds)
        self.assertTrue(start_snapshot(self.db, self.snapshot([self.a])))
        with patch("bulk_pipeline.fetch", side_effect=lambda u: html("1", "original") if u == self.a else (_ for _ in ()).throw(HTTPError(u, 404, "missing", {}, None))):
            crawl_batch(self.db, sleep=self.sleep)
            confirm_deletions(self.db, sleep=self.sleep)
        self.assertEqual(self.db.execute("SELECT deleted FROM articles WHERE url=?", (self.b,)).fetchone()[0], 1)

    def test_interrupted_run_resumes_only_pending(self):
        start_snapshot(self.db, self.snapshot([self.a, self.b]))
        with patch("bulk_pipeline.fetch", side_effect=lambda u: html(u[-1], "text")) as fetch:
            crawl_batch(self.db, limit=1, sleep=self.sleep)
            crawl_batch(self.db, limit=1, sleep=self.sleep)
        self.assertEqual([call.args[0] for call in fetch.call_args_list], [self.a, self.b])

    def test_failed_sitemap_never_deletes(self):
        with patch("discover_sitemap.fetch", side_effect=URLError("offline")):
            snapshot = discover()
        self.db.execute("INSERT INTO articles(url,record) VALUES (?,?)", (self.a, json.dumps({})))
        self.assertFalse(start_snapshot(self.db, snapshot))
        confirm_deletions(self.db, sleep=self.sleep)
        self.assertEqual(self.db.execute("SELECT deleted FROM articles WHERE url=?", (self.a,)).fetchone()[0], 0)

    def test_failed_sitemap_preserves_index_bytes(self):
        import bulk_pipeline
        import hashlib
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'index.sqlite3'
            import sqlite3
            with closing(sqlite3.connect(path)) as index, index:
                index.execute('CREATE TABLE passages (id TEXT PRIMARY KEY, document TEXT)')
                index.execute('INSERT INTO passages VALUES (?,?)', ('saved', '{"text":"keep"}'))
            before = hashlib.sha256(path.read_bytes()).hexdigest()
            self.db.execute("INSERT INTO jobs(url,status) VALUES (?,'done')", (self.a,))
            with patch('sys.argv', ['bulk_pipeline.py', 'refresh', '--go']), patch('bulk_pipeline.connect', return_value=self.db), patch('bulk_pipeline.seed'), patch('bulk_pipeline.discover', return_value={'articles': [], 'failed_sitemaps': ['offline']}), patch('bulk_pipeline.sync_index') as sync, patch('bulk_pipeline.caption_batch') as caption:
                self.assertEqual(bulk_pipeline.main(), 4)
                sync.assert_not_called()
                caption.assert_not_called()
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), before)

    def test_interrupted_refresh_without_baseline_is_blocked_without_captions(self):
        import bulk_pipeline
        self.db.execute("INSERT INTO jobs(url,status) VALUES (?,'done')", (self.a,))
        self.db.execute("INSERT INTO jobs(url,status) VALUES (?,'unavailable')", (self.b,))
        self.db.execute("INSERT INTO meta VALUES ('snapshot_complete','1')")
        with patch('sys.argv', ['bulk_pipeline.py', 'refresh', '--go']), patch('bulk_pipeline.connect', return_value=self.db), patch('bulk_pipeline.seed'), patch('bulk_pipeline.crawl_batch') as crawl, patch('bulk_pipeline.caption_batch') as captions:
            self.assertEqual(bulk_pipeline.main(), 4)
            crawl.assert_not_called()
            captions.assert_not_called()

    def _baseline(self, urls, lastmods):
        for url in urls:
            record = {"source_url": url, "title": url[-1], "sections": [{"heading": "Setup", "content_html": f"<p>{url[-1]}</p>"}], "screenshots": []}
            body = json.dumps(record)
            self.db.execute("INSERT OR REPLACE INTO articles(url,content_hash,record,lastmod,deleted) VALUES (?,?,?, ?,0)", (url, url[-1], body, lastmods.get(url)))
        self.db.commit()
        save_baseline(self.db, self.snapshot(urls) | {"article_lastmod": lastmods})

    def test_delta_planner_queues_only_added_or_lastmod_changed(self):
        c = "https://support.brilliantdirectories.com/support/solutions/articles/3"
        self._baseline([self.a, self.b], {self.a: "1", self.b: "1"})
        unchanged = plan_refresh(self.db, self.snapshot([self.a, self.b]) | {"article_lastmod": {self.a: "1", self.b: "1"}})
        self.assertEqual(unchanged.status, "delta")
        self.assertEqual(unchanged.changed, [])
        self.assertEqual(unchanged.additions, [])
        apply_plan(self.db, self.snapshot([self.a, self.b]) | {"article_lastmod": {self.a: "1", self.b: "1"}}, unchanged)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0], 0)
        self.db.execute("INSERT OR REPLACE INTO articles(url,content_hash,record,lastmod,deleted) VALUES (?,?,?,?,0)", (c, "3", json.dumps({"source_url": c, "title": "3", "sections": [], "screenshots": []}), "2"))
        self.db.commit()
        delta = plan_refresh(self.db, self.snapshot([self.a, self.b, c]) | {"article_lastmod": {self.a: "1", self.b: "2", c: "1"}})
        self.assertEqual(delta.changed, [self.b])
        self.assertEqual(delta.additions, [c])
        self.assertEqual(delta.removed, [])
        manifest2 = self.snapshot([self.a, self.b, c]) | {"article_lastmod": {self.a: "1", self.b: "2", c: "1"}}
        apply_plan(self.db, manifest2, delta)
        self.db.execute("UPDATE jobs SET status='done'")
        self.db.commit()
        save_baseline(self.db, manifest2)
        repeated = plan_refresh(self.db, manifest2)
        self.assertEqual(repeated.status, "delta")
        self.assertEqual(repeated.changed, [])
        self.assertEqual(repeated.additions, [])
        removed = plan_refresh(self.db, self.snapshot([self.a, self.b]) | {"article_lastmod": {self.a: "1", self.b: "2"}})
        self.assertEqual(removed.removed, [c])

    def test_refresh_command_uses_delta_jobs_not_full_snapshot(self):
        c = "https://support.brilliantdirectories.com/support/solutions/articles/3"
        self._baseline([self.a, self.b, c], {self.a: "1", self.b: "1", c: "1"})
        manifest = self.snapshot([self.a, self.b, c]) | {"article_lastmod": {self.a: "1", self.b: "2", c: "1"}}
        seen = []
        def bounded(db):
            seen.extend(r[0] for r in db.execute("SELECT url FROM jobs WHERE status='pending'"))
            db.execute("UPDATE jobs SET status='done'")
            return len(seen), False
        import bulk_pipeline
        with patch('sys.argv', ['bulk_pipeline.py', 'refresh', '--go']), patch('bulk_pipeline.connect', return_value=self.db), patch('bulk_pipeline.seed'), patch('bulk_pipeline.discover', return_value=manifest), patch('bulk_pipeline.crawl_batch', side_effect=bounded), patch('bulk_pipeline.sync_index'), patch('bulk_pipeline.confirm_deletions'):
            self.assertEqual(bulk_pipeline.main(), 0)
        self.assertEqual(set(seen), {self.b})

    def test_missing_lastmod_uses_bounded_conditional_revalidation_or_blocks(self):
        self._baseline([self.a, self.b], {self.a: "1", self.b: "1"})
        manifest = {"articles": [self.a, self.b], "failed_sitemaps": [], "article_lastmod": {}}
        blocked = plan_refresh(self.db, manifest, conditional_limit=1)
        self.assertEqual(blocked.status, "blocked_metadata")
        self.db.execute("UPDATE refresh_baseline_articles SET etag='etag-a' WHERE url=?", (self.a,))
        self.db.commit()
        conditional = plan_refresh(self.db, manifest, conditional_limit=1)
        self.assertEqual(conditional.status, "conditional")
        self.assertEqual(conditional.conditional, [self.a])

    def test_conditional_not_modified_does_not_fetch_or_replace_article(self):
        self._baseline([self.a], {self.a: "1"})
        self.db.execute("UPDATE refresh_baseline_articles SET etag='etag-a' WHERE url=?", (self.a,))
        self.db.commit()
        manifest = {"articles": [self.a], "failed_sitemaps": [], "article_lastmod": {}}
        conditional = plan_refresh(self.db, manifest)
        apply_plan(self.db, manifest, conditional)
        with patch("bulk_pipeline.fetch") as fetch, patch("bulk_pipeline.fetch_with_validators", return_value=(None, True)):
            crawl_batch(self.db, sleep=self.sleep)
        fetch.assert_not_called()
        self.assertEqual(self.db.execute("SELECT status FROM jobs WHERE url=?", (self.a,)).fetchone()[0], "done")
        self.assertEqual(self.db.execute("SELECT detail FROM events WHERE kind='unchanged' ORDER BY id DESC LIMIT 1").fetchone()[0], "conditional 304")

    def test_failed_article_prevents_deletion(self):
        self.db.execute("INSERT INTO articles(url,record) VALUES (?,?)", (self.b, "{}"))
        start_snapshot(self.db, self.snapshot([self.a]))
        with patch("bulk_pipeline.fetch", side_effect=URLError("offline")):
            crawl_batch(self.db, sleep=self.sleep)
            confirm_deletions(self.db, sleep=self.sleep)
        self.assertEqual(self.db.execute("SELECT status FROM jobs WHERE url=?", (self.a,)).fetchone()[0], "failed")
        self.assertEqual(self.db.execute("SELECT deleted FROM articles WHERE url=?", (self.b,)).fetchone()[0], 0)

    def test_quota_stops_before_next_article(self):
        start_snapshot(self.db, self.snapshot([self.a, self.b]))
        with patch("bulk_pipeline.fetch", side_effect=HTTPError(self.a, 429, "quota", {}, None)) as fetch:
            _, stopped = crawl_batch(self.db, sleep=self.sleep)
        self.assertTrue(stopped)
        self.assertEqual(fetch.call_count, 1)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM jobs WHERE status='pending'").fetchone()[0], 2)

    def test_caption_resumes_without_repeating_success(self):
        record = {"source_url": self.a, "screenshots": [{"url": "https://example.test/image.png", "section_heading": "Setup"}]}
        self.db.execute("INSERT INTO articles(url,record) VALUES (?,?)", (self.a, json.dumps(record)))
        with patch("bulk_pipeline.settings", return_value=("gemini", "example-model", "key")), patch("bulk_pipeline.download", return_value=(b"image", "image/png")) as download, patch("bulk_pipeline.caption_image", return_value="Visible control") as caption:
            caption_batch(self.db, sleep=self.sleep)
            caption_batch(self.db, sleep=self.sleep)
            self.assertEqual(download.call_count, 1)
            self.assertEqual(caption.call_count, 1)
            self.db.execute("UPDATE image_jobs SET status='pending'")
            caption_batch(self.db, sleep=self.sleep)
            self.assertEqual(download.call_count, 2)
            self.assertEqual(caption.call_count, 1)

    def test_rebuilt_index_replaces_and_removes_stale_content(self):
        import numpy as np
        import knowledge

        class FakeModel:
            def encode(self, texts, **kwargs):
                return np.ones((len(texts), 2), dtype=np.float32)

        start_snapshot(self.db, self.snapshot([self.a, self.b]))
        with patch("bulk_pipeline.fetch", side_effect=lambda u: html(u[-1], "old")):
            crawl_batch(self.db, sleep=self.sleep)
        with tempfile.TemporaryDirectory() as directory, patch.object(knowledge, "DB", Path(directory) / "index.sqlite3"), patch.object(knowledge, "embedding_model", return_value=FakeModel()):
            from bulk_pipeline import sync_index
            sync_index(self.db)
            start_snapshot(self.db, self.snapshot([self.a]))
            with patch("bulk_pipeline.fetch", side_effect=lambda u: html("1", "new") if u == self.a else (_ for _ in ()).throw(HTTPError(u, 410, "gone", {}, None))):
                crawl_batch(self.db, sleep=self.sleep)
                confirm_deletions(self.db, sleep=self.sleep)
            sync_index(self.db)
            import sqlite3
            with closing(sqlite3.connect(knowledge.DB)) as index:
                docs = [json.loads(row[0]) for row in index.execute("SELECT document FROM passages")]
            self.assertEqual({d["url"] for d in docs}, {self.a})
            self.assertTrue(any("new" in d["text"] for d in docs))
            self.assertFalse(any("old" in d["text"] for d in docs))

    def test_identical_refresh_preserves_saved_ocr_and_is_unchanged(self):
        import numpy as np
        import knowledge
        class FakeModel:
            def encode(self, texts, **kwargs):
                return np.ones((len(texts), 2), dtype=np.float32)
        caption = {"article_url": self.a, "section": "Setup", "image_url": "https://example.test/image.png", "image_sha256": "hash", "provider": "local_ocr", "model_id": "tesseract", "caption": "Visible Widget Name", "is_mock": False}
        same_html = b'<article class="article-body" id="article-body"><h1>A</h1><h2>Setup</h2><p>same</p><p><img data-id="1" src="https://example.test/image.png" alt=""></p></article>'
        with tempfile.TemporaryDirectory() as directory, patch.object(knowledge, "DB", Path(directory) / "index.sqlite3"), patch.object(knowledge, "embedding_model", return_value=FakeModel()):
            start_snapshot(self.db, self.snapshot([self.a]))
            with patch("bulk_pipeline.fetch", return_value=same_html):
                crawl_batch(self.db, sleep=self.sleep)
            self.db.execute("INSERT INTO captions VALUES (?,?,?,?,?,?)", (self.a, caption["image_url"], caption["image_sha256"], caption["provider"], caption["model_id"], json.dumps(caption)))
            self.db.commit()
            from bulk_pipeline import sync_index
            sync_index(self.db)
            before = Path(knowledge.DB).read_bytes()
            with patch("bulk_pipeline.fetch", return_value=same_html):
                start_snapshot(self.db, self.snapshot([self.a]))
                crawl_batch(self.db, sleep=self.sleep)
            sync_index(self.db)
            with closing(sqlite3.connect(knowledge.DB)) as index:
                docs = [json.loads(row[0]) for row in index.execute("SELECT document FROM passages")]
            self.assertTrue(any(d.get("text") == "Visible Widget Name" for d in docs))
            self.assertIn("unchanged", [r[0] for r in self.db.execute("SELECT kind FROM events")])

    def test_sync_index_carries_live_ocr_and_drops_removed_article_evidence(self):
        import numpy as np
        import knowledge
        class FakeModel:
            def encode(self, texts, **kwargs):
                return np.ones((len(texts), 2), dtype=np.float32)
        with tempfile.TemporaryDirectory() as directory, patch.object(knowledge, "DB", Path(directory) / "index.sqlite3"), patch.object(knowledge, "embedding_model", return_value=FakeModel()):
            start_snapshot(self.db, self.snapshot([self.a, self.b]))
            with patch("bulk_pipeline.fetch", side_effect=lambda u: html(u[-1], "text")):
                crawl_batch(self.db, sleep=self.sleep)
            # Add screenshot links to the saved article records, then seed the
            # existing index with OCR for both articles.
            for url in (self.a, self.b):
                record = json.loads(self.db.execute("SELECT record FROM articles WHERE url=?", (url,)).fetchone()[0])
                record["screenshots"] = [{"url": f"https://example.test/{url[-1]}.png", "section_heading": "Setup"}]
                self.db.execute("UPDATE articles SET record=? WHERE url=?", (json.dumps(record), url))
            self.db.commit()
            from bulk_pipeline import sync_index
            sync_index(self.db)
            with closing(sqlite3.connect(knowledge.DB)) as index:
                docs = [json.loads(row[0]) for row in index.execute("SELECT document FROM passages")]
                vectors = {row[0] for row in index.execute("SELECT id FROM passages")}
            # The first sync has article passages only; append saved OCR rows
            # as an external incremental operation, matching index_ocr.py.
            ocr_docs = []
            for url in (self.a, self.b):
                ocr_docs.append({"id": f"ocr-{url[-1]}", "title": url[-1], "url": url, "section": "Setup", "text": f"OCR {url[-1]}", "kind": "screenshot_ocr", "image_url": f"https://example.test/{url[-1]}.png"})
            with closing(sqlite3.connect(knowledge.DB)) as index, index:
                index.executemany("INSERT INTO passages VALUES (?,?,?)", [(d["id"], json.dumps(d), np.ones(2, dtype=np.float32).tobytes()) for d in ocr_docs])
            # A refresh snapshot removes b; sync_index must preserve a OCR and
            # omit b OCR while rebuilding ordinary article passages.
            start_snapshot(self.db, self.snapshot([self.a]))
            self.db.execute("UPDATE articles SET deleted=1 WHERE url=?", (self.b,)); self.db.commit()
            sync_index(self.db)
            with closing(sqlite3.connect(knowledge.DB)) as index:
                docs = [json.loads(row[0]) for row in index.execute("SELECT document FROM passages")]
            self.assertTrue(any(d.get("kind") == "screenshot_ocr" and d.get("url") == self.a for d in docs))
            self.assertFalse(any(d.get("kind") == "screenshot_ocr" and d.get("url") == self.b for d in docs))


if __name__ == "__main__":
    unittest.main()
