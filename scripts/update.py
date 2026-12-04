#!/usr/bin/env python3
"""Read today's new arXiv listings, pick papers, and save them to data/arxiv/.

    python scripts/update.py                       # fetch from arXiv
    python scripts/update.py --feed-file feed.xml  # use a saved feed (for testing)
    python scripts/update.py --explain             # show every paper's score and why; saves nothing

Each day becomes one JSON file, data/arxiv/YYYY-MM-DD.json. scripts/build.py
turns those files into the arXiv daily page and its archive.
Uses only the Python standard library (3.11 or newer).
"""
from __future__ import annotations

import argparse
import datetime as dt
import email.utils
import json
import re
import sys
import tomllib
import unicodedata
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "arxiv"
NS = {"dc": "http://purl.org/dc/elements/1.1/", "arxiv": "http://arxiv.org/schemas/atom"}
FEED_URL = "https://rss.arxiv.org/rss/{}"
USER_AGENT = "personal-homepage-arxiv-digest/1.0 (GitHub Pages)"


# ---------------------------------------------------------------- reading

def fetch_feed(categories: list[str]) -> bytes:
    url = FEED_URL.format("+".join(categories))
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=90) as resp:
        return resp.read()


def squash(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def parse_feed(data: bytes, include_cross: bool) -> tuple[dt.date | None, list[dict]]:
    channel = ET.fromstring(data).find("channel")
    if channel is None:
        raise ValueError("Not an RSS feed: no <channel> element")
    stamp = channel.findtext("pubDate") or channel.findtext("lastBuildDate")
    day = email.utils.parsedate_to_datetime(stamp).date() if stamp else None

    wanted = {"new", "cross"} if include_cross else {"new"}
    papers = []
    for item in channel.findall("item"):
        kind = squash(item.findtext("arxiv:announce_type", "new", NS))
        if kind not in wanted:
            continue  # skip replacements of older papers
        link = squash(item.findtext("link"))
        arxiv_id = link.rstrip("/").rsplit("/", 1)[-1]
        desc = item.findtext("description") or ""
        m = re.search(r"Abstract:\s*(.*)", desc, re.S)
        creators = item.findtext("dc:creator", "", NS)
        authors = [a.strip() for a in re.split(r",|\band\b", creators) if a.strip()]
        papers.append({
            "id": arxiv_id,
            "link": link or f"https://arxiv.org/abs/{arxiv_id}",
            "title": squash(item.findtext("title")),
            "abstract": squash(m.group(1) if m else desc),
            "authors": authors,
            "categories": [squash(c.text) for c in item.findall("category") if c.text],
            "cross": kind == "cross",
        })
    return day, papers


# ---------------------------------------------------------------- scoring

def name_key(name: str) -> tuple[str, str]:
    """'Teodora Okafor' and 'T. Okafor' both become ('okafor', 't')."""
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    parts = re.sub(r"[.\s]+", " ", plain).strip().lower().split(" ")
    if not parts or not parts[0]:
        return ("", "")
    return (parts[-1], parts[0][0])


def score_paper(paper: dict, keywords: dict[str, float], follow: dict) -> None:
    paper["followed"] = [a for a in paper["authors"] if name_key(a) in follow]
    title, abstract = paper["title"].lower(), paper["abstract"].lower()
    score, hits = 0.0, []
    for phrase, weight in keywords.items():
        # whole words only; a plain "s" or "es" on the end also counts ("island" finds "islands")
        pattern = r"(?<![\w-])" + re.escape(phrase.lower()) + r"(?:e?s)?(?![\w-])"
        if re.search(pattern, title):
            score += 2 * weight
        elif re.search(pattern, abstract):
            score += weight
        else:
            continue
        if weight > 0:
            hits.append(phrase)
    paper["score"] = score
    paper["hits"] = hits


def pick(papers: list[dict], cfg: dict) -> tuple[list[dict], list[dict]]:
    follow = {name_key(n) for n in cfg.get("big_names", [])}
    keywords = cfg.get("keywords", {})
    for p in papers:
        score_paper(p, keywords, follow)
    by_score = lambda p: (-p["score"], p["id"])
    followed = sorted((p for p in papers if p["followed"]), key=by_score)
    matched = sorted(
        (p for p in papers if not p["followed"] and p["score"] >= cfg.get("min_score", 5)),
        key=by_score,
    )[: cfg.get("max_matches", 12)]
    return followed, matched


# ---------------------------------------------------------------- main

KEEP = ("id", "link", "title", "authors", "categories", "cross", "abstract", "followed", "hits", "score")


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):   # titles have symbols a Windows terminal can't always print
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", default=ROOT / "config.toml", type=Path)
    ap.add_argument("--feed-file", type=Path, help="read a saved RSS feed instead of fetching")
    ap.add_argument("--force", action="store_true", help="redo a day that is already saved")
    ap.add_argument("--explain", action="store_true",
                    help="list every paper with its score and the reason, then stop without saving")
    args = ap.parse_args()

    cfg = tomllib.loads(args.config.read_text(encoding="utf-8"))
    data = args.feed_file.read_bytes() if args.feed_file else fetch_feed(cfg["categories"])
    day, papers = parse_feed(data, cfg.get("include_cross_lists", True))

    if not papers or day is None:
        print("No new listings in the feed (weekend or holiday). Nothing to do.")
        return 0
    if args.explain:
        followed, matched = pick(papers, cfg)
        picked = {p["id"] for p in followed + matched}
        print(f"{day}: {len(papers)} papers in {', '.join(cfg['categories'])}. "
              f"Picked {len(picked)} (min_score = {cfg.get('min_score', 5)}).\n")
        for p in sorted(papers, key=lambda p: (-bool(p["followed"]), -p["score"])):
            mark = "PICK" if p["id"] in picked else "    "
            why = ("by " + ", ".join(p["followed"])) if p["followed"] else \
                  (", ".join(p["hits"]) if p["hits"] else "no keywords matched")
            print(f"{mark} {p['score']:>5g}  {p['title'][:70]}\n             {why}")
        return 0
    out = DATA / f"{day.isoformat()}.json"
    if out.exists() and not args.force:
        print(f"{day} is already saved. Use --force to redo it.")
        return 0

    followed, matched = pick(papers, cfg)
    record = {
        "date": day.isoformat(),
        "scanned": len(papers),
        "categories": cfg["categories"],
        "followed": [{k: p[k] for k in KEEP} for p in followed],
        "matched": [{k: p[k] for k in KEEP} for p in matched],
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(record, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{day}: scanned {len(papers)}, picked {len(followed)} by people followed and {len(matched)} by interest.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
