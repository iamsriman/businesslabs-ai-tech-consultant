"""Offline coverage audit and incremental local embedding upsert. No downloads."""
import json
import re
import sqlite3
import collections
from index_ocr import EMAIL, PHONE, URL
from contextlib import closing
from pathlib import Path


def useful(text):
    text = (text or '').strip()
    return len(text) >= 35 and len(re.findall(r'[A-Za-z]{2,}', text)) >= 6 and not text.lower().startswith(('[mock]', 'image.png', 'screenshot.png'))


def main():
    from knowledge import DB, MODEL, stable_id, embedding_model, Index
    import numpy as np
    with closing(sqlite3.connect('file:crawl_state.sqlite3?mode=ro', uri=True)) as state:
        articles = [json.loads(r[0]) for r in state.execute("SELECT a.record FROM articles a JOIN jobs j ON j.url=a.url WHERE j.status='done' AND a.deleted=0")]
        captions = [json.loads(r[0]) for r in state.execute('SELECT record FROM captions')]
    if Path('screenshot_captions.json').exists():
        captions += json.loads(Path('screenshot_captions.json').read_text(encoding='utf-8'))
    descriptions = {}
    for cap in captions:
        if not cap.get('is_mock') and useful(cap.get('caption')):
            descriptions[cap['image_url']] = (cap['caption'], 'saved_caption', cap.get('image_sha256'))
    inventory, docs = {}, []
    for article in articles:
        for image in article.get('screenshots', []):
            url = image.get('url')
            if not url:
                continue
            description = descriptions.get(url)
            if not description and useful(image.get('alt')):
                description = (image['alt'], 'source_alt', None)
            if description:
                descriptions[url] = description
            inventory.setdefault(url, []).append((article, image))
    for url, occurrences in inventory.items():
        if url not in descriptions:
            continue
        text, origin, digest = descriptions[url]
        for article, image in occurrences:
            section = image.get('section_heading') or 'Introduction'
            docs.append(dict(id=stable_id('image-evidence', article['source_url'], section, url, text), title=article['title'], url=article['source_url'], section=section, text=text, kind='screenshot_evidence', image_url=url, description_origin=origin, image_sha256=digest))
    with closing(sqlite3.connect(DB)) as db:
        assert db.execute("SELECT value FROM metadata WHERE key='model'").fetchone()[0] == MODEL
        existing = {r[0] for r in db.execute('SELECT id FROM passages')}
        missing = list({d['id']: d for d in docs if d['id'] not in existing}.values())
        if missing:
            vectors = embedding_model().encode([d['section'] + ' ' + d['text'] for d in missing], normalize_embeddings=True, show_progress_bar=False)
            with db:
                db.executemany('INSERT INTO passages VALUES (?,?,?)', [(d['id'], json.dumps(d, ensure_ascii=False), np.asarray(v, dtype=np.float32).tobytes()) for d, v in zip(missing, vectors)])
    covered = [u for u in inventory if u in descriptions]
    unresolved = [u for u in inventory if u not in descriptions]
    # Include evidence already present in the persistent index without
    # rebuilding it.  URL coverage is deduplicated across evidence kinds.
    indexed_by_url = collections.defaultdict(set)
    with closing(sqlite3.connect(DB)) as db:
        for raw, in db.execute('SELECT document FROM passages'):
            document = json.loads(raw)
            if document.get('image_url') and document.get('kind') in {'screenshot_evidence', 'screenshot_caption', 'screenshot_ocr'}:
                indexed_by_url[document['image_url']].add(document['kind'])
    covered = sorted(set(covered) | (set(indexed_by_url) & set(inventory)))
    unresolved = sorted(set(inventory) - set(covered))
    ocr_state = json.loads(Path('screenshot_ocr_state.json').read_text(encoding='utf-8')) if Path('screenshot_ocr_state.json').exists() else {}
    ocr_results = set(ocr_state.get('results', {}))
    ocr_failures = set(ocr_state.get('failures', {}))
    ocr_unreadable = set(ocr_state.get('unreadable', {}))
    unresolved_reasons = collections.Counter()
    for url in unresolved:
        if url in ocr_failures:
            unresolved_reasons['ocr_failed'] += 1
        elif url in ocr_unreadable:
            unresolved_reasons['ocr_unreadable'] += 1
        elif url in ocr_results:
            raw = ocr_state.get('results', {}).get(url, {}).get('ocr_text', '')
            if EMAIL.search(raw) or PHONE.search(raw) or URL.search(raw):
                unresolved_reasons['ocr_contact_or_url_not_approved'] += 1
            else:
                unresolved_reasons['ocr_garbled_or_unusable'] += 1
        else:
            unresolved_reasons['no_saved_evidence_or_attempt'] += 1
    question = 'Which three checkboxes appear in the Members-Only Access dropdown?'
    retrieved = Index().search(question, limit=10)
    evidence = [d for d in retrieved if d.get('image_url') and 'Protect Profile Pages' in d['text']]
    report = {'unique_urls': len(inventory), 'covered': len(covered), 'unresolved': len(unresolved), 'new_index_records': len(missing), 'indexed_evidence_urls': len(set(indexed_by_url) & set(inventory)), 'indexed_evidence_kinds': {kind: len({url for url, kinds in indexed_by_url.items() if kind in kinds}) for kind in ('screenshot_evidence', 'screenshot_caption', 'screenshot_ocr')}, 'unresolved_reasons': dict(unresolved_reasons), 'usefulness_rule': 'At least 35 characters and six alphabetic words; excludes mock placeholders. Heuristic, not visual verification.', 'covered_urls': covered, 'unresolved_urls': unresolved, 'question': question, 'retrieved_screenshot_evidence': evidence}
    Path('screenshot_coverage_report.json').write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    print(json.dumps({k:v for k,v in report.items() if k not in ('covered_urls','unresolved_urls')}, indent=2, ensure_ascii=True))


if __name__ == '__main__':
    main()
