"""Build the Cloudflare Pages output for the public website.

Cloudflare Pages settings:
  Root directory:         frontend/website
  Build command:          python3 build_cloudflare.py
  Build output directory: dist

The source keeps pages in src/pages/. Cloudflare serves clean URLs only for files at the
output root (about.html becomes /about, index.html becomes /), so this script flattens the
pages into dist/ and writes the security headers file. The source files are not changed.

Addresses: the source pages are written for the future domain (haemnet.in, app.haemnet.in). While
that domain is not owned, the build rewrites those two addresses to the ones that work today, so the
canonical links, the social preview image, the sitemap and the "Register your hospital" buttons all
point somewhere real. Override them in the Cloudflare Pages project (Settings > Variables):

  SITE_URL       public address of this website   (default https://haemnet.pages.dev)
  DASHBOARD_URL  address of the hospital dashboard (default https://haemnet-dashboard.onrender.com)

When the domain is bought, set them to https://haemnet.in and https://app.haemnet.in and redeploy.
"""

import os
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).parent
SRC = ROOT / "src"
DIST = ROOT / "dist"

# What the source pages say, and what they are built to say by default.
SOURCE_SITE_URL = "https://haemnet.in"
SOURCE_DASHBOARD_URL = "https://app.haemnet.in"
DEFAULT_SITE_URL = "https://haemnet.pages.dev"
DEFAULT_DASHBOARD_URL = "https://haemnet-dashboard.onrender.com"
TEXT_FILES = {".html", ".xml", ".txt"}

# The site loads no external fonts or scripts apart from Cloudflare Turnstile, and has no
# inline scripts or styles, so the policy can be strict. connect-src allows any HTTPS API
# because the contact form posts to the backend URL set in src/assets/site-config.js.
HEADERS = """\
/*
  X-Content-Type-Options: nosniff
  X-Frame-Options: DENY
  Referrer-Policy: strict-origin-when-cross-origin
  Strict-Transport-Security: max-age=31536000; includeSubDomains
  Permissions-Policy: camera=(), microphone=(), geolocation=()
  Content-Security-Policy: default-src 'self'; script-src 'self' https://challenges.cloudflare.com; style-src 'self'; img-src 'self' data:; font-src 'self'; frame-src https://challenges.cloudflare.com; connect-src 'self' https:; frame-ancestors 'none'; base-uri 'self'; form-action 'self' mailto:

/assets/*
  Cache-Control: public, max-age=3600, must-revalidate

/assets/site.webmanifest
  Content-Type: application/manifest+json
"""


def clean_url(name: str, value: str) -> str:
    """An https origin with no path, or a clear error: a typo here would break every link."""
    value = value.strip().rstrip("/")
    if not re.fullmatch(r"https://[A-Za-z0-9.-]+(:\d+)?", value):
        raise SystemExit(f"{name} must look like https://example.com (no path), got {value!r}")
    return value


def localise(text: str, site_url: str, dashboard_url: str) -> str:
    """Point the source pages' addresses at the configured ones."""
    return text.replace(SOURCE_DASHBOARD_URL, dashboard_url).replace(SOURCE_SITE_URL, site_url)


def build(dist: Path = DIST, site_url: str | None = None, dashboard_url: str | None = None) -> int:
    """Write the site into `dist` and return the number of pages built."""
    site_url = clean_url("SITE_URL", site_url or os.environ.get("SITE_URL") or DEFAULT_SITE_URL)
    dashboard_url = clean_url(
        "DASHBOARD_URL", dashboard_url or os.environ.get("DASHBOARD_URL") or DEFAULT_DASHBOARD_URL
    )
    if dist.exists():
        shutil.rmtree(dist)
    dist.mkdir(parents=True)
    pages = sorted((SRC / "pages").glob("*.html"))
    for page in [*pages, SRC / "404.html", SRC / "robots.txt", SRC / "sitemap.xml"]:
        text = localise(page.read_text(encoding="utf-8"), site_url, dashboard_url)
        (dist / page.name).write_text(text, encoding="utf-8")
    shutil.copytree(SRC / "assets", dist / "assets")
    (dist / "_headers").write_text(HEADERS, encoding="utf-8")
    return len(pages)


def main() -> None:
    pages = build()
    print(f"Built {pages} pages into {DIST.relative_to(ROOT.parent.parent)}")


if __name__ == "__main__":
    main()
