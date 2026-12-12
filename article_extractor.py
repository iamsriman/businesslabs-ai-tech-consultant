"""Extract the three scoped Brilliant Directories help articles into JSON.

This is deliberately a small, standalone first step: it does not discover
links, crawl the site, call models, or create embeddings.
"""

from __future__ import annotations

import json
import logging
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from bs4 import BeautifulSoup, Tag


URLS = [
    "https://support.brilliantdirectories.com/support/solutions/articles/5000682638-members-only-content",
    "https://support.brilliantdirectories.com/support/solutions/articles/12000049274",
    "https://support.brilliantdirectories.com/support/solutions/articles/12000048836",
]
TIMEOUT_SECONDS = 20
OUTPUT_PATH = Path("brilliant_directories_articles.json")


def text_or_none(element: Tag | None) -> str | None:
    if not element:
        return None
    value = element.get_text(" ", strip=True)
    return value or None


def breadcrumb_metadata(soup: BeautifulSoup) -> dict[str, str]:
    """Read category/folder only when Freshdesk supplies them in breadcrumbs."""
    metadata: dict[str, str] = {}
    for link in soup.select(".breadcrumb a"):
        href = link.get("href", "")
        label = text_or_none(link)
        if not label:
            continue
        if "/solutions/folders/" in href:
            metadata["folder"] = label
        elif "/support/solutions/" in href and "/articles/" not in href:
            metadata["category"] = label
    return metadata


def nearest_section_heading(image: Tag, article: Tag) -> str | None:
    """Return the closest preceding in-article heading, without guessing."""
    heading = image.find_previous(["h2", "h3", "h4", "h5", "h6"])
    if heading and article in heading.parents:
        return text_or_none(heading)
    return None


def is_instructional_image(image: Tag) -> bool:
    """Keep article-uploaded screenshots and omit UI/logo/decorative assets."""
    source = image.get("src", "")
    return bool(image.get("data-id")) or "attachments/production/" in source


def extract_article(html: bytes, source_url: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    article = soup.select_one("article.article-body#article-body")
    if article is None:
        raise ValueError("Could not find the main article body")

    record: dict = {
        "title": text_or_none(article.select_one("h1")),
        "source_url": source_url,
        **breadcrumb_metadata(soup),
    }
    if not record["title"]:
        raise ValueError("Could not find the article title")

    screenshots = []
    for image in article.find_all("img"):
        if is_instructional_image(image):
            screenshot = {"url": image.get("src")}
            alt = image.get("alt")
            if alt:
                screenshot["alt"] = alt
            section_heading = nearest_section_heading(image, article)
            if section_heading:
                screenshot["section_heading"] = section_heading
            screenshots.append(screenshot)

    # The canonical/article-link line and images are metadata, not body prose.
    for element in article.select("h1, .the-article-link, img, script, style"):
        element.decompose()
    for paragraph in article.find_all("p"):
        if not paragraph.get_text(" ", strip=True) and not paragraph.find(["table", "ul", "ol"]):
            paragraph.decompose()

    sections: list[dict] = []
    current = {"heading": None, "content_html": []}
    for child in article.find_all(recursive=False):
        if not isinstance(child, Tag):
            continue
        if child.name in {"h2", "h3", "h4", "h5", "h6"}:
            if current["content_html"] or current["heading"] is not None:
                current["content_html"] = "\n".join(current["content_html"])
                sections.append(current)
            current = {"heading": text_or_none(child), "content_html": []}
        else:
            rendered = str(child).strip()
            if rendered:
                current["content_html"].append(rendered)
    if current["content_html"] or current["heading"] is not None:
        current["content_html"] = "\n".join(current["content_html"])
        sections.append(current)

    record["sections"] = sections
    for section in sections:
        section["text"] = BeautifulSoup(section["content_html"], "html.parser").get_text("\n", strip=True)
    record["screenshots"] = screenshots
    return record


def fetch(url: str) -> bytes:
    request = Request(url, headers={"User-Agent": "BusinessLabsArticleExtractor/1.0"})
    with urlopen(request, timeout=TIMEOUT_SECONDS) as response:
        return response.read()


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    records = []
    failures = []
    for url in URLS:  # Intentionally sequential: exactly one request at a time.
        try:
            logging.info("Fetching %s", url)
            records.append(extract_article(fetch(url), url))
        except (HTTPError, URLError, TimeoutError, ValueError) as error:
            logging.error("Failed to fetch or extract %s: %s", url, error)
            failures.append(url)

    OUTPUT_PATH.write_text(json.dumps(records, indent=2, ensure_ascii=False), encoding="utf-8")
    logging.info("Wrote %d cleaned article record(s) to %s", len(records), OUTPUT_PATH)
    if failures:
        logging.error("Failed URL(s): %s", ", ".join(failures))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
