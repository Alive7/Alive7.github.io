#!/usr/bin/env python3
"""Build the website into _site/ from content/, static/, data/ and templates/.

    python scripts/build.py

Every page shares templates/base.html, so the banner and menus are written
once. Needs the packages in requirements.txt (Markdown, Pillow, pypdfium2).
"""
from __future__ import annotations

import datetime as dt
import email.utils
import hashlib
import html
import json
import random
import re
import shutil
import sys
import tomllib
from pathlib import Path

try:
    import markdown
    import pypdfium2 as pdfium
    from PIL import Image, ImageFilter
except ImportError as err:
    sys.exit(f"Missing a package the build needs ({err.name}). Install them with:\n"
             f"    pip install -r requirements.txt")

ROOT = Path(__file__).resolve().parent.parent
CONTENT, STATIC, DATA, OUT = ROOT / "content", ROOT / "static", ROOT / "data", ROOT / "_site"


def load_toml(path: Path) -> dict:
    """Read a settings file, stopping with a plain message (file and line) if it has a mistake."""
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as err:
        sys.exit(f"There's a mistake in {path.relative_to(ROOT)}: {err}.\n"
                 "Check for a missing quote, bracket or \"=\" near that line, or part of a block left behind "
                 "after deleting the rest of it.")


BASE = (ROOT / "templates" / "base.html").read_text(encoding="utf-8")
SITE = load_toml(ROOT / "site.toml")
ARXIV_CFG = load_toml(ROOT / "config.toml")

# The main menu, in order: (key, file, label)
NAV = [
    ("home", "index.html", "Home"),
    ("about", "about.html", "About"),
    ("arxiv", "papers.html", "arXiv daily"),
    ("projects", "projects.html", "Projects"),
    ("writings", "writings.html", "Writings"),
    ("links", "links.html", "Cool websites"),
]

SECTION_RE = re.compile(r'<section id="([^"]+)"[^>]*>\s*<h2>(.*?)</h2>', re.S)
INK, PAPER = (16, 28, 79), (255, 255, 255)


# ---------------------------------------------------------------- helpers

def esc(text) -> str:
    return html.escape(str(text), quote=True)


