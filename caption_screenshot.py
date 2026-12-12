"""Caption the selected sample screenshot, caching by image hash and model."""
import base64
import hashlib
import json
import os
import socket
import sys
import time
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

from dotenv import load_dotenv

INPUT = Path("brilliant_directories_articles.json")
OUTPUT = Path("screenshot_captions.json")
IMAGE_ID = "/12188610135/"
MAX_BYTES = 5 * 1024 * 1024
TIMEOUT = 20
PROMPT = ("Describe only visible UI labels and controls in this screenshot. "
          "Do not infer behavior, effects, or anything not visible. "
          "If text is unreadable, say so. Be concise.")


def download(url):
    request = Request(url, headers={"User-Agent": "BusinessLabsCaption/1.0"})
    deadline = time.monotonic() + TIMEOUT
    with urlopen(request, timeout=TIMEOUT) as response:
        mime = response.headers.get_content_type()
        if mime not in ("image/png", "image/jpeg", "image/webp"):
            raise ValueError("Unsupported image content type")
        length = response.headers.get("Content-Length")
        if length and int(length) > MAX_BYTES:
            raise ValueError("Image exceeds size limit")
        data = bytearray()
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Image download exceeded deadline")
            chunk = response.read1(min(65536, MAX_BYTES + 1 - len(data)))
            if time.monotonic() > deadline:
                raise TimeoutError("Image download exceeded deadline")
            if not chunk:
                break
            data.extend(chunk)
            if len(data) > MAX_BYTES:
                raise ValueError("Image exceeds size limit")
        return bytes(data), mime


def settings():
    load_dotenv()
    provider = os.getenv("VISION_PROVIDER", "").strip().lower()
    if not provider:
        provider = "groq" if os.getenv("GROQ_API_KEY") else "gemini" if os.getenv("GEMINI_API_KEY") else "mock"
    defaults = {"groq": "qwen/qwen3.8-27b", "gemini": "gemini-3.1-flash-lite-preview", "mock": "mock"}
    if provider not in defaults:
        raise ValueError("VISION_PROVIDER must be groq, gemini, or mock")
    model = os.getenv("VISION_MODEL", "").strip() or defaults[provider]
    key = os.getenv("GROQ_API_KEY" if provider == "groq" else "GEMINI_API_KEY", "").strip()
    if provider != "mock" and not key:
        return "mock", "mock", ""
    return provider, model, key


def caption_image(data, mime, provider, model, key):
    if provider == "mock":
        return "[MOCK] No image description was generated."
    encoded = base64.b64encode(data).decode("ascii")
    if provider == "groq":
        url = "https://api.groq.com/openai/v1/chat/completions"
        headers = {"Authorization": "Bearer " + key}
        body = {"model": model, "messages": [{"role": "user", "content": [
            {"type": "text", "text": PROMPT},
            {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{encoded}"}}]}], "max_tokens": 400}
    else:
        from urllib.parse import quote
        url = "https://generativelanguage.googleapis.com/v1beta/models/" + quote(model, safe="") + ":generateContent"
        headers = {"x-goog-api-key": key}
        body = {"contents": [{"parts": [{"text": PROMPT}, {"inline_data": {"mime_type": mime, "data": encoded}}]}],
                "generationConfig": {"maxOutputTokens": 400}}
    headers["Content-Type"] = "application/json"
    request = Request(url, data=json.dumps(body).encode(), headers=headers, method="POST")
    with urlopen(request, timeout=TIMEOUT) as response:
        result = json.loads(response.read(1024 * 1024))
    if provider == "groq":
        return result["choices"][0]["message"]["content"].strip()
    return " ".join(part.get("text", "") for part in result["candidates"][0]["content"]["parts"]).strip()


def main():
    records = json.loads(INPUT.read_text(encoding="utf-8"))
    matches = [(article, image) for article in records for image in article["screenshots"] if IMAGE_ID in image.get("url", "")]
    if len(matches) != 1:
        raise ValueError("Expected exactly one Protect Profile Pages screenshot")
    article, image = matches[0]
    data, mime = download(image["url"])
    digest = hashlib.sha256(data).hexdigest()
    provider, model, key = settings()
    cache = json.loads(OUTPUT.read_text(encoding="utf-8")) if OUTPUT.exists() else []
    for entry in cache:
        if (entry["image_url"], entry["image_sha256"], entry["provider"], entry["model_id"]) == (image["url"], digest, provider, model):
            print(f"Reused cached {provider} caption; no model call made.")
            return
    try:
        caption = caption_image(data, mime, provider, model, key)
    except (HTTPError, URLError, TimeoutError, socket.timeout, KeyError, ValueError, OSError) as error:
        if provider == "mock":
            raise
        status = f" (HTTP {error.code})" if isinstance(error, HTTPError) else ""
        print(f"Vision provider request failed{status}; using mock. Real call unverified.", file=sys.stderr)
        provider, model = "mock", "mock"
        for entry in cache:
            if (entry["image_url"], entry["image_sha256"], entry["provider"], entry["model_id"]) == (image["url"], digest, provider, model):
                print("Reused cached mock caption; real model call unverified.")
                return
        caption = caption_image(data, mime, provider, model, "")
    if not caption:
        raise ValueError("Provider returned an empty caption")
    cache.append({"article_url": article["source_url"], "section": image.get("section_heading"),
                  "image_url": image["url"], "image_sha256": digest, "provider": provider,
                  "model_id": model, "caption": caption, "is_mock": provider == "mock"})
    OUTPUT.write_text(json.dumps(cache, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("Mock completed; real model call unverified." if provider == "mock" else f"Real {provider} model call completed.")


if __name__ == "__main__":
    try:
        main()
    except HTTPError as error:
        # Provider responses can contain sensitive information: report only status.
        print(f"Request failed with HTTP status {error.code}.", file=sys.stderr)
        sys.exit(1)
    except (URLError, TimeoutError, socket.timeout, ValueError, KeyError, OSError) as error:
        print(f"Caption step failed: {type(error).__name__}.", file=sys.stderr)
        sys.exit(1)
