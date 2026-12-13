"""Resumable local OCR for unresolved screenshot URLs.

Images are streamed to Tesseract through stdin and are never written to disk.
This command does not call caption providers or any cloud OCR service.
"""
from __future__ import annotations
import argparse, hashlib, json, os, shutil, subprocess, tempfile, time, sqlite3
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

REPORT = Path("screenshot_coverage_report.json")
STATE = Path("screenshot_ocr_state.json")
TIMEOUT = 20
MAX_BYTES = 5 * 1024 * 1024

def save_state(state, path=STATE):
    """Atomically replace a checkpoint while preserving it on write failure."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_name = None
    try:
        # NamedTemporaryFile is closed before os.replace; this matters on Windows.
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n", prefix=f".{path.name}.", suffix=".tmp", dir=path.parent, delete=False
        ) as temporary:
            temporary_name = Path(temporary.name)
            json.dump(state, temporary, indent=2, ensure_ascii=False)
            temporary.write("\n")
            temporary.flush()
            os.fsync(temporary.fileno())

        last_error = None
        for attempt in range(4):
            try:
                os.replace(temporary_name, path)
                temporary_name = None
                return
            except OSError as error:
                last_error = error
                # WinError 5 (access denied) and 32 (sharing violation) can be transient.
                if getattr(error, "winerror", None) not in (5, 32) or attempt == 3:
                    break
                time.sleep(0.1 * (2 ** attempt))
        raise RuntimeError(f"Could not save checkpoint {path}: {last_error}") from last_error
    finally:
        if temporary_name is not None:
            try:
                temporary_name.unlink()
            except OSError:
                pass

def inventory():
    report = json.loads(REPORT.read_text(encoding="utf-8"))
    unresolved = set(report.get("unresolved_urls", []))
    with sqlite3.connect("file:crawl_state.sqlite3?mode=ro", uri=True) as db:
        rows = db.execute("SELECT record FROM articles WHERE deleted=0 AND record IS NOT NULL").fetchall()
    result = {url: [] for url in unresolved}
    for (raw,) in rows:
        article = json.loads(raw)
        for image in article.get("screenshots", []):
            if image.get("url") in result:
                result[image["url"]].append({"article_url": article["source_url"], "title": article["title"], "section": image.get("section_heading")})
    return result

def fetch_image(url):
    with urlopen(Request(url, headers={"User-Agent": "BusinessLabsLocalOCR/1.0"}), timeout=TIMEOUT) as response:
        mime = response.headers.get_content_type()
        if mime not in {"image/png", "image/jpeg", "image/webp", "image/gif", "image/bmp", "image/tiff"}:
            raise ValueError(f"unsupported image type: {mime}")
        declared = response.headers.get("Content-Length")
        if declared and int(declared) > MAX_BYTES:
            raise ValueError("image exceeds 5 MiB limit")
        data = response.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ValueError("image exceeds 5 MiB limit")
        return data, mime

def run_tesseract(data, executable):
    completed = subprocess.run([executable, "stdin", "stdout", "--psm", "6"], input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=TIMEOUT, check=False)
    if completed.returncode != 0:
        detail = completed.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(detail or f"Tesseract exited {completed.returncode}")
    return completed.stdout.decode("utf-8", errors="replace").strip()

def main():
    parser = argparse.ArgumentParser(description="OCR unresolved screenshot URLs with local Tesseract")
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--state", type=Path, default=STATE)
    args = parser.parse_args()
    if args.limit < 1: parser.error("--limit must be positive")
    executable = shutil.which("tesseract")
    if not executable:
        print("OCR unavailable: local 'tesseract' executable was not found on PATH. Install/configure it in Windows, then rerun this command.")
        return 2
    if not REPORT.exists():
        print(f"OCR unavailable: {REPORT} is missing.")
        return 2
    state = json.loads(args.state.read_text(encoding="utf-8")) if args.state.exists() else {"results": {}, "failures": {}, "unreadable": {}}
    occurrences = inventory(); started = time.monotonic(); processed = 0
    for url, sections in occurrences.items():
        if url in state["results"] or url in state["failures"] or url in state["unreadable"]: continue
        if processed >= args.limit: break
        try:
            data, mime = fetch_image(url); text = run_tesseract(data, executable); digest = hashlib.sha256(data).hexdigest()
            if not text: state["unreadable"][url] = {"image_url": url, "reason": "OCR returned no text", "image_sha256": digest, "sections": sections}
            else: state["results"][url] = {"image_url": url, "ocr_text": text, "image_sha256": digest, "mime": mime, "sections": sections}
        except (HTTPError, URLError, TimeoutError, ValueError, RuntimeError, OSError) as error:
            state["failures"][url] = {"image_url": url, "error_type": type(error).__name__, "message": str(error), "sections": sections}
        save_state(state, args.state); processed += 1
    elapsed = time.monotonic() - started
    print(json.dumps({"processed_this_run": processed, "ocr_results": len(state["results"]), "unreadable": len(state["unreadable"]), "failures": len(state["failures"]), "remaining": len(set(occurrences) - set(state["results"]) - set(state["unreadable"]) - set(state["failures"])), "elapsed_seconds": round(elapsed, 3), "state": str(args.state)}, indent=2))
    return 0

if __name__ == "__main__": raise SystemExit(main())
