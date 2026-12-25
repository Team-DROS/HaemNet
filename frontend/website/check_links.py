"""Fail if any internal link or asset in the static site points nowhere.

Run from the repo root:  python frontend/website/check_links.py
Checks every href/src that starts with "/" against the files under src/ (a clean URL
such as /about is valid when src/pages/about.html exists, as on Cloudflare Pages), and
that sitemap.xml lists only real pages. It also fails on mismatched structural tags (for example
an <ol> closed with </ul>), which browsers forgive but screen readers do not, on inline scripts and
styles, which the site's security policy blocks, and on search-engine data that does not match the page.
"""

import html as html_text
import json
import re
import sys
import tempfile
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).parent
SRC = ROOT / "src"


def exists(url: str) -> bool:
    path = url.split("#")[0].split("?")[0]
    if path == "/":
        return (SRC / "pages" / "index.html").is_file()
    relative = path.lstrip("/")
    return (SRC / relative).is_file() or (SRC / "pages" / f"{relative}.html").is_file()


# Tags the pages always close explicitly. Checking only these avoids false alarms from
# tags HTML lets you leave open, such as <p> and <li>.
STRUCTURAL = {"ol", "ul", "main", "section", "nav", "header", "footer", "div", "form", "table"}


class TagBalance(HTMLParser):
    """Collect places where a structural tag is closed by the wrong tag, or never closed."""

    def __init__(self):
        super().__init__()
        self.stack, self.errors = [], []

    def handle_starttag(self, tag, attrs):
        if tag in STRUCTURAL:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if tag not in STRUCTURAL:
            return
        if self.stack and self.stack[-1] == tag:
            self.stack.pop()
        else:
            opened = self.stack[-1] if self.stack else "nothing"
            self.errors.append(f"</{tag}> closes <{opened}> (line {self.getpos()[0]})")

    def close(self):
        super().close()
        self.errors.extend(f"<{tag}> is never closed" for tag in self.stack)


def tag_problems(html: str) -> list:
    parser = TagBalance()
    parser.feed(html)
    parser.close()
    return parser.errors


def policy_problems(html: str) -> list:
    """The Content-Security-Policy allows files from the site only, so inline code silently does nothing."""
    found = [f"inline {name} attribute" for name in re.findall(r"<[^>]*\s(style|on[a-z]+)=", html)]
    if "<style" in html:
        found.append("inline <style>")
    for attributes in re.findall(r"<script([^>]*)>", html):
        if "src=" not in attributes and "application/ld+json" not in attributes:
            found.append("inline <script>")
    return [f"{item} is blocked by the security policy" for item in found]


def structured_data_problems(html: str) -> list:
    """JSON-LD must parse, and every FAQ answer given to search engines must be on the page word for word."""
    found = []
    body = html.partition("<body")[2]
    visible = " ".join(html_text.unescape(re.sub(r"<[^>]+>", "", body)).split())
    for block in re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, re.S):
        try:
            data = json.loads(block)
        except ValueError as error:
            found.append(f"structured data is not valid JSON ({error})")
            continue
        for item in data.get("@graph", [data]):
            for question in item.get("mainEntity", []) if item.get("@type") == "FAQPage" else []:
                for text in (question["name"], question["acceptedAnswer"]["text"]):
                    if text not in visible:
                        found.append(f"FAQ text for search engines is not on the page: {text[:60]}")
    return found


problems = []
for page in [*SRC.glob("pages/*.html"), SRC / "404.html"]:
    html = page.read_text(encoding="utf-8")
    for url in re.findall(r'(?:href|src)="(/[^"]*)"', html):
        if not exists(url):
            problems.append(f"{page.relative_to(ROOT)}: broken link {url}")
    if not re.search(r"<title>[^<]{5,}</title>", html) or 'name="description"' not in html:
        problems.append(f"{page.relative_to(ROOT)}: missing title or description")
    problems.extend(f"{page.relative_to(ROOT)}: {message}" for message in tag_problems(html))
    for message in policy_problems(html) + structured_data_problems(html):
        problems.append(f"{page.relative_to(ROOT)}: {message}")
    if len(re.findall(r"<h1[ >]", html)) != 1:
        problems.append(f"{page.relative_to(ROOT)}: needs exactly one h1")

for loc in re.findall(r"<loc>https?://[^/]+(/[^<]*)</loc>", (SRC / "sitemap.xml").read_text(encoding="utf-8")):
    if not exists(loc):
        problems.append(f"sitemap.xml lists a missing page: {loc}")

# The build rewrites the source pages' addresses (haemnet.in, app.haemnet.in) to the configured ones.
# Build with sentinel addresses: nothing may still point at the source domain, the key tags must carry
# the new ones, and building with the source addresses themselves must reproduce the source exactly.
sys.path.insert(0, str(ROOT))
import build_cloudflare  # noqa: E402

with tempfile.TemporaryDirectory() as tmp:
    out = Path(tmp) / "dist"
    site, dashboard = "https://site.example", "https://dashboard.example"
    build_cloudflare.build(out, site_url=site, dashboard_url=dashboard)
    for built in out.glob("*"):
        if built.suffix in build_cloudflare.TEXT_FILES and "haemnet.in" in built.read_text(encoding="utf-8"):
            problems.append(f"build: {built.name} still points at haemnet.in")
    index = (out / "index.html").read_text(encoding="utf-8")
    if f'rel="canonical" href="{site}"' not in index:
        problems.append("build: index.html canonical link does not use SITE_URL")
    if f"{dashboard}/register" not in (out / "for-hospitals.html").read_text(encoding="utf-8"):
        problems.append("build: for-hospitals.html register link does not use DASHBOARD_URL")
    if f"{site}/how-it-works" not in (out / "sitemap.xml").read_text(encoding="utf-8"):
        problems.append("build: sitemap.xml does not use SITE_URL")
    if f"Sitemap: {site}/sitemap.xml" not in (out / "robots.txt").read_text(encoding="utf-8"):
        problems.append("build: robots.txt Sitemap line does not use SITE_URL")

    same = Path(tmp) / "same"
    build_cloudflare.build(same, site_url=build_cloudflare.SOURCE_SITE_URL, dashboard_url=build_cloudflare.SOURCE_DASHBOARD_URL)
    for source in [*SRC.glob("pages/*.html"), SRC / "404.html", SRC / "robots.txt", SRC / "sitemap.xml"]:
        if (same / source.name).read_text(encoding="utf-8") != source.read_text(encoding="utf-8"):
            problems.append(f"build: {source.name} changes even with the source addresses")

for bad in ("http://example.com", "https://x.com/path", "haemnet.in", ""):
    try:
        build_cloudflare.clean_url("SITE_URL", bad)
        problems.append(f"build: clean_url accepted {bad!r}")
    except SystemExit:
        pass

print("\n".join(problems) if problems else "website links OK")
sys.exit(1 if problems else 0)
