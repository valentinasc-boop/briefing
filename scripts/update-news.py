"""Collect a short roundup from publishers' own RSS feeds. No dependencies."""
import concurrent.futures
import html
import json
import re
import sys
import unicodedata
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

FEEDS = (
    ("Ámbito", "Economía", "https://www.ambito.com/rss/pages/economia.xml", "/economia/"),
    ("Ámbito", "Mercados", "https://www.ambito.com/rss/pages/finanzas.xml", "/finanzas/"),
    ("iProfesional", "Economía", "https://www.iprofesional.com/rss/economia", "/economia/"),
    ("iProfesional", "Mercados", "https://www.iprofesional.com/rss/finanzas", "/finanzas/"),
)
MAX_BYTES = 2_000_000

def read_feed(feed, now):
    source, topic, url, prefix = feed
    request = urllib.request.Request(url, headers={"User-Agent": "BriefingEconomico/1.0 (RSS reader)"})
    with urllib.request.urlopen(request, timeout=15) as response:
        raw = response.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES or b'<!DOCTYPE' in raw.upper():
        raise ValueError("unsupported feed")
    root = ET.fromstring(raw)
    if root.tag != "rss" or not root.findall("./channel/item"):
        raise ValueError("missing RSS items")
    items = []
    for entry in root.findall("./channel/item"):
        title = " ".join(html.unescape(entry.findtext("title") or "").split())
        try:
            parts = urlsplit((entry.findtext("link") or "").strip())
            published = parsedate_to_datetime(entry.findtext("pubDate") or "")
            if published.tzinfo is None:
                continue
            published = published.astimezone(timezone.utc)
        except (ValueError, TypeError, OverflowError):
            continue
        if (parts.scheme != "https" or parts.netloc != urlsplit(url).netloc
                or not parts.path.startswith(prefix) or not title or len(title) > 260
                or not now-timedelta(days=3) <= published <= now):
            continue
        items.append({"title": title, "url": urlunsplit(("https", parts.netloc, parts.path, "", "")),
                      "publishedAt": published.isoformat(), "source": source, "topic": topic})
    return items

def norm(s):
    return re.sub(r"[^a-z0-9]+", " ", unicodedata.normalize("NFKD", s.casefold()).encode("ascii","ignore").decode()).strip()

def main(target):
    now = datetime.now(timezone.utc)
    items, successful = [], 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        jobs = {pool.submit(read_feed, feed, now): feed for feed in FEEDS}
        for job in concurrent.futures.as_completed(jobs):
            try:
                items.extend(job.result())
                successful += 1
            except Exception as exc:
                print(f"{jobs[job][0]} / {jobs[job][1]}: {type(exc).__name__}", file=sys.stderr)
    if not items:
        raise SystemExit("No recent validated items; keeping the previous edition")
    seen_urls, seen_titles, edition, counts = set(), set(), [], {}
    for item in sorted(items, key=lambda x:(x["publishedAt"],x["url"]), reverse=True):
        key = norm(item["title"])
        if item["url"] in seen_urls or key in seen_titles or counts.get(item["source"],0) >= 4:
            continue
        seen_urls.add(item["url"])
        seen_titles.add(key)
        edition.append(item)
        counts[item["source"]] = counts.get(item["source"],0) + 1
        if len(edition) == 6:
            break
    target.write_text(json.dumps({"updatedAt":now.isoformat(),"partial":successful<len(FEEDS),"items":edition},
                                 ensure_ascii=False, indent=2)+"\n", encoding="utf-8")

if __name__ == "__main__":
    main(Path(sys.argv[1]))
