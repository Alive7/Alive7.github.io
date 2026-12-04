# Personal homepage

A 'hand-written' HTML/CSS homepage: a home page, an About page, a daily page of
new arXiv papers, a project log, a shelf of LaTeX writings, and a links page,
plus a changelog, site map, 404 page and an "about this site" page. A small Python script puts the pages together, and GitHub Actions
publishes the site to GitHub Pages and refreshes the arXiv page every weekday
night.

## Where things live

```
content/
  index.html          the home page: a short welcome plus what's new (hand-written HTML)
  about.html          bio, research, papers and talks, contact (hand-written HTML)
  links.html          the Cool websites page (hand-written HTML)
  site.html           "About this site": how it's made, credits, link button
  404.html            shown for any address that doesn't exist
  changelog.txt       one line per change to the site; the newest 3 show on Home
  collection.toml     quiz results, stamps, blinkies, buttons; the newest shows on Home
  hadrons.toml        the hadron of the day and the particle zoo page
  projects.toml       your projects: name, kind, status, start date, summary
  posts/*.md          project updates and standalone notes, one Markdown file each
  writings.toml       your PDFs: title, kind, date, topics, abstract
static/
  style.css           all the styling; colours are set once at the top
  favicon.png/.ico    the browser-tab icon
  img/                banner, 88x31 button, link-preview picture, pictures for posts
  writings/           the PDFs themselves, plus any .tex sources
templates/base.html   the banner, menus and footer shared by every page
config.toml           arXiv: categories, people to follow, keywords and weights
site.toml             your name, the site's address, a one-line description, footer note
data/arxiv/           one saved file per arXiv day (written by the nightly job)
scripts/
  build.py            builds the whole site into _site/
  update.py           reads arXiv and saves the day's picks to data/arxiv/
  make_banner.py      redraws the banner, button, favicon and preview (needs numpy)
sample/               invented arXiv feeds for trying update.py offline
private/              yours only: git ignores it, so it is never pushed or public
                      (holds the other banner designs and their drawing code)
```

The main menu is defined once, in `NAV` near the top of `scripts/build.py`.
The footer row (About this site, Changelog, Site map, RSS) is in
`templates/base.html`. The site map is made automatically.
The strip of links under the menu is made automatically from each page's
`<section id="..."><h2>...</h2>` headings, so adding a section adds a link.

## Day-to-day

**Post a project update.** Add a file to `content/posts/`, named with the date
and a few words, such as `2026-12-10-motor-tuning.md`:

```
title: A motor for the tuning capacitor
date: 2026-12-10
project: shortwave-loop
---
Normal Markdown from here on. Pictures go in static/img/projects/ and are
written like this:

![What the picture shows](img/projects/motor.png)
```

`project` must match a `slug` in `content/projects.toml`. To start a new
project, add a `[[project]]` block there. Leave the `project:` line out for a
standalone note; those are collected on their own Notes page.

**Add something to the collection.** Paste the code a site gives you into a new
`[[item]]` block in `content/collection.toml`, with a kind, a caption and the
date. Pictures are switched to https automatically so browsers don't block
them. To keep your own copy instead, save it in `static/img/collection/` and
use `image = "img/collection/name.gif"`.

**Add a hadron.** Add a `[[hadron]]` block to `content/hadrons.toml`. It joins
the particle zoo page and the daily rotation, which reshuffles every year.

**Switch on the Geiger counter.** Sign up for a free account at
goatcounter.com, turn on "Allow adding visitor counts on your website" in its
settings, and put your site code in `goatcounter` in `site.toml`. Until then
the counter on Home reads "Detector off".

**Log a change to the site.** Add a line at the top of `content/changelog.txt`:
the date, a space, then what changed.

**Add a writing.** Copy the PDF (and its `.tex`, if you want to share the
source) into `static/writings/`, then add a `[[writing]]` block to
`content/writings.toml`. The page count, file size and the dithered picture of
the first page are made automatically.

**Edit a hand-written page.** Edit the file in `content/` (`index.html`,
`about.html`, `links.html`, `site.html` or `404.html`). Each has three parts: a few `<!-- key: value -->` lines
for the banner, the sidebar after `<!-- side -->`, and the main column after
`<!-- main -->`. Comments like `<!-- insert: arxiv-picks -->` are filled in by
the build: keep them where you want that content to appear.

Commit and push; the site rebuilds itself in a minute or two.

## Put it online

1. Create a repository on GitHub. Name it `<your-username>.github.io` for the
   site to live at `https://<your-username>.github.io`.
2. Set `url` in `site.toml` to that address, exactly. The 404 page and
   link previews depend on it.
3. Push these files to the `main` branch.
4. In the repository, open **Settings > Pages** and set **Source** to
   **GitHub Actions**.
5. Open the **Actions** tab, choose **Build and publish the site**, and click
   **Run workflow**.

## Preview on your computer

```
pip install -r requirements.txt
python scripts/build.py
```

Then open `_site/index.html` in a browser. To try the arXiv script without
going online: `python scripts/update.py --feed-file sample/2026-12-02.xml --force`.

## Before going live

Delete the sample content: `data/arxiv/*.json`, `content/posts/*.md`, the PDFs
in `static/writings/`, the pictures in `static/img/projects/`, and the entries
in `content/projects.toml` and `content/writings.toml`. Change `BUTTON_TEXT`
in `scripts/make_banner.py` to your name and run it to redraw the button.

## Notes

- The site rebuilds every night so the hadron of the day changes. arXiv posts
  no new listings at weekends or on some holidays; on those nights the arXiv
  page simply stays as it was.
- GitHub pauses scheduled workflows in public repositories after 60 days
  without commits. The nightly arXiv commits keep it active, but if it ever
  stops, re-enable it from the Actions tab.
- The project log has an RSS feed at `/rss.xml`.
