"""Persistent section-based hybrid index for the three local sample articles."""
import hashlib
import json
import re
import sqlite3
from pathlib import Path
from functools import lru_cache
from contextlib import closing

import numpy as np
from bs4 import BeautifulSoup
from sentence_transformers import SentenceTransformer

DB = Path("knowledge_index.sqlite3")
MODEL = "sentence-transformers/all-MiniLM-L6-v2"
TOKEN = re.compile(r"[a-z0-9]+")


def terms(text):
    return TOKEN.findall(text.lower())


def stable_id(*parts):
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()[:24]


def passages(html, limit=900):
    soup = BeautifulSoup(html, "html.parser")
    # Preserve whole lists and tables as blocks; split only oversized blocks.
    blocks = [el.get_text(" ", strip=True) for el in soup.find_all(recursive=False)]
    chunks, current = [], ""
    for block in filter(None, blocks):
        pieces = re.split(r"(?<=[.!?])\s+", block) if len(block) > limit else [block]
        for piece in pieces:
            if current and len(current) + len(piece) + 1 > limit:
                chunks.append(current)
                current = ""
            current = (current + " " + piece).strip()
    if current:
        chunks.append(current)
    return chunks


def sample_documents(articles=None, extra_captions=None, observed_hashes=None, extra_docs=None):
    if articles is None:
        articles = json.loads(Path("brilliant_directories_articles.json").read_text(encoding="utf-8"))
    docs = []
    for article in articles:
        start = len(docs)
        for section in article["sections"]:
            heading = section.get("heading") or "Introduction"
            for chunk in passages(section["content_html"]):
                screenshots = [image for image in article.get("screenshots", []) if (image.get("section_heading") or "Introduction") == heading and image.get("url")]
                docs.append(dict(id=stable_id(article["source_url"], heading, chunk), title=article["title"],
                                 url=article["source_url"], section=heading, text=chunk, kind="article", screenshots=screenshots))
        if len(docs) == start and article.get("title"):
            # Some help pages contain only an embedded video, with no article text.
            docs.append(dict(id=stable_id(article["source_url"], "Article title", article["title"]),
                             title=article["title"], url=article["source_url"], section="Article title",
                             text=article["title"], kind="article", screenshots=article.get("screenshots", [])))
    captions = Path("screenshot_captions.json")
    if captions.exists() or extra_captions:
        titles = {a["source_url"]: a["title"] for a in articles}
        all_captions = (json.loads(captions.read_text(encoding="utf-8")) if captions.exists() else []) + (extra_captions or [])
        latest_hashes = {(c["article_url"], c["image_url"]): c["image_sha256"] for c in (extra_captions or [])}
        latest_hashes.update(observed_hashes or {})
        for cap in all_captions:
            if cap.get("is_mock") or cap.get("article_url") not in titles or not cap.get("caption"):
                continue
            current_images = {image.get("url") for article in articles if article["source_url"] == cap["article_url"] for image in article["screenshots"]}
            if cap["image_url"] not in current_images:
                continue
            if latest_hashes.get((cap["article_url"], cap["image_url"]), cap["image_sha256"]) != cap["image_sha256"]:
                continue
            docs.append(dict(id=stable_id(cap["article_url"], cap["image_url"], cap["image_sha256"], cap["caption"]),
                             title=titles[cap["article_url"]], url=cap["article_url"], section=cap.get("section") or "Introduction",
                             text=cap["caption"], kind="screenshot_caption", image_url=cap["image_url"], image_sha256=cap["image_sha256"], model_id=cap["model_id"]))
    # Refresh can carry forward locally generated screenshot evidence.  These
    # rows are already indexed and are filtered by bulk_pipeline to live
    # article/image URLs before they reach this function.
    docs.extend(extra_docs or [])
    return list({doc["id"]: doc for doc in docs}.values())


@lru_cache(maxsize=1)
def embedding_model():
    return SentenceTransformer(MODEL, local_files_only=True)


def build(articles=None, captions=None, observed_hashes=None, extra_docs=None):
    docs = sample_documents(articles, captions, observed_hashes, extra_docs)
    if not docs:
        raise ValueError("No sample documents found")
    cached = {}
    if DB.exists():
        with closing(sqlite3.connect(DB)) as old:
            try:
                model_row = old.execute("SELECT value FROM metadata WHERE key='model'").fetchone()
                if model_row and model_row[0] == MODEL:
                    cached = dict(old.execute("SELECT id,vector FROM passages"))
            except sqlite3.OperationalError:
                pass
    missing = [d for d in docs if d["id"] not in cached]
    if missing:
        vectors = embedding_model().encode([d["section"] + " " + d["text"] for d in missing], normalize_embeddings=True, show_progress_bar=False)
        cached.update({d["id"]: np.asarray(v, dtype=np.float32).tobytes() for d, v in zip(missing, vectors)})
    with closing(sqlite3.connect(DB)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS passages (id TEXT PRIMARY KEY, document TEXT NOT NULL, vector BLOB NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        db.execute("DELETE FROM passages")
        db.executemany("INSERT INTO passages VALUES (?, ?, ?)", [(d["id"], json.dumps(d, ensure_ascii=False), cached[d["id"]]) for d in docs])
        db.execute("INSERT OR REPLACE INTO metadata VALUES ('model', ?)", (MODEL,))
    print(f"Indexed {len(docs)} passages, including {sum(d['kind'] == 'screenshot_caption' for d in docs)} screenshot captions.")


class Index:
    def __init__(self):
        if not DB.exists():
            raise RuntimeError("Index missing; run python knowledge.py first")
        with closing(sqlite3.connect(DB)) as db:
            rows = db.execute("SELECT document, vector FROM passages ORDER BY id").fetchall()
            model = db.execute("SELECT value FROM metadata WHERE key='model'").fetchone()
        if not rows or not model or model[0] != MODEL:
            raise RuntimeError("Index is empty or incompatible; rebuild it")
        self.docs = [json.loads(row[0]) for row in rows]
        self.vectors = np.stack([np.frombuffer(row[1], dtype=np.float32) for row in rows])
        from reviews import approved
        for row in approved():
            vector = np.frombuffer(row['vector'], dtype=np.float32)
            if vector.shape != self.vectors.shape[1:]:
                continue
            self.docs.append(dict(id=f"expert-{row['id']}", title=row['source_title'], url=row['source_url'], section="Expert-approved answer", text=f"Question: {row['question']}\nApproved answer: {row['answer']}", kind="expert_answer", reviewer=row['reviewer'], ticket_id=row['id'], approved_at=row['approved_at']))
            self.vectors = np.vstack((self.vectors, vector))
        self.model = SentenceTransformer(MODEL, local_files_only=True)

    def search(self, question, limit=4):
        query = self.model.encode([question], normalize_embeddings=True, show_progress_bar=False)[0]
        semantic = self.vectors @ query
        q = set(terms(question))
        scores = []
        for i, doc in enumerate(self.docs):
            wordset = set(terms(doc["section"] + " " + doc["text"]))
            overlap = len(q & wordset) / max(len(q), 1)
            exact = 0.2 if len(question.strip()) > 5 and question.lower() in doc["text"].lower() else 0
            score = float(semantic[i]) * 0.7 + overlap * 0.3 + exact
            if semantic[i] >= 0.25 or overlap >= 0.4:
                scores.append((score, i))
        scores.sort(reverse=True)
        return [self.docs[i] for _, i in scores[:limit]]


if __name__ == "__main__":
    build()
