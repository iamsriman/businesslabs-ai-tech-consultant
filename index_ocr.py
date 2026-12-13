"""Incrementally index useful saved OCR text; never fetches images or calls APIs."""
import argparse, hashlib, json, re, sqlite3
from contextlib import closing
from pathlib import Path
import numpy as np

STATE = Path("screenshot_ocr_state.json")
DB = Path("knowledge_index.sqlite3")
EMAIL = re.compile(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b")
PHONE = re.compile(r"(?:\+?\d[\d ()-]{7,}\d)")
URL = re.compile(r"https?://|www\.", re.I)
URL_VALUE = re.compile(r"(?:https?://|www\.)[^\s<>()\[\]{}\"']+", re.I)
DOMAIN_VALUE = re.compile(r"\b(?:[a-z0-9-]+\.)+[a-z0-9]{2,}(?:/[\w./?=&%-]*)?\b", re.I)
PRIVATE_FIELD = re.compile(r"(?i)(?:\b(?:email|phone|address|member\s+id|ip(?:\s+address)?|last\s+login|revenue|api\s+key|access\s+token|secret\s+key|authorization)\b\s*[:#=]\s*[^\s,;|]+|\bpassword\b\s*(?:[:=]\s*|\s+)[^\s,;|]+)")
PRIVATE_CONTEXT = re.compile(r"(?i)(?:\bsubmitted\s+by\b|\bmember\s+results\b|\bshowing\s+\d+\s*-\s*\d+\s+of\b)")
TOKEN = re.compile(r"[a-z]{3,}")
GENERIC = {"about", "admin", "allow", "change", "content", "create", "dashboard", "date", "edit", "form", "from", "functionality", "help", "how", "manage", "member", "members", "new", "page", "post", "process", "publish", "search", "section", "setting", "settings", "set", "the", "this", "time", "using", "view", "what", "with"}
UI_LABELS = {"add", "button", "checkbox", "choose", "click", "command", "dropdown", "enable", "field", "image", "input", "label", "link", "menu", "option", "publish", "remove", "save", "select", "submit", "text", "title", "toggle", "upload", "url", "visible", "visibility", "widget"}

def redact_contact(text):
    """Return a local-only sample-safe string with contact tokens removed."""
    text = EMAIL.sub("[redacted email]", text or "")
    return PHONE.sub("[redacted phone]", text)


def sanitize_ocr(text):
    """Remove contact, URL, and explicitly labelled private values in memory."""
    text = redact_contact(text or "")
    text = URL_VALUE.sub("[redacted url]", text)
    text = DOMAIN_VALUE.sub("[redacted url]", text)
    text = PRIVATE_FIELD.sub("[redacted private field]", text)
    return " ".join(text.split())

def useful_ocr(text):
    text = (text or "").strip()
    if len(text) < 25 or "�" in text or "ï¿½" in text:
        return False
    words = re.findall(r"[A-Za-z]{2,}", text)
    if len(words) < 5 or len(words) / max(len(text.split()), 1) < 0.35:
        return False
    if EMAIL.search(text) or PHONE.search(text) or URL.search(text):
        return False
    return True


def relevant_ocr(text, title, section):
    """Require readable UI language and an article/section-specific anchor."""
    if not useful_ocr(text) or PRIVATE_CONTEXT.search(text):
        return False
    words = set(TOKEN.findall(text.lower()))
    anchors = (set(TOKEN.findall((title or "").lower())) | set(TOKEN.findall((section or "").lower()))) - GENERIC
    return len(words & UI_LABELS) >= 2 and bool(words & anchors)


def article_map():
    with closing(sqlite3.connect("crawl_state.sqlite3")) as db:
        return {json.loads(raw)["source_url"]: json.loads(raw) for (raw,) in db.execute("SELECT record FROM articles WHERE record IS NOT NULL")}


def candidate_documents(contact_only=False):
    state = json.loads(STATE.read_text(encoding="utf-8"))
    articles = article_map()
    accepted = []
    stats = {"saved_results": len(state.get("results", {})), "candidate_urls": 0, "accepted_urls": 0, "accepted_occurrences": 0, "skipped_private": 0, "skipped_unusable": 0, "skipped_unrelated": 0}
    seen_urls = set()
    for image_url, result in state.get("results", {}).items():
        raw = result.get("ocr_text") or ""
        is_contact = bool(EMAIL.search(raw) or PHONE.search(raw) or URL.search(raw))
        if contact_only != is_contact:
            continue
        stats["candidate_urls"] += 1
        text = sanitize_ocr(raw)
        if not useful_ocr(text):
            stats["skipped_unusable"] += 1
            continue
        occurrences = result.get("sections", [])
        accepted_for_url = False
        for occurrence in occurrences:
            article_url = occurrence.get("article_url")
            article = articles.get(article_url, {})
            section = occurrence.get("section") or "Introduction"
            if not relevant_ocr(text, article.get("title") or occurrence.get("title"), section):
                continue
            doc = {"id": hashlib.sha256("\x1f".join(("ocr", article_url, section, image_url, text)).encode()).hexdigest()[:24], "title": article.get("title") or occurrence.get("title"), "url": article_url, "section": section, "text": text, "kind": "screenshot_ocr", "image_url": image_url, "image_sha256": result.get("image_sha256"), "evidence": "local_ocr_sanitized"}
            accepted.append(doc)
            accepted_for_url = True
        if accepted_for_url:
            seen_urls.add(image_url)
        elif PRIVATE_CONTEXT.search(text):
            stats["skipped_private"] += 1
        else:
            stats["skipped_unrelated"] += 1
    stats["accepted_urls"] = len(seen_urls)
    stats["accepted_occurrences"] = len(accepted)
    return state, accepted, stats

def main(contact_only=False, dry_run=False):
    state, accepted, report = candidate_documents(contact_only=contact_only)
    with closing(sqlite3.connect(DB)) as db:
        model_name = db.execute("SELECT value FROM metadata WHERE key='model'").fetchone()[0]
        existing = {row[0] for row in db.execute("SELECT id FROM passages")}
    unique_docs = list({doc["id"]: doc for doc in accepted}.values())
    new_docs = [doc for doc in unique_docs if doc["id"] not in existing]
    if new_docs and not dry_run:
        from knowledge import embedding_model
        vectors = embedding_model().encode([d["section"] + " " + d["text"] for d in new_docs], normalize_embeddings=True, show_progress_bar=False)
        with closing(sqlite3.connect(DB)) as db, db:
            db.executemany("INSERT INTO passages VALUES (?,?,?)", [(d["id"], json.dumps(d, ensure_ascii=False), np.asarray(v, dtype=np.float32).tobytes()) for d, v in zip(new_docs, vectors)])
    report.update({"failures": len(state.get("failures", {})), "unreadable": len(state.get("unreadable", {})), "unique_docs": len(unique_docs), "new_index_records": len(new_docs) if not dry_run else 0, "dry_run": dry_run, "embedding_model": model_name})
    Path("screenshot_ocr_index_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--contact-candidates", action="store_true", help="Sanitize and review only saved OCR skipped for contact or URL content")
    parser.add_argument("--dry-run", action="store_true", help="Do not write index records")
    args = parser.parse_args()
    main(contact_only=args.contact_candidates, dry_run=args.dry_run)
