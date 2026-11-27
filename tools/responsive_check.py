#!/usr/bin/env python3
"""Load every page at every width and report what does not fit.

    python3 -m http.server 8190 &
    python3 tools/responsive_check.py

Three things, on each page at each width:

  1. Does the DOCUMENT scroll sideways. This is the one that matters.
     A page wider than the window is always a bug and never an
     intention, and it is close to invisible while developing: the
     window is already the right size, and the thing causing it is
     usually off screen.
  2. Is any text clipped by a box that is not a scroller.
  3. Is any control under 24x24, which is WCAG 2.2 SC 2.5.8. Links
     inside a sentence are exempt by the Inline exception and are
     reported separately, because they will always be there.

It needs a browser, which is why it is here and not in
tools/test_build.py -- that suite reads files and this one has to lay
a page out. Same dependency as the capture harness:

    pip install playwright        # drives the installed Chrome

Three real bugs came out of the first run, all of them invisible at
the width this site was built at:

  - The work index switched to its six-column row at 761px, where the
    description column is 97px and the line wraps to seven. Every
    tablet was on the wrong side of it.
  - A .visually-hidden label on the last app tile escaped the shelf's
    overflow-x:auto, because nothing inside the shelf was positioned,
    and gave a 320px phone 23px of horizontal scroll.
  - The hook's cursor is placed in pixels measured at load, so
    resizing the window during the first four seconds left it 600px
    past the right edge, with the document grown to match.
"""
import asyncio
import sys

BASE = "http://localhost:8190"
PAGES = ["/index.html", "/about.html", "/404.html",
         "/projects/instadeep.html", "/projects/steer.html",
         "/projects/konnect.html", "/projects/groupado.html"]
# Either side of every breakpoint in assets/styles.css, plus the
# common device widths and one that is wider than the layout's cap.
WIDTHS = [320, 340, 360, 375, 390, 400, 401, 414, 430, 480, 540, 559, 560,
          600, 639, 640, 700, 760, 768, 800, 820, 860, 899, 900, 960, 999,
          1000, 1024, 1099, 1100, 1280, 1366, 1440, 1600, 1920, 2560]

PROBE = r"""() => {
  const de = document.documentElement, vw = de.clientWidth;
  const path = el => {
    let p = el.tagName.toLowerCase();
    if (el.id) return p + '#' + el.id;
    const c = (el.className || '').toString().trim().split(/\s+/).filter(Boolean);
    return c.length ? p + '.' + c.slice(0, 2).join('.') : p;
  };
  const scrolls = el => {
    for (let n = el.parentElement; n && n !== de; n = n.parentElement) {
      const o = getComputedStyle(n).overflowX;
      if (o === 'hidden' || o === 'auto' || o === 'scroll' || o === 'clip') return true;
    }
    return false;
  };
  const out = { over: de.scrollWidth - vw, blame: [], clipped: [], small: [] };
  if (out.over > 0) {
    // Walk down, hiding one subtree at a time and keeping whichever
    // branch makes the document narrower. The element that survives
    // to the bottom is the one doing it.
    let node = document.body;
    for (let d = 0; d < 14; d++) {
      let hit = null;
      for (const child of Array.from(node.children)) {
        const was = child.style.display;
        child.style.display = 'none';
        if (de.scrollWidth < vw + out.over) hit = child;
        child.style.display = was;
        if (hit) break;
      }
      if (!hit) break;
      out.blame.push(path(hit));
      node = hit;
    }
  }
  for (const el of document.querySelectorAll('h1,h2,h3,h4,p,li,a,button,td,th,dt,dd')) {
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.position === 'fixed') continue;
    if (cs.overflowX !== 'visible' && cs.overflowX !== 'hidden') continue;
    if (el.scrollWidth > el.clientWidth + 2 && el.clientWidth > 0 && !scrolls(el))
      out.clipped.push(path(el) + ' ' + el.scrollWidth + ' in ' + el.clientWidth);
  }
  if (vw <= 768) {
    for (const el of document.querySelectorAll('a[href],button,input,select,summary')) {
      const cs = getComputedStyle(el);
      if (cs.display === 'none' || cs.visibility === 'hidden') continue;
      const r = el.getBoundingClientRect();
      if (!r.width || !r.height || (r.width >= 24 && r.height >= 24)) continue;
      const par = el.parentElement;
      const inline = cs.display.indexOf('inline') === 0 && par &&
        par.textContent.trim().length > el.textContent.trim().length + 3;
      out.small.push({ el: path(el), size: Math.round(r.width) + 'x' + Math.round(r.height),
                       text: (el.textContent || '').trim().slice(0, 28), inline });
    }
  }
  return out;
}"""


async def main(resize_too=True):
    from playwright.async_api import async_playwright
    overflow, clipped, small, inline = [], [], {}, {}
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="chrome", headless=True,
                                          args=["--hide-scrollbars"])
        ctx = await browser.new_context(viewport={"width": 1280, "height": 900})
        page = await ctx.new_page()
        for path in PAGES:
            await page.goto(BASE + path, wait_until="networkidle", timeout=60_000)
            # The hook animation owns the hero for four seconds and
            # measures it in pixels; let it finish before measuring.
            await page.wait_for_timeout(4600)
            for w in WIDTHS:
                await page.set_viewport_size({"width": w, "height": 900})
                await page.wait_for_timeout(110)
                r = await page.evaluate(PROBE)
                if r["over"] > 0:
                    overflow.append((path, w, r["over"], " > ".join(r["blame"][-3:])))
                for c in r["clipped"]:
                    clipped.append((path, w, c))
                for s in r["small"]:
                    where = inline if s["inline"] else small
                    where.setdefault((s["el"], s["size"], s["text"]), []).append(w)
        await browser.close()

    print("%d pages x %d widths" % (len(PAGES), len(WIDTHS)))
    print("\nHORIZONTAL OVERFLOW  (%d)" % len(overflow))
    for path, w, over, blame in overflow:
        print("  %-28s %5dpx  +%-4d  %s" % (path, w, over, blame))
    print("\nCLIPPED TEXT  (%d)" % len(clipped))
    for row in clipped[:20]:
        print("  %-28s %5dpx  %s" % row)
    print("\nCONTROLS UNDER 24px, NOT INLINE IN A SENTENCE  (%d)" % len(small))
    for (el, size, text), ws in sorted(small.items()):
        print("  %-24s %-9s %-28s at %d widths" % (el, size, text, len(ws)))
    # Exempt, but listed so the exemption stays a decision: if one of
    # these stops being a link inside a sentence, it needs 24x24.
    print("\n  (inline in a sentence, exempt under SC 2.5.8: %d)" % len(inline))
    for (el, size, text), ws in sorted(inline.items()):
        print("    %-22s %-9s %s" % (el, size, text))
    return 1 if (overflow or clipped or small) else 0


if __name__ == "__main__":
    try:
        import playwright  # noqa: F401
    except ImportError:
        sys.exit("needs playwright: pip install playwright")
    sys.exit(asyncio.run(main()))
