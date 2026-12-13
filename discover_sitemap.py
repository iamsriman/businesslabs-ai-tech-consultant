"""Discover help-center URLs from the sitemap without fetching article pages."""
import json
import logging
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
from urllib.error import URLError
from xml.etree import ElementTree

from article_extractor import fetch

START = "https://support.brilliantdirectories.com/support/sitemap.xml"
NS = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}


def normalize(url):
    parts = urlsplit(url.strip())
    if parts.scheme != "https" or parts.netloc.lower() != "support.brilliantdirectories.com" or not parts.path.startswith("/support/"):
        return None
    return urlunsplit(("https", parts.netloc.lower(), parts.path.rstrip("/"), "", ""))


def discover(start=START):
    pending = [start]
    visited = set()
    found = {"articles": set(), "folders": set(), "categories": set(), "other": set()}
    failures = []
    article_lastmod = {}
    while pending:
        sitemap = pending.pop()
        if sitemap in visited:
            continue
        visited.add(sitemap)
        try:
            root = ElementTree.fromstring(fetch(sitemap))
            kind = root.tag.rsplit("}", 1)[-1]
            if kind not in ("sitemapindex", "urlset"):
                raise ValueError("Unexpected sitemap root: " + kind)
            for entry in root:
                loc = entry.findtext("s:loc", namespaces=NS)
                url = normalize(loc) if loc else None
                if not url:
                    if kind == "sitemapindex":
                        failures.append("Invalid or out-of-scope nested sitemap in " + sitemap)
                    continue
                if kind == "sitemapindex":
                    pending.append(url)
                elif re.fullmatch(r"/support/solutions/articles/\d+[^/]*", urlsplit(url).path):
                    found["articles"].add(url)
                    lastmod = entry.findtext("s:lastmod", namespaces=NS)
                    if lastmod:
                        article_lastmod[url] = lastmod.strip()
                elif re.fullmatch(r"/support/solutions/folders/\d+[^/]*", urlsplit(url).path):
                    found["folders"].add(url)
                elif re.fullmatch(r"/support/solutions/\d+[^/]*", urlsplit(url).path):
                    found["categories"].add(url)
                else:
                    found["other"].add(url)
        except (URLError, TimeoutError, ValueError, ElementTree.ParseError) as error:
            logging.error("Failed sitemap %s: %s", sitemap, error)
            failures.append(sitemap)
    return {"sitemaps": sorted(visited), **{k: sorted(v) for k, v in found.items()}, "failed_sitemaps": failures, "article_lastmod": article_lastmod}


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    manifest = discover()
    Path("sitemap_manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print("Counts:", {k: len(v) for k, v in manifest.items()})
    sys.exit(bool(manifest["failed_sitemaps"]))
