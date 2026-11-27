#!/usr/bin/env python3
"""Render an app's own mark into the 256px tile the shelf wants.

    python3 tools/app-capture/icon.py jolli ../Jolli/1-Brandbook/logo/favicon.svg
    python3 tools/app-capture/icon.py vellum tools/app-capture/icons/vellum.html

Writes site/apps/<slug>-icon.png: 256x256, transparent outside the
artwork, so an icon with rounded corners keeps them on either theme.

The source is the app's own file -- its logo, its favicon, its sprite --
not a drawing of one. Where an app has no mark at all, the honest tile
is a monogram set in that app's own typeface and colour, kept here as a
small HTML file next to this script so it can be rebuilt and argued
with. The shelf already falls back to a monogram in the site's type when
there is no icon file; this is the same idea, in the app's voice.

Needs playwright and the installed Chrome (see record.py).
"""
import asyncio
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
OUT = os.path.join(ROOT, "site", "apps")
SIZE = 256

PAGE = """<!doctype html><meta charset="utf-8">
<style>
  html,body{margin:0;height:100%%;background:transparent}
  body{display:grid;place-items:center}
  #art{width:%(size)dpx;height:%(size)dpx;display:grid;place-items:center}
  #art > svg{width:100%%;height:100%%;display:block}
</style>
<div id="art">%(art)s</div>"""


async def render(art, dest, wait_fonts):
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="chrome", headless=True)
        page = await browser.new_page(viewport={"width": SIZE, "height": SIZE})
        await page.set_content(PAGE % {"size": SIZE, "art": art}, wait_until="load")
        if wait_fonts:
            await page.evaluate("document.fonts.ready")
            await page.wait_for_timeout(600)
        await page.locator("#art").screenshot(path=dest, omit_background=True)
        await browser.close()


def main(argv):
    if len(argv) != 2:
        sys.exit(__doc__)
    slug, src = argv
    if not os.path.isfile(src):
        sys.exit("no such file: %s" % src)
    with open(src, encoding="utf-8") as fh:
        art = fh.read()
    # An .html source brings its own page; an .svg is dropped into ours.
    if src.endswith(".html"):
        page_src, art = art, None
    dest = os.path.join(OUT, "%s-icon.png" % slug)
    if art is None:
        asyncio.run(render_html(page_src, dest))
    else:
        asyncio.run(render(art, dest, wait_fonts=False))
    print("%s  %d bytes" % (os.path.relpath(dest, ROOT), os.path.getsize(dest)))


async def render_html(html, dest):
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="chrome", headless=True)
        page = await browser.new_page(viewport={"width": SIZE, "height": SIZE})
        await page.set_content(html, wait_until="networkidle")
        await page.evaluate("document.fonts.ready")
        await page.wait_for_timeout(700)
        await page.locator("#art").screenshot(path=dest, omit_background=True)
        await browser.close()


if __name__ == "__main__":
    main(sys.argv[1:])
