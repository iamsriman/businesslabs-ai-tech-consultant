"""Show retrieval before and after the incremental OCR index insert."""
import json
from knowledge import Index

QUESTION = "Which controls are visible in the Bootstrap Theme Member Verified Badge widget editor?"

def matching(docs):
    return [d for d in docs if d.get("kind") == "screenshot_ocr" and "Bootstrap Theme" in d.get("text", "")]

base = Index()
keep = [i for i, d in enumerate(base.docs) if d.get("kind") != "screenshot_ocr"]
base.docs = [base.docs[i] for i in keep]
base.vectors = base.vectors[keep]
before = base.search(QUESTION, limit=10)
print(json.dumps({"mode": "ocr_off", "matches": matching(before), "top": before[:3]}, ensure_ascii=False, indent=2))
after = Index().search(QUESTION, limit=10)
print(json.dumps({"mode": "ocr_on", "matches": matching(after), "top": after[:3]}, ensure_ascii=False, indent=2))