def strip_tags(text: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", text)).strip()


def fill(template: str, values: dict) -> str:
    return re.sub(r"\{\{(\w+)\}\}", lambda m: str(values[m.group(1)]), template)


def long_date(d: dt.date) -> str:
    return f"{d:%A} {d.day} {d:%B %Y}"


def date_dmy(d: dt.date) -> str:
    return f"{d.day} {d:%b %Y}"


def short_date(d: dt.date) -> str:
    return f"{d:%a} {d.day} {d:%b %Y}"


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def human_list(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def rebase(fragment: str, root: str) -> str:
    """Make site-relative links in a fragment work from a page `root` deep."""
    if not root:
        return fragment
    return re.sub(r'(src|href)="(?!https?:|mailto:|#|/|\.\./)([^"]+)"',
                  lambda m: f'{m.group(1)}="{root}{m.group(2)}"', fragment)


def insert(text: str, name: str, value: str) -> str:
    return text.replace(f"<!-- insert: {name} -->", value)


def write(path: str, text: str) -> None:
    out = OUT / path
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")


def version(path: Path) -> str:
    """Goes on the end of a file's address. It changes when the file does, so that browsers
    never pair a new page with an old copy of the file."""
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()[:8]


# ---------------------------------------------------------------- the page shell

STAMP = ""  # set in main(): "Updated <build date>"


def page(path: str, key: str, title: str, heading: str, subheading: str, main: str, side: str,
         sub: list[tuple[str, str]] | None = None, foot: str | None = None,
         description: str | None = None, root: str | None = None) -> None:
    """Write one page. `root` is the way back to the site's top folder; it is worked out
    from `path` unless given (the 404 page needs the full address, as it can appear anywhere)."""
    if root is None:
        root = "../" * path.count("/")
    nav = "\n".join(
        f'  <a href="{root}{href}"{" aria-current=\"page\"" if k == key else ""}>{label}</a>'
        for k, href, label in NAV)
    if sub is None:  # the strip under the menu lists the page's own sections
        sub = [(f"#{i}", strip_tags(h)) for i, h in SECTION_RE.findall(main)]
    sub_html = ""
    if sub:
        links = " |\n".join(f'  <a href="{esc(h)}">{esc(label)}</a>' for h, label in sub)
        sub_html = f'<nav class="sub" aria-label="On this page">\n{links}\n</nav>'
    if foot is None:
        note = f"\n<p>{esc(SITE['footer_note'])}</p>" if SITE.get("footer_note") else ""
        foot = f"<p>{STAMP} | Written by hand in a text editor</p>{note}"
    if not description:
        description = f"{subheading}. {SITE.get('description', '')}".strip(". ") + "."
    site_url = SITE["url"].rstrip("/")
    page_url = site_url + "/" + ("" if path == "index.html" else path)
    write(path, fill(BASE, {
        "title": esc(title), "root": root, "style_version": version(STATIC / "style.css"), "site_name": esc(SITE["name"]), "head": counter_script(),
        "description": esc(description), "site_url": esc(site_url), "page_url": esc(page_url),
        "heading": esc(heading), "subheading": esc(subheading), "nav": nav,
        "stamp": STAMP, "sub": sub_html, "side": side, "main": main, "foot": foot,
    }))


def read_fragment(name: str) -> tuple[dict, str, str]:
    """A hand-written page: <!-- key: value --> lines, then <!-- side -->, then <!-- main -->."""
    text = (CONTENT / name).read_text(encoding="utf-8")
    top, _, rest = text.partition("<!-- side -->")
    side, _, main = rest.partition("<!-- main -->")
    meta = dict(re.findall(r"<!--\s*(\w+):\s*(.*?)\s*-->", top))
    return meta, side.strip(), main.strip()


# ---------------------------------------------------------------- arXiv daily

def load_days() -> list[dict]:
    days = [json.loads(f.read_text(encoding="utf-8")) for f in sorted((DATA / "arxiv").glob("*.json"), reverse=True)]
    for d in days:
        d["day"] = dt.date.fromisoformat(d["date"])
    return days


def render_paper(p: dict, root: str) -> str:
    follow = set(p["followed"])
    names = [f"<b>{esc(a)}</b>" if a in follow else esc(a) for a in p["authors"]]
    if len(names) > 12:
        names = names[:10] + [f"and {len(names) - 10} more"]
    if p["followed"]:
        why = '<span class="star">&#9733;</span> by ' + esc(", ".join(p["followed"]))
        if p["hits"]:
            why += f"; also mentions {esc(', '.join(p['hits']))}"
    else:
        why = f"Score {p['score']:g}: {esc(', '.join(p['hits']))}"
    cats = esc(" ".join(p["categories"][:3])) + (" (cross-list)" if p["cross"] else "")
    return f"""    <li class="paper">
      <div class="id"><a href="{esc(p['link'])}">{esc(p['id'])}</a><small>{cats}</small></div>
      <div>
        <p class="t"><a href="{esc(p['link'])}">{esc(p['title'])}</a></p>
        <p class="a">{', '.join(names)}</p>
        <p class="why">{why} | <a href="https://arxiv.org/pdf/{esc(p['id'])}">PDF</a></p>
        <details><summary>Abstract</summary><p>{esc(p['abstract'])}</p></details>
      </div>
    </li>"""


def paper_list(papers: list[dict], empty: str, root: str) -> str:
    if not papers:
        return f'    <li class="none">{esc(empty)}</li>'
    return "\n".join(render_paper(p, root) for p in papers)


def archive_list(days: list[dict]) -> str:
    if not days:
        return '<p class="none">No days yet. The first nightly run will add one.</p>'
    total = sum(len(d["followed"]) + len(d["matched"]) for d in days)
    out = [f"<p>Every weekday's picks are kept as their own page: {len(days)} "
           f"day{'s' if len(days) != 1 else ''} and {total} papers so far.</p>"]
    month = None
    for d in days:
        if (d["day"].year, d["day"].month) != month:
            if month:
                out.append("</ul>")
            month = (d["day"].year, d["day"].month)
            out.append(f'<h3>{d["day"]:%B %Y}</h3>\n<ul class="days">')
        picked = len(d["followed"]) + len(d["matched"])
        out.append(f'  <li><a href="archive/{d["date"]}.html">{esc(long_date(d["day"]))}</a>'
                   f'<span>{picked} picked of {d["scanned"]}</span></li>')
    out.append("</ul>")
    return "\n".join(out)


def build_arxiv(days: list[dict]) -> None:
    people = "\n".join(f"  <li>{esc(n)}</li>" for n in ARXIV_CFG.get("big_names", []))
    side = f"""<h3>How this page works</h3>
<p>Every weekday night a small script reads the new arXiv listings in {esc(human_list(ARXIV_CFG['categories']))}. It keeps anything by the people below, plus papers whose title or abstract matches my interests closely enough.</p>
<p>Matches in a title count double. The weights live in <code>config.toml</code>.</p>
<h3>People I follow</h3>
<ul class="plain">
{people}
</ul>"""
    foot = ('<p>Built from the <a href="https://arxiv.org">arXiv</a> listings. '
            'Thank you to arXiv for use of its open access interoperability.</p>')

    def body(d: dict, root: str, archive_html: str, notice: str = "") -> str:
        picked = len(d["followed"]) + len(d["matched"])
        return f"""{notice}<p class="stats">Scanned {d['scanned']} new papers and picked {picked}.</p>

<section id="follow">
<h2>From people I follow</h2>
<ol class="papers">
{paper_list(d['followed'], 'Nobody I follow posted that day.', root)}
</ol>
</section>

<section id="interests">
<h2>Close to my interests</h2>
<ol class="papers">
{paper_list(d['matched'], 'Nothing close enough to my interests that day.', root)}
</ol>
</section>

<section id="archive">
<h2>Archive</h2>
{archive_html}
</section>"""

    if not days:
        page("papers.html", "arxiv", "arXiv daily", "arXiv daily", "New papers, picked every weekday night",
             '<section id="archive"><h2>Archive</h2><p class="none">No papers yet. '
             'The first nightly run will fill this page.</p></section>', side, foot=foot)
        return
    latest = days[0]
    page("papers.html", "arxiv", f"arXiv daily, {short_date(latest['day'])}", "arXiv daily",
         f"New papers for {long_date(latest['day'])}", body(latest, "", archive_list(days)), side, foot=foot)
    notice = ('<p class="notice">This is an archived day. Today\'s picks are on the '
              '<a href="../papers.html">arXiv daily</a> page.</p>\n')
    back = '<p>Every saved day is listed at the bottom of the <a href="../papers.html#archive">arXiv daily</a> page.</p>'
    for d in days:
        page(f"archive/{d['date']}.html", "arxiv", f"arXiv daily, {short_date(d['day'])}", "arXiv daily",
             f"New papers for {long_date(d['day'])}", body(d, "../", back, notice), rebase(side, "../"), foot=foot)


def arxiv_picks(days: list[dict]) -> str:
    if not days:
        return "<p>Picks will appear here after the first nightly run.</p>"
    d = days[0]
    top = (d["followed"] + d["matched"])[: ARXIV_CFG.get("homepage_picks", 3)]
    total = len(d["followed"]) + len(d["matched"])
    if not top:
        return f'<p>Nothing caught my eye on {esc(long_date(d["day"]))}. <a href="papers.html#archive">Earlier days</a></p>'
    items = []
    for p in top:
        who = ", ".join(p["authors"][:3]) + (" et al." if len(p["authors"]) > 3 else "")
        items.append(f'  <li><a href="{esc(p["link"])}">{esc(p["title"])}</a>'
                     f'<span class="who">{esc(who)}</span></li>')
    return ("<ol>\n" + "\n".join(items) + "\n</ol>\n"
            f'<p><a href="papers.html">All {total} picks for {esc(long_date(d["day"]))}</a></p>')


# ---------------------------------------------------------------- writings

BAYER = [[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]]


def thumbnail(pdf_path: Path, out_path: Path, width: int = 120) -> int:
    """Draw page 1 as a small two-colour dithered picture. Returns the page count."""
    pdf = pdfium.PdfDocument(str(pdf_path))
    pages = len(pdf)
    first = pdf[0]
    img = first.render(scale=3 * width / first.get_width()).to_pil().convert("L")
    img = img.filter(ImageFilter.MinFilter(3))  # thicken the type so lines of text read as lines
    img = img.resize((width, round(width * img.height / img.width)), Image.LANCZOS)
    px = img.load()
    out = Image.new("RGB", img.size, PAPER)
    po = out.load()
    for y in range(img.height):
        for x in range(img.width):
            darkness = min(1.0, 1.6 * (1 - px[x, y] / 255)) ** 0.6  # darken thin text so it survives dithering
            if darkness > (BAYER[y % 4][x % 4] + 0.5) / 16:
                po[x, y] = INK
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out.convert("P", palette=Image.ADAPTIVE, colors=2).save(out_path, optimize=True)
    pdf.close()
    return pages


def load_writings() -> tuple[list[str], list[dict]]:
    cfg = load_toml(CONTENT / "writings.toml")
    items = sorted(cfg.get("writing", []), key=lambda w: w["date"], reverse=True)
    for w in items:
        pdf = STATIC / "writings" / w["file"]
        w["stem"] = Path(w["file"]).stem
        if pdf.exists():
            w["pages"] = thumbnail(pdf, OUT / "writings" / "thumbs" / f"{w['stem']}.png")
            w["kb"] = round(pdf.stat().st_size / 1024)
        else:
            print(f"warning: {w['file']} is listed in content/writings.toml but isn't in static/writings/; "
                  "it's shown without a picture. Delete its [[writing]] block if you've removed it.", file=sys.stderr)
            w["pages"] = w["kb"] = None
    return cfg.get("kinds", []), items


def build_writings(kinds: list[str], items: list[dict]) -> None:
    sections = []
    for kind in kinds + sorted({w["kind"] for w in items} - set(kinds)):
        group = [w for w in items if w["kind"] == kind]
        if not group:
            continue
        cards = []
        for w in group:
            pdf = f"writings/{esc(w['file'])}"
            size = f" | {w['pages']} page{'s' if w['pages'] != 1 else ''}, {w['kb']} KB" if w["pages"] else ""
            links = [f'<a href="{pdf}">Read the PDF</a>']
            if w.get("source"):
                links.append(f'<a href="writings/{esc(w["source"])}">LaTeX source</a>')
            note = f'\n      <p class="note-line">{esc(w["note"])}</p>' if w.get("note") else ""
            cards.append(f"""  <li class="card" id="{esc(w['stem'])}">
    {f'<a class="thumb" href="{pdf}"><img src="writings/thumbs/{esc(w["stem"])}.png" width="120" alt="First page of {esc(w["title"])}"></a>' if w["pages"] else '<span class="thumb"></span>'}
    <div>
      <p class="t"><a href="{pdf}">{esc(w['title'])}</a></p>
      <p class="meta">{esc(w['date'].strftime('%B %Y'))}{size}</p>
      <p>{esc(w['abstract'])}</p>
      <p class="meta">Topics: {esc(', '.join(w.get('topics', [])))}</p>{note}
      <p class="meta">{' | '.join(links)}</p>
    </div>
  </li>""")
        sections.append(f'<section id="{slug(kind)}">\n<h2>{esc(kind)}</h2>\n<ul class="cards">\n'
                        + "\n".join(cards) + "\n</ul>\n</section>")
    topics: dict[str, int] = {}
    for w in items:
        for t in w.get("topics", []):
            topics[t] = topics.get(t, 0) + 1
    topic_list = "\n".join(f"  <li>{esc(t)} ({n})</li>" for t, n in sorted(topics.items(), key=lambda kv: (-kv[1], kv[0].lower())))
    side = f"""<h3>About these</h3>
<p>Lecture notes, short explanations and problem sets I've written, mostly for reading groups and friends. All typeset in LaTeX.</p>
<p>They're free to read, print and share. If you find a mistake, please email me and I'll fix it and thank you here.</p>
<h3>Topics</h3>
<ul class="plain">
{topic_list}
</ul>"""
    main = "\n\n".join(sections) or '<p class="none">Nothing here yet.</p>'
    page("writings.html", "writings", "Writings", "Writings", "Lecture notes and other things I've written", main, side)


def recent_writings(items: list[dict], n: int = 3) -> str:
    if not items:
        return ""
    lis = "\n".join(f'  <li><a href="writings/{esc(w["file"])}">{esc(w["title"])}</a> '
                    f'<span class="quiet">({esc(w["kind"].lower().rstrip("s"))}, {w["date"]:%Y})</span></li>'
                    for w in items[:n])
    return f'<ul class="plain">\n{lis}\n</ul>\n<p><a href="writings.html">All writings</a></p>'


# ---------------------------------------------------------------- projects

NOTES = {  # the home for updates that don't belong to any project
    "slug": "notes", "name": "Notes", "kind": "Notes", "status": "", "started": None, "loose": True,
    "summary": "Short posts that don't belong to any one project: things I read, made in an afternoon, or noticed.",
}


def load_projects() -> tuple[list[dict], list[dict]]:
    projects = load_toml(CONTENT / "projects.toml").get("project", [])
    by_slug = {p["slug"]: p for p in projects}
    notes = dict(NOTES)
    posts = []
    md = markdown.Markdown(extensions=["fenced_code", "tables"])
    for f in sorted((CONTENT / "posts").glob("*.md")):
        head, sep, body = f.read_text(encoding="utf-8").partition("\n---\n")
        if not sep:
            print(f"warning: {f.name} has no '---' line after its header; skipped", file=sys.stderr)
            continue
        meta = {k.strip(): v.strip() for k, _, v in (line.partition(":") for line in head.splitlines()) if v}
        proj_slug = meta.get("project", "")
        if proj_slug and proj_slug not in by_slug:
            print(f"warning: {f.name} names unknown project {proj_slug!r}; filed under Notes", file=sys.stderr)
        body_html = md.reset().convert(body)
        first = re.search(r"<p>(.*?)</p>", body_html, re.S)
        posts.append({
            "slug": f.stem, "title": meta["title"], "date": dt.date.fromisoformat(meta["date"]),
            "project": by_slug.get(proj_slug, notes), "html": body_html,
            "excerpt": strip_tags(first.group(1)) if first else "",
        })
    posts.sort(key=lambda p: (p["date"], p["slug"]), reverse=True)
    if any(q["project"] is notes for q in posts):
        projects.append(notes)
    for p in projects:
        p["posts"] = [q for q in posts if q["project"] is p]
    return projects, posts


STATUSES = ("Active", "Resting", "Finished")


def status_label(status: str) -> str:
    return f'<span class="status st-{slug(status)}">{esc(status)}</span>'


def post_summary(p: dict, root: str, show_project: bool = True) -> str:
    proj = (f' | <a href="{root}projects/{p["project"]["slug"]}.html">{esc(p["project"]["name"])}</a>'
            if show_project else "")
    return f"""  <li class="post">
    <p class="meta">{date_dmy(p['date'])}{proj}</p>
    <p class="t"><a href="{root}posts/{p['slug']}.html">{esc(p['title'])}</a></p>
    <p>{esc(p['excerpt'])}</p>
  </li>"""


def projects_side(projects: list[dict], root: str) -> str:
    groups = []
    for status in STATUSES:
        ps = [p for p in projects if p["status"] == status]
        if ps:
            lis = "\n".join(f'  <li><a href="{root}projects/{p["slug"]}.html">{esc(p["name"])}</a></li>' for p in ps)
            groups.append(f"<h3>{status}</h3>\n<ul class=\"plain\">\n{lis}\n</ul>")
    for p in projects:
        if p.get("loose"):
            groups.append(f'<h3>Notes</h3>\n<p><a href="{root}projects/notes.html">{len(p["posts"])} '
                          f'short post{"s" if len(p["posts"]) != 1 else ""}</a> that don\'t belong to a project.</p>')
    return "\n".join(groups) + f"""
<h3>Follow along</h3>
<p>New updates appear in the <a href="{root}rss.xml">RSS feed</a>, for any feed reader.</p>"""


def build_projects(projects: list[dict], posts: list[dict]) -> None:
    rows = []
    real = [p for p in projects if not p.get("loose")]
    for p in sorted(real, key=lambda p: (STATUSES.index(p["status"]) if p["status"] in STATUSES else 3,
                                         -p["started"].toordinal())):
        last = date_dmy(p["posts"][0]["date"]) if p["posts"] else ""
        rows.append(f"""  <tr>
    <td data-l="Project"><a href="projects/{p['slug']}.html">{esc(p['name'])}</a></td>
    <td data-l="Kind">{esc(p['kind'])}</td>
    <td data-l="Status">{status_label(p['status'])}</td>
    <td data-l="Updates" class="num">{len(p['posts'])}</td>
    <td data-l="Last update" class="nowrap">{last}</td>
  </tr>""")
    latest = "\n".join(post_summary(p, "") for p in posts[:10]) or '  <li class="none">No updates yet.</li>'
    main = f"""<section id="latest">
<h2>Latest updates</h2>
<ol class="posts">
{latest}
</ol>
</section>

<section id="all">
<h2>All projects</h2>
<div class="scroll">
<table class="projects stack">
  <thead><tr><th>Project</th><th>Kind</th><th>Status</th><th class="num">Updates</th><th>Last update</th></tr></thead>
  <tbody>
{chr(10).join(rows)}
  </tbody>
</table>
</div>
</section>"""
    page("projects.html", "projects", "Projects", "Projects", "Hobby projects, and how they're going",
         main, projects_side(projects, ""))

    for p in projects:
        log = "\n".join(post_summary(q, "../", show_project=False) for q in p["posts"]) \
            or '  <li class="none">No updates yet.</li>'
        facts = "" if p.get("loose") else f"""
<dl class="facts">
  <dt>Kind</dt><dd>{esc(p['kind'])}</dd>
  <dt>Status</dt><dd>{status_label(p['status'])}</dd>
  <dt>Started</dt><dd>{date_dmy(p['started'])}</dd>
  <dt>Updates</dt><dd>{len(p['posts'])}</dd>
</dl>"""
        main = f"""<section id="about">
<h2>{"About these notes" if p.get("loose") else "About this project"}</h2>
<p class="lede">{esc(p['summary'])}</p>{facts}
</section>

<section id="log">
<h2>{"Notes" if p.get("loose") else "Updates"}, newest first</h2>
<ol class="posts">
{log}
</ol>
</section>"""
        page(f"projects/{p['slug']}.html", "projects", p["name"], p["name"],
             "Posts outside any project" if p.get("loose") else f"{p['kind']} project",
             main, projects_side(projects, "../"), description=p["summary"])

    for p in posts:
        proj = p["project"]
        siblings = proj["posts"]
        i = siblings.index(p)
        newer = siblings[i - 1] if i > 0 else None
        older = siblings[i + 1] if i + 1 < len(siblings) else None
        nav = []
        if older:
            nav.append(f'<span>Older: <a href="{older["slug"]}.html">{esc(older["title"])}</a></span>')
        if newer:
            nav.append(f'<span>Newer: <a href="{newer["slug"]}.html">{esc(newer["title"])}</a></span>')
        main = f"""<article class="entry">
<h2>{esc(p['title'])}</h2>
<p class="meta">{long_date(p['date'])} | <a href="../projects/{proj['slug']}.html">{esc(proj['name'])}</a></p>
{rebase(p['html'], '../')}
</article>
<p class="postnav">{' '.join(nav) or 'This is the only post here so far.'}</p>"""
        count = f"All {len(siblings)} {'note' if proj.get('loose') else 'update'}{'s' if len(siblings) != 1 else ''}"
        status = "" if proj.get("loose") else f"\n<p>{status_label(proj['status'])} since {date_dmy(proj['started'])}</p>"
        side = f"""<h3>{esc(proj['name'])}</h3>
<p>{esc(proj['summary'])}</p>{status}
<p><a href="../projects/{proj['slug']}.html">{count}</a></p>
<h3>Follow along</h3>
<p>New updates appear in the <a href="../rss.xml">RSS feed</a>.</p>"""
        page(f"posts/{p['slug']}.html", "projects", p["title"], "Projects", proj["name"], main, side,
             sub=[("../projects.html#latest", "All updates"),
                  (f"../projects/{proj['slug']}.html", "More notes" if proj.get("loose") else "This project")],
             description=p["excerpt"][:200])


def recently(posts: list[dict], writings: list[dict], n: int = 6) -> str:
    """Newest things across the site, for the home page."""
    items = [(p["date"], "Note" if p["project"].get("loose") else "Project update",
              f'<a href="posts/{p["slug"]}.html">{esc(p["title"])}</a>',
              "" if p["project"].get("loose") else
              f'<span class="in">in <a href="projects/{p["project"]["slug"]}.html">{esc(p["project"]["name"])}</a></span>')
             for p in posts]
    items += [(w["date"], esc(w["kind"].rstrip("s").capitalize() if w["kind"].endswith("s") else w["kind"]),
               f'<a href="writings/{esc(w["file"])}">{esc(w["title"])}</a>', "") for w in writings]
    items.sort(key=lambda t: t[0], reverse=True)
    if not items:
        return '<p class="none">Nothing here yet.</p>'
    rows = "\n".join(f'  <li><span class="when">{date_dmy(d)}</span><span class="what">{kind}</span>'
                      f'<span class="title">{link}{extra}</span></li>' for d, kind, link, extra in items[:n])
    return f'<ul class="recent">\n{rows}\n</ul>'


def build_rss(posts: list[dict]) -> None:
    base = SITE["url"].rstrip("/")
    items = []
    for p in posts[:20]:
        when = email.utils.format_datetime(dt.datetime(p["date"].year, p["date"].month, p["date"].day, 12,
                                                       tzinfo=dt.timezone.utc))
        link = f"{base}/posts/{p['slug']}.html"
        body = re.sub(r'(src|href)="(?!https?:|mailto:|#)([^"]+)"', lambda m: f'{m.group(1)}="{base}/{m.group(2)}"', p["html"])
        items.append(f"""<item>
  <title>{esc(p['title'])}</title>
  <link>{link}</link>
  <guid>{link}</guid>
  <pubDate>{when}</pubDate>
  <category>{esc(p['project']['name'])}</category>
  <description>{esc(body)}</description>
</item>""")
    write("rss.xml", f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
<channel>
<title>{esc(SITE['name'])}: project updates</title>
<link>{base}/projects.html</link>
<description>Updates on hobby projects from {esc(SITE['name'])}'s homepage.</description>
{chr(10).join(items)}
</channel>
</rss>
""")


# ---------------------------------------------------------------- collection

def load_collection() -> tuple[list[str], list[dict]]:
    path = CONTENT / "collection.toml"
    if not path.exists():
        return [], []
    cfg = load_toml(path)
    items = sorted(cfg.get("item", []), key=lambda i: i.get("added", dt.date.min), reverse=True)
    return cfg.get("kinds", []), items


def curio(item: dict, root: str = "") -> str:
    """The thing itself: pasted code as given (images moved to https), or a saved picture."""
    if item.get("code"):
        return re.sub(r'src="http://', 'src="https://', item["code"].strip())
    img = f'<img src="{root}{esc(item["image"])}" alt="{esc(item.get("caption", ""))}">'
    return f'<a href="{esc(item["link"])}">{img}</a>' if item.get("link") else img


def build_collection(kinds: list[str], items: list[dict]) -> None:
    sections = []
    for kind in kinds + sorted({i["kind"] for i in items} - set(kinds)):
        group = [i for i in items if i["kind"] == kind]
        if not group:
            continue
        cards = []
        for i in group:
            source = f'<br>from {esc(i["from"])}' if i.get("from") else ""
            added = f'<br>found {date_dmy(i["added"])}' if i.get("added") else ""
            cards.append(f"""  <li class="curio">
    <div class="case">{curio(i)}</div>
    <p>{esc(i.get('caption', ''))}<span class="quiet">{source}{added}</span></p>
  </li>""")
        sections.append(f'<section id="{slug(kind)}">\n<h2>{esc(kind)}</h2>\n<ul class="shelf">\n'
                        + "\n".join(cards) + "\n</ul>\n</section>")
    side = """<h3>About this page</h3>
<p>Personal websites have always swapped little things: quiz results, stamps, blinkies, and buttons from friends' sites. This is where I keep the ones I pick up.</p>
<p>Each one links back to where it came from, if you want one of your own.</p>"""
    main = "\n\n".join(sections) or '<p class="none">Nothing collected yet.</p>'
    page("collection.html", "", "Collection", "Collection", "Odds and ends picked up around the web", main, side)


def latest_find(items: list[dict]) -> str:
    if not items:
        return ""
    i = items[0]
    return (f'<div class="case small">{curio(i)}</div>\n<p>{esc(i.get("caption", ""))} '
            f'<a href="collection.html">See the collection</a></p>')


# ---------------------------------------------------------------- hadron of the day

def load_hadrons() -> list[dict]:
    path = CONTENT / "hadrons.toml"
    hadrons = load_toml(path).get("hadron", []) if path.exists() else []
    for h in hadrons:
        if not h.get("family"):
            h["family"] = "Baryons" if ("½" in h.get("jp", "") or "⁄2" in h.get("jp", "")) else "Mesons"
        elif h["family"] == "Exotic":
            h["family"] = "Exotic hadrons"
        h["slug"] = slug(h["name"])
    return hadrons


def phys(text: str) -> str:
    """Escape, then turn _x into a subscript: K⁰_L, ν_μ, Λ_c⁺."""
    return re.sub(r"_([0-9A-Za-zα-ωμ\u0304]+)", r"<sub>\1</sub>", esc(text))


def quark_html(text: str) -> str:
    """'u dbar' becomes u d with a bar over the d."""
    return re.sub(r"\b([udscbt])bar\b", r'<span class="anti">\1</span>', esc(text))


def hadron_of_the_day(hadrons: list[dict], day: dt.date) -> dict | None:
    """A shuffled order that changes every year, one hadron per day."""
    if not hadrons:
        return None
    order = list(range(len(hadrons)))
    random.Random(day.year).shuffle(order)
    return hadrons[order[(day.timetuple().tm_yday - 1) % len(order)]]


def hadron_rows(h: dict) -> str:
    rows = [("Quarks", quark_html(h["quarks"])), ("Mass", esc(h["mass"])), ("J<sup>P</sup>", esc(h["jp"]))]
    if h.get("lifetime"):
        rows.append(("Lifetime", esc(h["lifetime"])))
    if h.get("width"):
        rows.append(("Width", esc(h["width"])))
    rows.append(("Decays", phys(h["decays"])))
    return "\n".join(f"    <dt>{k}</dt><dd>{v}</dd>" for k, v in rows)


def hadron_strip(h: dict, ending: str = "") -> str | None:
    """CSS for a hadron's pixel portrait: square frames side by side, shown at twice the size.
    The hidden one has a second row, with its rim lit, for when the mouse is on it."""
    path = STATIC / "img" / "hadrons" / f"{h['slug']}{ending}.png"
    if not path.exists():
        return None
    size = path.read_bytes()[16:24]  # width and height, from the PNG header
    width, height = int.from_bytes(size[:4], "big"), int.from_bytes(size[4:], "big") // (2 if ending else 1)
    return f"--n:{width // height};--size:{2 * height}px;background-image:url(img/hadrons/{path.name}?v={version(path)})"


def hadron_portrait(h: dict) -> str:
    strip = hadron_strip(h)
    return f'\n  <div class="window"><div class="portrait" style="{strip}"></div></div>' if strip else ""


# Small mesons in static/img/plasma.png with room around them, in its own pixels.
STRAY_SPOTS = [(251, 490), (759, 682), (258, 719), (252, 793), (755, 839), (228, 869), (185, 912)]


def stray_hadron(h: dict | None, day: dt.date, number: int, total: int) -> str:
    """Today's hadron again, somewhere in the background. Clicking it opens a little window."""
    strip = hadron_strip(h, "-hiding") if h else None
    if not strip:
        return ""
    x, y = STRAY_SPOTS[day.toordinal() * 3 % len(STRAY_SPOTS)]
    return f"""<button class="stray" type="button" popovertarget="found" aria-label="Something in the background" style="left:calc(50% + {2 * (x - 480) + 1}px - var(--size) / 2);top:calc({2 * y + 1}px - var(--size) / 2);{strip}"></button>
<div class="found" id="found" popover role="dialog" aria-label="{esc(h["name"])}">
  <p class="found-bar"><span>Secret {number} of {total}</span><button type="button" popovertarget="found" popovertargetaction="hide" aria-label="Close">×</button></p>{hadron_portrait(h)}
  <p class="pdg-name">{esc(h["name"])}</p>
  <p class="pdg-fact">{esc(h.get("secret") or h.get("fact", ""))}</p>
  <p class="pdg-foot">Tomorrow's hadron will be hiding somewhere else. <a href="zoo.html#{h["slug"]}">See this one in the zoo</a></p>
</div>"""


def hadron_card(h: dict | None, total: int) -> str:
    if not h:
        return ""
    return f"""<div class="pdg">{hadron_portrait(h)}
  <p class="pdg-sym">{phys(h['symbol'])}</p>
  <p class="pdg-name">{esc(h['name'])}</p>
  <dl>
{hadron_rows(h)}
  </dl>
  <p class="pdg-fact">{phys(h['fact'])}</p>
  <p class="pdg-foot">Discovered: {esc(h['discovered'])}. <a href="zoo.html#{h['slug']}">All {total} in the particle zoo</a></p>
</div>"""


def build_zoo(hadrons: list[dict], today: dict | None) -> None:
    sections = []
    for fam in ("Mesons", "Baryons", "Exotic hadrons"):
        group = [h for h in hadrons if h["family"] == fam]
        if not group:
            continue
        cards = []
        for h in group:
            tag = ' <span class="today">today</span>' if h is today else ""
            cards.append(f"""  <li class="zoo-card" id="{h['slug']}">
    <p class="pdg-sym">{phys(h['symbol'])}{tag}</p>
    <p class="pdg-name">{esc(h['name'])}</p>
    <dl>
{hadron_rows(h)}
    </dl>
    <p class="pdg-fact">{phys(h['fact'])}</p>
    <p class="pdg-foot">Discovered: {esc(h['discovered'])}.</p>
  </li>""")
        sections.append(f'<section id="{slug(fam)}">\n<h2>{fam}</h2>\n<ul class="zoo">\n' + "\n".join(cards) + "\n</ul>\n</section>")
    side = f"""<h3>About the zoo</h3>
<p>Every hadron that can turn up as the hadron of the day on the home page: the everyday ones, the strange and charmed ones, and a few exotic states that still don't fit the quark model neatly.</p>
<p>A different one is picked each day, in an order that reshuffles every year.</p>
<h3>Where the numbers come from</h3>
<p>Masses, lifetimes, widths and branching fractions are rounded from the Particle Data Group's <a href="https://pdg.lbl.gov/">Review of Particle Physics</a>. Check there before quoting a digit.</p>"""
    page("zoo.html", "", "Particle zoo", "Particle zoo", f"{len(hadrons)} hadrons, from the pion to the glueball",
         "\n\n".join(sections) or '<p class="none">No hadrons yet.</p>', side)


# ---------------------------------------------------------------- Geiger counter (visitor counts via GoatCounter)

def geiger_widget() -> str:
    code = SITE.get("goatcounter", "").strip()
    digits = "".join('<span class="dg">-</span>' for _ in range(6))
    if not code:
        return f"""<div class="geiger off" aria-label="Visitor counter, switched off">
  <p class="geiger-head"><span class="led"></span>Geiger counter</p>
  <p class="digits">{digits}</p>
  <p class="geiger-sub">Detector off</p>
</div>"""
    return f"""<div class="geiger" id="geiger" data-code="{esc(code)}" aria-live="polite">
  <p class="geiger-head"><span class="led"></span>Geiger counter</p>
  <p class="digits" id="geiger-total">{digits}</p>
  <p class="geiger-sub"><span id="geiger-today">-</span> counts today</p>
</div>
<script>
{{
  const box = document.getElementById("geiger");
  const base = "https://" + box.dataset.code + ".goatcounter.com/counter/TOTAL.json";
  const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const show = (el, n, width) => {{
    const s = String(n).padStart(width, "0");
    el.innerHTML = [...s].map(c => '<span class="dg">' + c + "</span>").join("");
  }};
  const roll = (el, target) => {{
    if (calm) return show(el, target, 6);
    let t0 = null;
    const step = ts => {{
      t0 ??= ts;
      const f = Math.min(1, (ts - t0) / 1200);
      show(el, Math.round(target * (1 - Math.pow(1 - f, 3))), 6);
      if (f < 1) requestAnimationFrame(step);
    }};
    requestAnimationFrame(step);
  }};
  const get = url => fetch(url).then(r => r.ok ? r.json() : Promise.reject(r.status))
                               .then(j => parseInt(String(j.count).replace(/[^0-9]/g, ""), 10) || 0);
  const d = new Date();
  const today = d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0");
  get(base).then(n => roll(document.getElementById("geiger-total"), n)).catch(() => box.classList.add("off"));
  get(base + "?start=" + today).then(n => document.getElementById("geiger-today").textContent = n).catch(() => {{}});
  // the LED clicks at random, like a real counter picking up background radiation
  const led = box.querySelector(".led");
  const click = () => {{
    led.classList.add("on");
    setTimeout(() => led.classList.remove("on"), 70);
    setTimeout(click, -Math.log(Math.random()) * 2500);
  }};
  if (!calm) setTimeout(click, 800);
}}
</script>"""


def counter_script() -> str:
    code = SITE.get("goatcounter", "").strip()
    if not code:
        return ""
    return (f'<script data-goatcounter="https://{esc(code)}.goatcounter.com/count" '
            f'async src="https://gc.zgo.at/count.js"></script>')


def scripts_note() -> str:
    if SITE.get("goatcounter", "").strip():
        return ("The only script is the Geiger counter on the home page, which counts visits with "
                '<a href="https://www.goatcounter.com/">GoatCounter</a>: no cookies, and nothing that identifies you.')
    return "Nothing here tracks you, and the pages don't run any scripts."


# ---------------------------------------------------------------- changelog and site map

def load_changelog() -> list[tuple[dt.date, str]]:
    """content/changelog.txt: one entry per line, a date then what changed (HTML allowed)."""
    entries = []
    for line in (CONTENT / "changelog.txt").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        date, _, text = line.partition(" ")
        try:
            entries.append((dt.date.fromisoformat(date), text.strip()))
        except ValueError:
            print(f"warning: changelog line doesn't start with a date: {line!r}", file=sys.stderr)
    return sorted(entries, key=lambda e: e[0], reverse=True)


def whats_new(entries, n: int = 3) -> str:
    if not entries:
        return ""
    rows = "\n".join(f"    <dt>{date_dmy(d)}</dt>\n    <dd>{text}</dd>" for d, text in entries[:n])
    return f'<div class="note">\n  <dl>\n{rows}\n  </dl>\n</div>\n<p><a href="changelog.html">Full changelog</a></p>'


def build_changelog(entries) -> None:
    blocks, year = [], None
    for d, text in entries:
        if d.year != year:
            if year:
                blocks.append("</dl>\n</section>")
            year = d.year
            blocks.append(f'<section id="y{year}">\n<h2>{year}</h2>\n<dl class="log">')
        blocks.append(f"  <dt>{date_dmy(d)}</dt>\n  <dd>{text}</dd>")
    if year:
        blocks.append("</dl>\n</section>")
    side = """<h3>About this page</h3>
<p>Everything that has changed on the site, newest first: new pages, fixes, and the odd piece of news.</p>
<p>Daily arXiv picks and project updates aren't listed here; they have their own pages.</p>"""
    page("changelog.html", "", "Changelog", "Changelog", "What's changed on this site",
         "\n".join(blocks) or '<p class="none">Nothing yet.</p>', side)


def build_sitemap(projects, writings, days, curios=()) -> None:
    def ul(items):
        return '<ul class="plain">\n' + "\n".join(f"  <li>{i}</li>" for i in items) + "\n</ul>"
    main_pages = ul([f'<a href="{href}">{label}</a>' for _, href, label in NAV])
    proj_items = []
    for p in projects:
        posts = "".join(f'\n    <li><a href="posts/{q["slug"]}.html">{esc(q["title"])}</a> '
                        f'<span class="quiet">{date_dmy(q["date"])}</span></li>' for q in p["posts"])
        proj_items.append(f'<a href="projects/{p["slug"]}.html">{esc(p["name"])}</a>'
                          + (f'\n  <ul class="plain">{posts}\n  </ul>' if posts else ""))
    writ = ul([f'<a href="writings/{esc(w["file"])}">{esc(w["title"])}</a> '
               f'<span class="quiet">{esc(w["kind"].lower())}, {w["date"]:%Y}</span>' for w in writings])
    arx = ul([f'<a href="archive/{d["date"]}.html">{esc(long_date(d["day"]))}</a>' for d in days])
    meta = ul(['<a href="zoo.html">Particle zoo</a>',
               '<a href="collection.html">Collection</a>' + (f' <span class="quiet">{len(curios)} item{"s" if len(curios) != 1 else ""}</span>' if curios else ""),
               '<a href="site.html">About this site</a>', '<a href="changelog.html">Changelog</a>',
               '<a href="sitemap.html">Site map</a>', '<a href="rss.xml">RSS feed of project updates</a>'])
    main = f"""<section id="main-pages">
<h2>Main pages</h2>
{main_pages}
</section>

<section id="projects">
<h2>Projects and notes</h2>
{ul(proj_items)}
</section>

<section id="writings">
<h2>Writings</h2>
{writ}
</section>

<section id="arxiv">
<h2>arXiv daily, every day so far</h2>
{arx}
</section>

<section id="about-site">
<h2>Odds and ends</h2>
{meta}
</section>"""
    side = "<h3>About this page</h3>\n<p>Every page on the site, in one place. It's rebuilt automatically whenever the site changes.</p>"
    page("sitemap.html", "", "Site map", "Site map", "Every page on this site", main, side)


# ---------------------------------------------------------------- main

def main() -> int:
    global STAMP
    if OUT.exists():
        shutil.rmtree(OUT)
    shutil.copytree(STATIC, OUT)

    days = load_days()
    kinds, writings = load_writings()
    projects, posts = load_projects()
    changes = load_changelog()
    curio_kinds, curios = load_collection()
    hadrons = load_hadrons()
    today_hadron = hadron_of_the_day(hadrons, dt.date.today())
    STAMP = f"Updated {short_date(dt.date.today())}"

    build_arxiv(days)
    build_writings(kinds, writings)
    build_projects(projects, posts)
    build_rss(posts)
    build_changelog(changes)
    build_collection(curio_kinds, curios)
    build_zoo(hadrons, today_hadron)
    build_sitemap(projects, writings, days, curios)

    snippet = (f'<a href="{SITE["url"]}/"><img src="{SITE["url"]}/img/button.png" '
               f'width="88" height="31" alt="{SITE["name"]}"></a>')
    inserts = {
        "arxiv-picks": arxiv_picks(days),
        "recently": recently(posts, writings),
        "recent-writings": recent_writings(writings),
        "whats-new": whats_new(changes),
        "latest-find": latest_find(curios),
        "hadron": hadron_card(today_hadron, len(hadrons)),
        "stray-hadron": stray_hadron(today_hadron, dt.date.today(),
                                     hadrons.index(today_hadron) + 1 if today_hadron else 0, len(hadrons)),
        "geiger": geiger_widget(),
        "scripts-note": scripts_note(),
        "scripts-fact": "GoatCounter, for the visitor counter" if SITE.get("goatcounter", "").strip() else "None in the pages",
        "button-code": f'<pre class="code">{esc(snippet)}</pre>',
    }
    # hand-written pages: (file in content/, key in the main menu)
    for name, key in (("index.html", "home"), ("about.html", "about"), ("links.html", "links"),
                      ("site.html", ""), ("404.html", "")):
        meta, side, main_html = read_fragment(name)
        for k, v in inserts.items():
            side, main_html = insert(side, k, v), insert(main_html, k, v)
        root = None
        if name == "404.html":  # shown at any address, so every link must be absolute
            root = SITE["url"].rstrip("/") + "/"
            side, main_html = rebase(side, root), rebase(main_html, root)
        page(name, key, meta.get("title", SITE["name"]), meta.get("heading", SITE["name"]),
             meta.get("subheading", ""), main_html, side, root=root,
             description=meta.get("description") or (SITE.get("description") if name == "index.html" else None))

    n = sum(1 for _ in OUT.rglob("*.html"))
    print(f"Built {n} pages into {OUT.relative_to(ROOT)}/ ({len(days)} arXiv days, "
          f"{len(posts)} posts, {len(writings)} writings, {len(changes)} changelog entries).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
