#!/usr/bin/env python3
"""Static site generator for Abdou Yaackoubi's portfolio.

Reads site.json, tokens.json and projects/*/content.json, then writes plain
HTML to disk. There is no runtime data fetching: fetch() is blocked on
file:// in Chrome, so everything is baked in at build time.

Internal links are extensionless -- /work, /about, /contact -- which a host
resolves and a filesystem does not. So each page still RENDERS completely
from file://, but navigating between them now needs a server. That is the
price of the clean URLs and it was paid deliberately.

    python3 build.py

Outputs index.html and work.html (identical; /work is the canonical of the
pair), about.html, contact.html, projects/<slug>.html and assets/tokens.css.

The FILES keep their .html suffix -- that is what GitHub Pages needs on disk
in order to serve /work, /about, /contact and /projects/<slug>. No internal
link, canonical or sitemap entry carries the suffix.
"""

import datetime
import html
import json
import os
import re
import struct
import zlib
from pathlib import Path

ROOT = Path(__file__).parent.resolve()
SITE = json.loads((ROOT / "site.json").read_text(encoding="utf-8"))
TOKENS = json.loads((ROOT / "tokens.json").read_text(encoding="utf-8"))

# Fields rendered in the facts table, in order.
FACTS = ["role", "client", "year", "duration", "team", "status"]


# ─────────────────────────────────────────── helpers

def e(text):
    """Escape for HTML text/attribute context."""
    return html.escape(str(text if text is not None else ""), quote=True)


def is_todo(value):
    """BUILD.md: skip any field whose value starts with TODO."""
    return isinstance(value, str) and value.strip().startswith("TODO")


def usable(value):
    return bool(value) and not is_todo(value)


def page_format(project):
    """Which template tier a project page renders at.

    "highlights" pages show cover, summary, images, metrics and links and
    skip the process narrative. The prose stays in content.json -- it is not
    rendered, so promoting a project back to a full case study is a matter of
    deleting one field.

    This replaces `category` as the tier signal. `category` claimed to drive
    homepage grouping, but site.json's slug arrays have always been the real
    source of that, and the two drifted: Fissa3 and Groupado are
    "case-study" yet belong in the Tier-2 band, and Fixerloop was mislabelled
    "project" while carrying the fullest write-up in the set.
    """
    return project.get("format") or "case-study"


def content_updated():
    """When the content last changed, as (iso_date, "Month YYYY").

    Stamped from the newest mtime across the JSON sources rather than from
    the clock, so rebuilding without editing anything does not bump the date
    and produce a diff that claims a change nobody made.

    Caveat: a fresh `git clone` sets every mtime to checkout time, so a build
    run straight after cloning would read "today". The generated HTML is
    committed, so the date visitors see is the one stamped on the machine
    where the edit actually happened.
    """
    sources = [ROOT / "site.json", ROOT / "tokens.json"]
    sources += sorted((ROOT / "projects").glob("*/content.json"))
    newest = max(p.stat().st_mtime for p in sources if p.is_file())
    stamp = datetime.date.fromtimestamp(newest)
    return stamp.isoformat(), stamp.strftime("%B %Y")


def page_description(key):
    """The <meta name="description"> for one page.

    This is not decoration. Google prints it under the link, and
    LinkedIn, Slack and WhatsApp print it on the card when somebody
    pastes the URL into a hiring thread -- which is how most of the
    traffic that matters actually arrives.

    All three pages shared one forty-character string, "Product
    designer. I build what I design.", which is the h1 again and carries
    none of the words anyone searches for. One per page now, keyed in
    site.json.

    The old single string stays as the fallback so a page added without
    an entry still gets something. Project pages never used it: a case
    study writes its own from the study.
    """
    per_page = SITE.get("metaDescriptions") or {}
    return per_page.get(key) or SITE.get("metaDescription") or SITE["title"]


def png_size(path):
    """Intrinsic size of a PNG or JPEG, so <img> can reserve space.

    Named for PNG because that was all the export produced, but the
    portrait is a JPEG and every <img> must carry width/height or the
    page reflows as images load.
    """
    try:
        with open(path, "rb") as fh:
            head = fh.read(24)
            if head[:8] == b"\x89PNG\r\n\x1a\n":
                return struct.unpack(">II", head[16:24])
            if head[:2] == b"\xff\xd8":                 # JPEG: walk to a SOF marker
                fh.seek(2)
                while True:
                    byte = fh.read(1)
                    while byte and byte != b"\xff":
                        byte = fh.read(1)
                    if not byte:
                        return None
                    marker = fh.read(1)
                    while marker == b"\xff":
                        marker = fh.read(1)
                    if not marker:
                        return None
                    if marker[0] in (0xC0, 0xC1, 0xC2, 0xC3):
                        fh.read(3)
                        height, width = struct.unpack(">HH", fh.read(4))
                        return width, height
                    length = struct.unpack(">H", fh.read(2))[0]
                    fh.seek(length - 2, 1)
    except (OSError, struct.error):
        pass
    return None


def _png_pixels(path, step=4):
    """Sparse RGBA sample of a PNG. Yields (r, g, b, a) every `step` pixels.

    Only used by icon_needs_plate(). Interlaced PNGs are not handled; the
    icon pipeline writes progressive files via sips, and an unreadable file
    simply yields nothing, which reads as "no plate".
    """
    try:
        b = path.read_bytes()
        if b[:8] != b"\x89PNG\r\n\x1a\n":
            return
        w, h, depth, ctype, _, _, interlace = struct.unpack(">IIBBBBB", b[16:29])
        if depth != 8 or interlace or ctype not in (0, 2, 4, 6):
            return
        idat = b""
        i = 8
        while i < len(b) - 8:
            ln = struct.unpack(">I", b[i:i + 4])[0]
            if b[i + 4:i + 8] == b"IDAT":
                idat += b[i + 8:i + 8 + ln]
            i += 12 + ln
        raw = zlib.decompress(idat)
        bpp = {0: 1, 2: 3, 4: 2, 6: 4}[ctype]
        stride = w * bpp
        prev = bytearray(stride)
        pos = 0
        for y in range(h):
            f = raw[pos]; pos += 1
            line = bytearray(raw[pos:pos + stride]); pos += stride
            for x in range(stride):          # unfilter: every byte, unavoidably
                a = line[x - bpp] if x >= bpp else 0
                bb = prev[x]
                c = prev[x - bpp] if x >= bpp else 0
                if f == 1:   line[x] = (line[x] + a) & 255
                elif f == 2: line[x] = (line[x] + bb) & 255
                elif f == 3: line[x] = (line[x] + ((a + bb) >> 1)) & 255
                elif f == 4:
                    pa, pb, pc = abs(bb - c), abs(a - c), abs(a + bb - 2 * c)
                    pr = a if (pa <= pb and pa <= pc) else (bb if pb <= pc else c)
                    line[x] = (line[x] + pr) & 255
            if y % step == 0:
                for x in range(0, w, step):
                    o = x * bpp
                    if ctype in (2, 6):
                        yield line[o], line[o + 1], line[o + 2], (line[o + 3] if ctype == 6 else 255)
                    else:
                        g = line[o]
                        yield g, g, g, (line[o + 1] if ctype == 4 else 255)
            prev = line
    except (OSError, struct.error, zlib.error, KeyError):
        return


def _relative_luminance(r, g, b):
    def ch(c):
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def _hex_luminance(value):
    """Relative luminance of a #rrggbb token."""
    h = value.lstrip("#")
    return _relative_luminance(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


#: Read from the token, not restated here. This was once written out as
#: literal bytes, which meant the page background and the value the plate
#: heuristic measures against could drift apart in silence -- and catching a
#: contrast failure nobody can see is the heuristic's entire purpose. The
#: background has since changed from #0A0A0B to #02050C, which is exactly
#: the edit that would have desynchronised them.
PAGE_LUMINANCE = _hex_luminance(TOKENS["color"]["bg"])


def _png_ink(path):
    """Mean luminance of a PNG's opaque pixels, or None if unreadable."""
    total = 0.0
    count = 0
    for r, g, b, a in _png_pixels(path):
        if a > 128:
            total += _relative_luminance(r, g, b)
            count += 1
    return (total / count) if count else None


#: Colour keywords that turn up in vendor SVGs. Anything else named
#: rather than written in hex is rare enough to leave unmeasured.
_SVG_NAMED = {"black": (0, 0, 0), "white": (255, 255, 255),
              "red": (255, 0, 0), "currentcolor": (0, 0, 0)}


def _svg_ink(path):
    """Mean luminance of the colours an SVG declares, or None.

    Reads fill= and stroke= attributes and their style: equivalents,
    skipping `none` and the gradient/pattern references, which name a
    paint server rather than a colour. `currentColor` resolves to the
    page ink, and on this site that is near-black, so it counts dark --
    which is the safe direction: the worst outcome is a plate behind a
    mark that did not need one.
    """
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    vals = re.findall(r'(?:fill|stroke)\s*[:=]\s*"?\s*([^";\s>]+)', text, re.I)
    lums = []
    for v in vals:
        v = v.strip().strip(";").lower()
        if v in ("none", "transparent", "inherit") or v.startswith("url("):
            continue
        if v in _SVG_NAMED:
            lums.append(_relative_luminance(*_SVG_NAMED[v]))
            continue
        m = re.fullmatch(r"#([0-9a-f]{3}|[0-9a-f]{6})", v)
        if not m:
            continue
        h = m.group(1)
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        lums.append(_relative_luminance(*(int(h[i:i + 2], 16) for i in (0, 2, 4))))
    return (sum(lums) / len(lums)) if lums else None


def icon_needs_plate(path, threshold=3.0):
    """True when a mark would disappear against this page's background.

    Decided by measurement, not by hand, because the failure is silent. The
    Framer mark sat on the site at 1.03:1 -- pure black on #02050C, an empty
    chip -- and nobody spotted it until the contrast was actually computed.
    A person swapping an icon will not re-measure; the build will.

    The plate is a light tile behind the mark. It exists because recolouring
    is not available to us: vendor brand terms generally forbid altering the
    mark, so the only thing we may change is what sits behind it.

    Applying it unconditionally is just as wrong in the other direction.
    Measured over the current set against #02050C, four marks need it --
    MCP 1.00:1, Framer 1.03:1, Figma 2.10:1, VWO 2.48:1 -- while Creative
    Cloud (10.33:1), Notion (10.02:1), Miro (9.36:1) and Claude Code
    (6.60:1) are light marks that LOSE most of their contrast ON a white
    plate: Creative Cloud drops to 1.79:1.

    Those figures were re-measured rather than carried across. The previous
    version of this paragraph named MCP as the star example of a light mark,
    at 14.91:1 on the page and 1.20:1 on a plate. mcp.png on disk is now
    100% near-black over all 87 of its opaque pixels and takes a plate, and
    Git was quoted at 12.35:1 where it measures 5.11:1 -- both files were
    swapped at some point and the prose was not. The heuristic had been
    right the whole time; only the commentary rotted, which is the case for
    measuring at build time instead of writing numbers down.

    Averaging luminance over the opaque pixels is deliberately crude. It
    answers "is this mark broadly dark or broadly light", which is the only
    question the plate turns on.

    SVG IS MEASURED TOO, and that is a bug fix rather than a feature.
    _png_pixels decodes PNG and nothing else, so an .svg yielded zero
    samples and fell out of here as False -- never plated, silently.
    The lookup in tool_chips prefers .svg over .png, so dropping a dark
    SVG in this directory was a guaranteed invisible chip, which is the
    exact failure the whole function exists to prevent.

    An SVG has no pixels to average, so the ink is taken from the
    colours it declares: every fill and stroke, weighted equally. That
    is as crude as averaging opaque pixels and answers the same
    question -- broadly dark, or broadly light.
    """
    ink = (_svg_ink(path) if path.suffix.lower() == ".svg"
           else _png_ink(path))
    if ink is None:
        return False
    contrast = (max(ink, PAGE_LUMINANCE) + 0.05) / (min(ink, PAGE_LUMINANCE) + 0.05)
    return contrast < threshold


def tool_chips(tools, depth=0):
    """Render tools as chips, using a real icon when one has been supplied.

    Brand marks are trademarked and are not bundled by default, so an icon
    appears only if assets/tools/<slug>.<ext> exists. Otherwise the chip
    falls back to a monogram set in the site's own type — a hand-redrawn
    logo looks worse than no logo.

    SVG is preferred and tried first, but raster is accepted: vendors ship
    press kits as PNG at least as often, and refusing them meant every
    supplied mark silently fell back to a monogram with no explanation.

    A note on why .tool__icon has a light plate in the CSS. Measured against
    this page's #02050C background, the marks as vendors ship them are:
    MCP 1.00:1, Framer 1.03:1, Figma's app tile 2.10:1, VWO 2.48:1 — the
    first two are literally invisible. The fix is NOT to recolour them; most
    brand terms forbid altering the mark. The plate leaves each mark
    untouched and changes what sits behind it.
    """
    up = "../" * depth
    out = []
    for name in tools:
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
        icon_rel = None
        for ext in ("svg", "png", "webp"):
            if (ROOT / "assets" / "tools" / ("%s.%s" % (slug, ext))).is_file():
                icon_rel = "assets/tools/%s.%s" % (slug, ext)
                break
        if icon_rel:
            cls = "tool__icon"
            if icon_needs_plate(ROOT / icon_rel):
                cls += " tool__icon--plate"
            mark = ('<img class="%s" src="%s%s%s" alt="" '
                    'width="18" height="18" loading="lazy" decoding="async">'
                    % (cls, up, icon_rel, asset_v(icon_rel)))
        else:
            mark = '<span class="tool__mono" aria-hidden="true">%s</span>' % e(name[0])
        out.append('<li class="tool">%s<span class="tool__name">%s</span></li>'
                   % (mark, e(name)))
    return '<ul class="tools">%s</ul>' % "".join(out)


#: Link labels are owner-authored, so match on a keyword inside the label
#: rather than on the whole string. "GitHub" and "Source on GitHub" are both
#: GitHub; "Live site" is deliberately nothing.
LINK_ICONS = ("linkedin", "github", "email", "cv")


def link_icon(label, depth=0, *, slug=None):
    """An <img> for a known link, or "" for anything else.

    Same contract as the tool chips: the icon appears only if the file has
    been supplied, and the plate is decided by measuring the mark rather
    than by hand. Measured against this page at #02050C, all four read as
    shipped -- cv 13.70:1, email 12.79:1, github 9.05:1, linkedin 8.61:1 --
    so none currently takes a plate. GitHub is the interesting one: its
    black disc does vanish into the page and the white Octocat is what
    survives, which is still the mark, so averaging over opaque pixels gives
    the right answer for the wrong-looking reason. Verified on screen.

    Intrinsic dimensions are read from the file, not assumed square: the CV
    mark is a portrait sheet at 29x36 and hardcoding 36x36 would squash it
    or reserve the wrong box and shift the row as it loads.
    """
    if slug is None:
        low = label.lower()
        slug = next((k for k in LINK_ICONS if k in low), None)
        # "CV" is two letters and would match inside ordinary words, so it
        # only counts as its own token.
        if slug is None and "cv" in low.split():
            slug = "cv"
    if not slug:
        return ""
    rel = None
    for ext in ("svg", "png", "webp"):
        if (ROOT / "assets" / "links" / ("%s.%s" % (slug, ext))).is_file():
            rel = "assets/links/%s.%s" % (slug, ext)
            break
    if not rel:
        return ""
    cls = "btn__icon"
    if icon_needs_plate(ROOT / rel):
        cls += " btn__icon--plate"
    size = png_size(ROOT / rel)
    dims = ' width="%d" height="%d"' % size if size else ""
    return ('<img class="%s" src="%s%s%s" alt=""%s loading="lazy" '
            'decoding="async">'
            % (cls, "../" * depth, rel, asset_v(rel), dims))


#: Attributes for a link that leaves the page for a new tab.
#:
#: `noopener` is belt and braces on a same-origin PDF -- every current
#: browser implies it for target="_blank" -- but it is one attribute and it
#: is what the rest of the file already does for outbound links.
#: The one place the booking URL lives, and now the only thing the site
#: knows about Cal: three "Book a call" links point straight at it.
#:
#: It used to be an inline embed at /contact. Cal's free plan renders an
#: attribution bar under the booker that no plan-less setting removes --
#: it is cross-origin, so nothing here can reach it, and hiding it would
#: be dodging the attribution the free tier is paid for with. Worse, the
#: bar renders WHITE in both themes (proven: cssVarsPerTheme reaches the
#: iframe and recolours the slots, and the bar ignores it), so on this
#: page it was a bright slab across a near-black page.
#:
#: Linking out puts the logo on Cal's own page, where it belongs, and
#: takes this site to ZERO third-party requests and zero third-party
#: script -- which is a claim the portfolio case study makes about
#: itself. The cost is one context switch before booking.
#: WHERE BOOKING ACTUALLY GOES. The one place in the repo that names the
#: booking host. Changing provider -- or changing the Cal slug, which is
#: still the ugly generated one -- is this line and nothing else.
BOOKING_URL = "https://cal.com/abdouyaackoubi/intro"

#: ...and what the SITE links to, which is deliberately not the line above.
#:
#: Every "Book a call" on the site points at /call here, a page on this
#: domain that forwards to BOOKING_URL. Three reasons, in order of how
#: much they matter:
#:
#:   * The address is sayable. "abdouyaackoubi.com/call" goes in an email,
#:     a LinkedIn message or out loud; the Cal URL carries a random slug.
#:   * The provider stops being load-bearing. If Cal is replaced, every
#:     link already written down anywhere still works.
#:   * The redirect is one hop and costs nothing, because the page is
#:     static and replaces itself before it can be read.
CALL_PATH = "call/"


def call_href(up=""):
    """The on-site booking URL, relative to a page `up` levels deep."""
    return "%s%s" % (up, CALL_PATH)

NEW_TAB = ' target="_blank" rel="noopener"'

#: ...and the part a sighted visitor gets for free.
#:
#: A new tab is a change of context, and a link that changes context without
#: saying so is the surprise WCAG 3.2.5 is about: the back button no longer
#: goes back, which is disorienting if you cannot see that a tab appeared.
#: The note is in the accessible name and nowhere on screen, because the
#: visual cue is the tab itself.
NEW_TAB_NOTE = '<span class="visually-hidden"> (opens in a new tab)</span>'


def link_btn(label, href, depth=0, *, slug=None, rel_attr="", new_tab=False):
    """A .btn carrying its mark, so the four sites cannot drift apart."""
    attrs = rel_attr + (NEW_TAB if new_tab else "")
    note = NEW_TAB_NOTE if new_tab else ""
    return ('<a class="btn" href="%s"%s>%s<span>%s</span>%s</a>'
            % (e(href), attrs, link_icon(label, depth, slug=slug), e(label), note))


def ask_row(depth=0):
    """The hero's one action: into the work, not into a calendar.

    It used to read "Book a call  or  Copy email", and it was the first
    of FOUR "Book a call" links on this page -- header, hero, ways,
    closing band -- which is the page asking for a meeting four times
    before it has shown one thing that was designed. A CEO reading this
    site said there were too many asks, and counting them proved him
    right: six controls, four of them the same four words.

    The hero now asks for nothing. It points down, at the index, which
    is what somebody who has just read the headline actually wants
    next. The booking link survives twice: under Ways, where naming the
    engagement raises the question, and in the closing band, where five
    case studies have already answered it.

    The copy-email control went with it. That is safe because the two
    remaining asks each carry their own fallback and live region (see
    actions_row), so nothing in enhance.js is left reaching through
    parentNode for a sibling that moved out.

    `depth` is still in the signature and still unused by the href: the
    target is an in-page id, not a path, so it does not change with how
    deep the page sits. Only build_index calls this.

    Smooth scrolling and the landing offset are already handled -- the
    root sets scroll-behavior and #work carries scroll-margin-top for
    the sticky header -- so there is no JavaScript behind this link.
    """
    # NO AVAILABILITY BADGE. "Open to new projects", on a pulsing dot,
    # sat next to the one control on the first screen. Removed at the
    # owner's call, and it goes the same way as the fourth Book a call
    # and the covers: the first screen now says what the work is and
    # points at it, and asks for nothing. Someone reading a portfolio
    # has already guessed that its owner would take the call.
    #
    # The arrow is aria-hidden: "See the work" is the accessible name,
    # and a screen reader reading "See the work down arrow" is worse
    # than one that does not.
    return ('<p class="ask">'
            '<a class="ask__act ask__act--see" href="#work">See the work'
            '<span class="ask__down" aria-hidden="true">\u2193</span></a>'
            '</p>')


def reach_line():
    """The address in plain sight, and what happens after you use it.

    "Copy email" serves the person reading the page. It does nothing for
    the person RELAYING it: the recruiter pasting an address into an
    applicant tracker, or forwarding it to the hiring manager who makes
    the actual call. That person needs the string itself, selectable, on
    the page. The button stays; this is the address it copies, said out
    loud next to it.

    The reply time sits beside it because that is the question being
    asked at this point in the page. Not "can I reach him" -- the three
    controls above answer that -- but "will he answer".
    """
    addr = SITE.get("email", "")
    reply = SITE.get("replyTime", "")
    bits = []
    if usable(addr):
        bits.append('<a class="reach__addr" href="mailto:%s">%s</a>'
                    % (e(addr), e(addr)))
    if usable(reply):
        bits.append('<span class="reach__reply">%s</span>' % e(reply))
    if not bits:
        return ""
    sep = '<span class="reach__sep" aria-hidden="true"> · </span>'
    return '<p class="reach">%s</p>' % sep.join(bits)


def actions_row(depth=0, *, cls="actions"):
    """"Book a call" and "Copy email", the site's only two asks.

    Two places use this -- the homepage's closing line and /about -- and
    the brief for both is "the same component", so it is a function
    rather than two copies of the same markup. The hero is the third ask
    and the one exception; see ask_row for why.

    Book a call is an <a>, not a <button>. It navigates, and a button that
    navigates loses the middle-click, the context menu and the status bar
    for no gain. Copy email is a real <button>, because it acts on the page
    instead of going anywhere.

    It opens a new tab, and says so in its accessible name. Booking is a
    detour, not a destination: sending someone off-site in the tab they
    were reading in means the way back to the work is the back button.

    THREE controls are emitted, not two. The button is the enhanced path;
    the mailto next to it is the fallback, hidden by default and revealed
    in exactly two situations:

      * JavaScript is off      -- the <noscript> rule in head() shows it
      * the Clipboard API is missing -- enhance.js shows it

    Without that, a visitor with no clipboard gets a button that silently
    does nothing, which is worse than the mailto this site shipped before.

    The status span is the aria-live region. It is a sibling rather than
    the button's own text so that the label change ("Copy email" ->
    "Copied") and the announcement are separate: changing a button's label
    while it is focused is not reliably announced on its own.
    """
    addr = SITE.get("email", "")
    book = ('<a class="btn btn--solid" href="%s"%s>Book a call%s</a>'
            % (e(call_href("../" * depth)), NEW_TAB, NEW_TAB_NOTE))
    if not usable(addr):
        return '<div class="%s">%s</div>' % (cls, book)
    return (
        '<div class="%s">'
        '%s'
        '<button class="btn js-copy" type="button" data-copy="%s">'
        'Copy email</button>'
        '<a class="btn js-copy-fallback" href="mailto:%s">Email me</a>'
        '<span class="visually-hidden" role="status" aria-live="polite" data-copy-status></span>'
        '</div>' % (cls, book, e(addr), e(addr)))


def is_phone(size):
    """True for a narrow portrait screenshot, i.e. a phone screen.

    These must not be cropped: cover-fitting a 375x812 screen into a wide
    short tile shows only its top third. They get a denser grid and are
    contained rather than cropped.
    """
    if not size:
        return False
    w, h = size
    return w <= 520 and (w / h) < 0.7


def masked(text):
    """Wrap text so it can slide up from behind a mask.

    The outer span clips; the inner one is what moves. Used on the oversized
    headings only — at that scale a whole-line reveal reads far better than
    a per-character stagger.
    """
    return '<span class="mask"><span class="mask__in">%s</span></span>' % e(text)


def paragraphs(body):
    """Split a body string into <p> blocks on blank lines."""
    out = []
    for chunk in re.split(r"\n\s*\n", (body or "").strip()):
        chunk = chunk.strip()
        if chunk:
            out.append("<p>%s</p>" % e(chunk).replace("\n", "<br>"))
    return "\n        ".join(out)


def load_projects():
    """Every project that is still published, in display order.

    `"published": false` retires one without deleting anything. The folder,
    the content.json, the assets and the _src originals all stay exactly
    where they are; the project simply stops being built, stops appearing
    in either band, stops being linked by the pager and leaves the sitemap.
    Putting it back is one line.

    That matters because retiring is a judgement call that gets revisited.
    The alternative -- deleting the folder -- makes the decision permanent
    and takes the only copy of the originals with it.
    """
    projects = []
    for folder in sorted((ROOT / "projects").iterdir()):
        cfg = folder / "content.json"
        if cfg.is_file():
            data = json.loads(cfg.read_text(encoding="utf-8"))
            if data.get("published") is False:
                continue
            data["_dir"] = folder.name          # e.g. "01-steer"
            projects.append(data)
    projects.sort(key=lambda p: p.get("order", 999))
    return projects


def by_slug(projects):
    return {p["slug"]: p for p in projects}


# ─────────────────────────────────────────── tokens → css

def flatten_tokens(tokens):
    """tokens.json → CSS custom properties.

    color.bgAlt      -> --color-bg-alt
    fontSize.2xl     -> --font-size-2xl
    layout.proseWidth-> --prose-width      (layout keys are un-prefixed)
    """
    alias = {"layout": ""}
    lines = []
    for group, values in tokens.items():
        if group.startswith("_") or not isinstance(values, dict):
            continue
        prefix = alias.get(group, group)
        prefix = re.sub(r"(?<!^)(?=[A-Z])", "-", prefix).lower()
        for key, value in values.items():
            name = re.sub(r"(?<!^)(?=[A-Z])", "-", str(key)).lower()
            var = "--%s-%s" % (prefix, name) if prefix else "--%s" % name
            lines.append("  %s: %s;" % (var, value))
    return lines


def write_tokens_css():
    """tokens.json is the single source of truth; this file is derived.

    DARK IS THE DEFAULT. The overhaul moved the site to a near-black
    software-craft language, so `color` is that set and `colorLight` is the
    alternate. The direction of the override matters: a dark-default site
    that emits light in :root flashes white on every load for the majority
    of visitors, which is the one thing a dark site must not do.

    The canvas is a warm-cast black rather than a neutral one, so the page
    carries the brand hue instead of borrowing a reference's. The structure
    is borrowed; the colour is not.

    Emitted three ways:

      :root
          the dark default, so a cold load paints dark with no script.
      @media (prefers-color-scheme: light) + :root:not([data-theme="dark"])
          follows a visitor whose system asks for light.
      :root[data-theme="light"]
          an explicit choice, which has to beat the system.

    styles.css holds ~180 var(--color-*) references and zero colour
    literals, so the whole of both themes is these declarations.
    """
    body = "\n".join(flatten_tokens(TOKENS))
    alt = TOKENS.get("colorLight") or {}
    def decls(indent):
        return "\n".join(
            "%s--color-%s: %s;" % (indent, re.sub(r"(?<!^)(?=[A-Z])", "-", k).lower(), v)
            for k, v in alt.items())

    out = ["/* GENERATED by build.py from tokens.json - do not edit by hand. */",
           ":root {", body, "  color-scheme: dark light;", "}"]
    if alt:
        out += ["",
                "@media (prefers-color-scheme: light) {",
                '  :root:not([data-theme="dark"]) {',
                decls("    "),
                "  }",
                "}",
                "",
                ':root[data-theme="light"] {',
                decls("  "),
                "}"]
    css = "\n".join(out) + "\n"
    (ROOT / "assets").mkdir(exist_ok=True)
    (ROOT / "assets" / "tokens.css").write_text(css, encoding="utf-8")
    return css.count("--")


# ─────────────────────────────────────────── page chrome

#: The mark in front of the first name, drawn rather than ruled.
#
#  It was a 2px rectangle, which is what a rule is. The share card marks
#  the claim with a hand-drawn stroke instead -- one pass of a marker
#  under "trust.", heavier in the middle, flicking up as it leaves the
#  word -- and that stroke is the only piece of handwriting anywhere in
#  the identity. Having it on the card and a ruled bar in the header
#  meant the two did not look like they came from the same hand.
#
#  Inline SVG and not a background image, for one reason: a data URI
#  would have to carry the colour, and this stylesheet holds no colour
#  literals so that both themes can repaint everything from tokens.
#  `stroke: var(--color-accent)` on a real element keeps that true.
WORDMARK_MARK = (
    '<svg class="wordmark__mark" viewBox="0 0 48 16" aria-hidden="true" '
    'focusable="false">'
    '<path d="M3 12.4C11.5 6.9 25 4.2 36.5 5.2c4.4.4 7-.8 8.2-3.4"/>'
    '</svg>')


def wordmark():
    """The logo as two stacked lines, the FIRST indented behind a mark.

    The indent used to carry the surname and the mark sat in front of it.
    It reads better the other way round: the stroke lands on the given
    name, which is what anyone says out loud, and the surname -- the
    longer of the two words -- gets the full width instead of starting a
    third of the way across.

    Splits on the first space so a middle name would ride with the surname
    rather than creating a third line the layout does not allow for.
    """
    parts = SITE["name"].split(" ", 1)
    first = parts[0]
    rest = parts[1] if len(parts) > 1 else ""
    if not rest:
        return '<span class="wordmark__line">%s</span>' % e(first)
    return ('<span class="wordmark__line wordmark__line--in">%s%s</span>'
            '<span class="wordmark__line">%s</span>'
            % (WORDMARK_MARK, e(first), e(rest)))


def asset_v(rel):
    """Short content hash for cache-busting.

    Without this a browser keeps serving a stale styles.css or enhance.js
    after a deploy — which cost real debugging time here, since a cached
    script silently ran an older version of the file with no error.

    It was applied to CSS and JS only, and that omission cost the same
    debugging time again — four separate times — on IMAGES. The portraits
    and covers keep a stable filename while their contents change, which is
    the exact shape of the problem: the Fixerloop cover was replaced and the
    old banner kept appearing, the hero portrait was swapped and the old
    photograph kept appearing, and in between a deleted AVIF left a cached
    page requesting a file that now 404s. `<picture>` does not fall back
    when its chosen <source> fails, so that last one rendered nothing at all.

    Now applied to the two site-level portraits as well. Project images are
    not versioned because their filenames change with their content; these
    two do not.
    """
    f = ROOT / rel
    if not f.is_file():
        return ""
    import hashlib
    return "?v=" + hashlib.sha1(f.read_bytes()).hexdigest()[:8]


def abs_url(path, depth=0):
    """Absolute URL for a site-root-relative path, when site.url is set.

    Social scrapers and search engines need absolute URLs; a relative
    og:image silently yields no preview card. Falls back to the relative
    path so the site still works unpublished or opened from file://.
    """
    base = (SITE.get("url") or "").rstrip("/")
    path = path.lstrip("/")
    if not base:
        return ("../" * depth) + path
    return "%s/%s" % (base, path)


def json_ld():
    """Person schema, so search results can show a name and job title."""
    data = {
        "@context": "https://schema.org",
        "@type": "Person",
        "name": SITE["name"],
        "jobTitle": SITE["title"],
        "email": "mailto:%s" % SITE["email"],
        # metaDescription, not tagline. tagline is a visible display line on
        # the homepage and is written to be read; this field is written to be
        # indexed. Pointing both at one string meant every rewrite of the
        # visible copy silently rewrote the structured data, and the version
        # search engines were being handed had drifted a full positioning
        # behind the page it described.
        "description": SITE.get("metaDescription") or SITE["tagline"],
        "image": abs_url(SITE.get("profileImage", "")),
    }
    if SITE.get("url"):
        data["url"] = SITE["url"]
    if SITE.get("location"):
        data["address"] = {"@type": "PostalAddress", "addressLocality": SITE["location"]}
    if SITE.get("links"):
        data["sameAs"] = [l["url"] for l in SITE["links"] if l.get("url", "").startswith("http")]
    return ('  <script type="application/ld+json">%s</script>\n'
            % json.dumps(data, ensure_ascii=False, separators=(",", ":")))


def primary_nav(up, current=None):
    """The header nav, with the visitor's location marked.

    Three things were wrong with the previous version, and none of them was
    contrast -- measured at 6.47:1 against the page, comfortably past AA:

    1. Nothing marked the current page. `aria-current` appeared nowhere on
       the site, and on about.html the About link was styled exactly like the
       other two, so a visitor had no way to tell where they were. The only
       is-current rule in the stylesheet was for the project-page TOC.
    2. "Contact" was a `mailto:` sitting between two page links. In a nav
       that is a surprise: it fires a mail client, or on a machine with none
       configured it appears to do nothing. It now goes to the homepage
       contact band, which holds the address as selectable text, the CV and
       every link -- real navigation, with the mailto inside it where a
       visitor expects to find one.
    3. The links had zero padding, so the hit area was the text box: 24px
       tall, the bare WCAG 2.5.8 minimum and well under the 44px platform
       norm for touch. Padding is applied in CSS.

    `current` is "work" on the homepage and "about" on the about page. Project
    pages pass nothing: they sit under Work but they are not it, and marking
    Work as the current page there would be a lie a screen reader announces.

    Work points at the homepage itself, not at #work. It used to jump
    straight to the case-study band, which skipped the hero -- the one
    screen that says who this is -- and meant the nav's first item dropped
    you into the middle of a page you had never seen the top of. The
    wordmark already did the sensible thing, so Work now shares its href
    exactly. Measured: clicked from 3000px down the homepage, that href
    lands at scrollY 0.

    The #work id stays on the band. Nothing in the nav uses it now, but it
    is still a valid thing to link to from outside the site.
    """
    # Work and About sit inside a floating pill; Contact is pulled out of
    # it as a solid button. The reference this layout was briefed against
    # does the same thing, and the reason is that a contact link inside a
    # row of page links reads as another page rather than as the ask. It
    # is still the same href, still real navigation to the contact page,
    # and still marked aria-current when you are on it.
    items = [("work", "%swork" % up, "Work"),
             ("about", "%sabout" % up, "About")]
    out = []
    for key, href, label in items:
        mark = ' aria-current="page"' if key == current else ""
        out.append('<a href="%s"%s>%s</a>' % (e(href), mark, e(label)))
    # The theme control. The page follows the system by default; this is for
    # the visitor whose machine says dark but who wants to see the paper,
    # which is most of what this site's identity IS. aria-pressed rather than
    # a label that has to be kept in sync with what it would switch TO.
    #
    # No icon library ships here and hand-drawn SVG paths are not worth it
    # for one control, so the mark is a circle whose right half fills: two
    # divs and a border-radius, which is the shape every OS uses for this.
    toggle = ('<button class="theme-toggle" type="button" '
              'aria-label="Switch between light and dark" aria-pressed="false">'
              '<span class="theme-toggle__dial" aria-hidden="true"></span>'
              '</button>')
    return (
        '<nav class="site-nav" aria-label="Primary">\n'
        '        <span class="site-nav__pill">\n'
        '          <span class="site-nav__marker" aria-hidden="true"></span>\n'
        '          %s\n        </span>\n'
        '        %s\n'
        '        <a class="site-nav__cta" href="%s"%s>Book a call%s</a>\n'
        '      </nav>' % ("\n          ".join(out), toggle,
                          e(call_href(up)), NEW_TAB, NEW_TAB_NOTE))


HOOK_SCRIPT = """
    /* THE SAME SCRIPT, SECOND HALF: does this visit get the hook?
       It has to be decided here, before the first frame, or the solid
       headline paints and is then replaced by outlines -- which reads as
       a bug rather than as an intro. hook.js never makes this decision;
       it only looks for the class.

       EVERY LOAD, not once per session. It used to set a "hook-seen"
       key in sessionStorage and bail on every later load in the same
       tab, on the reasoning that an intro is for arriving and nobody
       wants a 4.3-second performance between them and a page they
       have already seen.

       The owner's call, and the reason is better than the rule it
       replaces: without it the second visit is a static headline, and
       a static headline is the most ordinary thing on the internet.
       The hero IS the argument this site makes -- designed, then
       built -- and a claim that only performs itself once is a claim
       most people never see perform at all. Anyone refreshing to look
       at their own site, or showing it to someone, got the basic
       version every time after the first.

       What makes that affordable is that the hook was already built
       to be interrupted: a wheel, a touch, a key or a click ends it
       instantly and jumps to the finished state (see hook.js), and
       the finished state is the page exactly as it would be without
       the file. So the cost to someone who does not want it is one
       gesture they were making anyway.

       The other two guards stay, and they are the ones that matter.
       Never for a reader who has asked for less motion. Never on a
       deep link, where the hero is not on screen to be performed at
       -- and hook.js adds the matching check for a page restored
       mid-scroll.

       ONE inline script, not two. A second one in the head is another
       parse-and-execute before the first paint, for eleven lines that
       belong to the same "decide this before anything renders" job as
       the theme above. */
    (function () {
      var r = document.documentElement;
      try {
        if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
        if (location.hash && location.hash !== "#main") return;
      } catch (e) { return; }
      r.classList.add("hook-on");
      /* Failsafe for a hook.js that never loads: without it a failed
         fetch leaves the claim outlined for good. hook.js clears this
         the moment it starts, and owns the timing from there. */
      window.__hookFailsafe = setTimeout(function () {
        r.classList.remove("hook-on");
      }, 6000);
    })();
"""


def head(title, description, *, depth=0, image=None, page_url="",
         og_type="website", image_alt=None, nav_current=None, up=None,
         hook=False):
    """`hook` is the homepage only: see HOOK_SCRIPT above."""
    # `up` overrides the depth-derived prefix, and exactly one page needs
    # it: 404.html is served for /anything/at/any/depth, so a relative
    # "assets/styles.css" resolves against whatever path was missed and
    # the error page arrives unstyled -- which is the one page that
    # cannot afford to.
    if up is None:
        up = "../" * depth
    img = image or SITE.get("shareImage") or SITE.get("profileImage")
    og_image = ""
    if img:
        # Declaring the intrinsic size lets a scraper lay out the card before
        # it has finished fetching the image, which is the difference between
        # a preview that appears immediately and one that pops in late.
        size = png_size(ROOT / img)
        dims = ('\n  <meta property="og:image:width" content="%d">'
                '\n  <meta property="og:image:height" content="%d">' % size
                if size else "")
        # The hash, on this URL above all others. A scraper caches a
        # preview against the og:image URL and does not come back: when
        # the card was redrawn, every link already posted anywhere --
        # and every new one -- kept showing the old picture, because the
        # URL had not changed. A URL is the only thing LinkedIn, Slack
        # and the rest key on, so the URL has to move when the file
        # does. Every one of them handles a query string; what none of
        # them handles is the same URL meaning two different images.
        og_image = (
            '\n  <meta property="og:image" content="%s%s">'
            '\n  <meta property="og:image:alt" content="%s">%s'
            % (e(abs_url(img, depth)), asset_v(img),
               e(image_alt or "%s - %s" % (SITE["name"], SITE["title"])),
               dims)
        )
    canonical = ""
    if SITE.get("url") and page_url:
        canonical = '\n  <link rel="canonical" href="%s">' % e(abs_url(page_url, depth))
    og_url = ('\n  <meta property="og:url" content="%s">' % e(abs_url(page_url, depth))
              if SITE.get("url") and page_url else "")
    hook_js = HOOK_SCRIPT if hook else ""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
  <title>{e(title)}</title>
  <meta name="description" content="{e(description)}">
  <meta name="author" content="{e(SITE['name'])}">{canonical}
  <meta property="og:type" content="{e(og_type)}">
  <meta property="og:site_name" content="{e(SITE['name'])}">
  <meta property="og:title" content="{e(title)}">
  <meta property="og:description" content="{e(description)}">{og_url}{og_image}
  <meta name="twitter:card" content="summary_large_image">
  <meta name="twitter:title" content="{e(title)}">
  <meta name="twitter:description" content="{e(description)}">
  <!-- With JavaScript off the copy button cannot copy anything, so it is
       swapped for the mailto beside it. That is why actions_row emits
       both: a control that silently does nothing is worse than a link. -->
  <noscript><style>.js-copy{{display:none}}.js-copy-fallback{{display:inline-flex}}</style></noscript>
  <!-- One theme-color per scheme. A single value painted the browser
       chrome, the iOS status bar and the Android task-switcher card in
       the dark canvas even when the page was showing light, which is a
       seam exactly where the OS meets the page. enhance.js overwrites
       BOTH when the toggle is used, so an explicit choice beats the
       system preference there too. -->
  <meta name="theme-color" media="(prefers-color-scheme: dark)" content="{e(TOKENS['color']['bg'])}">
  <meta name="theme-color" media="(prefers-color-scheme: light)" content="{e(TOKENS['colorLight']['bg'])}">
  <!-- `light` was left here when the site flipped to dark-first. It
       tells the browser to paint form controls, scrollbars and the
       default canvas light while the stylesheet says `dark light`, and
       the browser believes the meta until the CSS lands. -->
  <meta name="color-scheme" content="dark light">
  <link rel="icon" type="image/png" sizes="32x32" href="{up}assets/favicon-32.png{asset_v('assets/favicon-32.png')}">
  <link rel="icon" type="image/png" sizes="192x192" href="{up}assets/favicon-192.png{asset_v('assets/favicon-192.png')}">
  <link rel="apple-touch-icon" href="{up}assets/apple-touch-icon.png{asset_v('assets/apple-touch-icon.png')}">
  <!-- The two faces, preloaded. `font-display: swap` without this pair is a
       layout shift by construction: first paint uses a fallback whose metrics
       differ from the body face's, then the page reflows when it arrives.
       Measured on this site before the preload existed, that cost 0.389 CLS.

       `crossorigin` is required even though these are same-origin. Fonts are
       always fetched in CORS mode, so a preload without it is a SEPARATE
       cache entry from the one @font-face goes on to request -- the file gets
       downloaded twice and the preload buys nothing. -->
  <link rel="preload" href="{up}assets/fonts/instrument-variable.woff2{asset_v('assets/fonts/instrument-variable.woff2')}" as="font" type="font/woff2" crossorigin>
  <link rel="preload" href="{up}assets/fonts/bricolage-variable.woff2{asset_v('assets/fonts/bricolage-variable.woff2')}" as="font" type="font/woff2" crossorigin>
  <link rel="stylesheet" href="{up}assets/fonts.css{asset_v("assets/fonts.css")}">
  <link rel="stylesheet" href="{up}assets/tokens.css{asset_v("assets/tokens.css")}">
  <link rel="stylesheet" href="{up}assets/styles.css{asset_v("assets/styles.css")}">
{json_ld()}  <script>
    /* Before first paint, or the page renders in the system theme and then
       snaps to the stored one. Inline and synchronous on purpose: a deferred
       script runs after the first frame, which IS the flash.
       Wrapped because Safari throws on localStorage in private browsing, and
       an exception here would take the rest of the head with it. */
    try {{
      var t = localStorage.getItem("theme");
      if (t === "light" || t === "dark") document.documentElement.dataset.theme = t;
    }} catch (e) {{}}
{hook_js}  </script>
</head>
<body>
  <a class="skip-link" href="#main">Skip to content</a>
  <header class="site-head">
    <div class="shell site-head__inner">
      <a class="site-head__name" href="{up}work" aria-label="{e(SITE['name'])}, home">{wordmark()}</a>
      {primary_nav(up, nav_current)}
    </div>
  </header>
  <main id="main" tabindex="-1">"""


def foot(depth=0, up=None, scripts=()):
    """One line, which is all a footer on this site has to be now.

    `scripts` names extra files in assets/ to load after enhance.js. The
    hook and the signal are homepage-only and together weigh more than
    everything else this site ships; linking them from /about or a case
    study would be two requests for code with nothing on the page to act
    on. Order matters -- enhance.js sets html.js first, and the signal
    waits on an event the hook fires, so the hook is parsed first.

    It carried the copyright, a "Last updated" stamp and a row of link
    buttons repeating the email, LinkedIn and CV that were already in the
    contact band directly above it. The band is gone and the repetition
    went with it: LinkedIn and the CV live here, once.

    The year is still derived rather than typed, because a hardcoded one
    starts lying on 1 January.

    The "Last updated" stamp came back. A portfolio with no date on it
    is read as abandoned, and "is he still looking" is the first thing
    a recruiter wants settled. It is stamped from the newest mtime
    across the JSON sources, so it cannot claim a change nobody made.
    """
    up = "../" * depth if up is None else up
    extra = "".join(
        '\n  <script src="%sassets/%s%s" defer></script>'
        % (up, name, asset_v("assets/" + name)) for name in scripts)
    iso, stamp = content_updated()
    linkedin = next((l for l in SITE.get("links", [])
                     if "linkedin" in l.get("label", "").lower()), None)
    bits = ["Last updated %s" % e(stamp)]
    if linkedin:
        bits.append('<a href="%s"%s>%s%s</a>'
                    % (e(linkedin["url"]), NEW_TAB, e(linkedin["label"]), NEW_TAB_NOTE))
    if SITE.get("cv"):
        bits.append('<a href="%s%s%s"%s>CV (PDF)%s</a>'
                    % (up, e(SITE["cv"]), asset_v(SITE["cv"]), NEW_TAB, NEW_TAB_NOTE))
    sep = '<span class="site-foot__sep" aria-hidden="true"> · </span>'
    tail = "".join(sep + b for b in bits)
    return f"""  </main>
  <footer class="site-foot">
    <div class="shell site-foot__inner">
      <p class="site-foot__note">© {iso[:4]} {e(SITE['name'])}{tail}</p>
    </div>
  </footer>
  <script src="{up}assets/lightbox.js{asset_v("assets/lightbox.js")}" defer></script>
  <script src="{up}assets/enhance.js{asset_v("assets/enhance.js")}" defer></script>{extra}
</body>
</html>
"""


# ─────────────────────────────────────────── fragments

def video_figure(img, project_dir, depth):
    """One <figure> holding a motion clip rather than a still.

    The site had no motion on it anywhere -- no mp4, webm or gif, and no
    <video> in the template -- while the hero claims the thing that holds
    Abdou's attention is "how a thing responds, what it does while it waits,
    and how it recovers". That was the largest gap between what the site
    claimed and what it showed.

    Deliberately NOT autoplaying in the markup:

      - `controls` + no `autoplay` is the honest base state. It works with
        JavaScript off, it works from file://, and it respects a visitor who
        has asked for reduced motion WITHOUT needing a media query, because
        nothing moves until they ask.
      - autoplay is added by enhance.js only when `html.anim` is set, i.e.
        only when the visitor has not asked for calm. That is the same gate
        the scroll reveals use.
      - `muted` regardless. avconvert has no video-only preset, so the
        re-encode still carries its AAC track; a clip that could make noise
        on a portfolio is worse than a slightly larger file, and browsers
        block unmuted autoplay anyway.

    `poster` is mandatory in practice: without it the element is a black box
    until the first frame decodes, and on a near-black page that is
    indistinguishable from a broken embed -- which is exactly how the hero
    portrait went missing for a day.
    """
    base = "%s/%s" % (project_dir, img["video"]) if depth else "projects/%s/%s" % (project_dir, img["video"])
    poster_rel = img.get("poster")
    poster = ""
    if poster_rel:
        p = "%s/%s" % (project_dir, poster_rel) if depth else "projects/%s/%s" % (project_dir, poster_rel)
        poster = ' poster="%s"' % e(p)
        size = png_size(ROOT / "projects" / project_dir / poster_rel)
    else:
        size = None
    dims = ' width="%d" height="%d"' % size if size else ""
    caption = img.get("caption")
    cap_html = "\n          <figcaption>%s</figcaption>" % e(caption) if caption else ""
    # The <a> is the no-video fallback: a browser that cannot play it still
    # gets a route to the file rather than an empty frame.
    return f"""        <figure class="shot shot--video">
          <video class="shot__video" controls muted loop playsinline preload="metadata"{poster}{dims}>
            <source src="{e(base)}" type="video/mp4">
            <a href="{e(base)}">Download the animation (MP4)</a>
          </video>{cap_html}
        </figure>"""


def figure(img, project_dir, depth):
    """One <figure>. depth is how many folders deep the page sits."""
    if img.get("video"):
        return video_figure(img, project_dir, depth)
    src = "%s/%s" % (project_dir, img["src"]) if depth else "projects/%s/%s" % (project_dir, img["src"])
    disk = ROOT / "projects" / project_dir / img["src"]
    size = png_size(disk)
    # The grid shows a ~400px thumbnail; the lightbox opens up to 1200px. Point
    # the lightbox at the .full derivative when optimize-images.py made one, so
    # the page downloads thumbnails and fetches full pixels only on click.
    full_disk = disk.with_name(disk.stem + ".full" + disk.suffix)
    full = src.rsplit("/", 1)[0] + "/" + full_disk.name if full_disk.is_file() else src
    dims = ' width="%d" height="%d"' % size if size else ""
    # Very tall exports (4000px+) get capped in CSS and opened via the lightbox.
    tall = ' data-tall="true"' if size and size[1] > 2200 else ""
    if is_phone(size):
        tall += ' data-phone="true"'
        tall = tall.replace(' data-tall="true"', "")   # phones are capped differently
    caption = img.get("caption")
    cap_html = "\n          <figcaption>%s</figcaption>" % e(caption) if caption else ""
    return f"""        <figure class="shot"{tall}>
          <button class="shot__btn" type="button" data-full="{e(full)}" aria-label="Open full image: {e(img.get('alt',''))}">
            <img src="{e(src)}" alt="{e(img.get('alt',''))}"{dims} loading="lazy" decoding="async">
          </button>{cap_html}
        </figure>"""


def auto_images(project_dir, folder):
    """Build an image list from whatever is sitting in a folder.

    Lets new exports appear by dropping files in and re-running the build,
    with no JSON editing. Filenames drive order and labels:

        01-button.png            -> "Button"
        02-input-field.png       -> "Input field"
        03-toast--how-it-enters.png -> "Toast — how it enters"

    A leading "NN-" orders the list and is stripped from the label; "--"
    becomes an em dash; hyphens become spaces.
    """
    base = ROOT / "projects" / project_dir / "assets" / folder
    if not base.is_dir():
        return []
    out = []
    for f in sorted(base.iterdir()):
        if f.name.startswith(".") or f.suffix.lower() not in (".png", ".jpg", ".jpeg", ".gif"):
            continue
        if ".full." in f.name:
            continue                       # lightbox variant, not a separate view
        stem = re.sub(r"^\d+[-_]", "", f.stem)
        label = stem.replace("--", "\u0000").replace("-", " ").replace("_", " ")
        label = label.replace("\u0000", " \u2014 ").strip()
        label = label[:1].upper() + label[1:]
        out.append({"src": "assets/%s/%s" % (folder, f.name),
                    "alt": "%s, InstaDeep design system" % label,
                    "label": label})
    return out


def viewer(images, project_dir, depth, label="Component browser"):
    """A screen-in-screen browser: one frame, tabs to move between views.

    Progressive enhancement. Without JS every panel renders in sequence, so
    the content is always reachable; enhance.js hides all but one and turns
    the tabs live. Nothing here is hidden by CSS alone.
    """
    if not images:
        return ""
    up = "%s/" % project_dir if depth else "projects/%s/" % project_dir
    panels, tabs = [], []
    for i, img in enumerate(images):
        src = up + img["src"]
        disk = ROOT / "projects" / project_dir / img["src"]
        size = png_size(disk)
        dims = ' width="%d" height="%d"' % size if size else ""
        on = " is-on" if i == 0 else ""
        # detailed boards need zoom, so each panel opens in the lightbox; the
        # .full derivative is used when optimize-images.py has made one
        full_disk = disk.with_name(disk.stem + ".full" + disk.suffix)
        full = src.rsplit("/", 1)[0] + "/" + full_disk.name if full_disk.is_file() else src
        # Never stretch a view past the pixels it actually has. The frame is
        # ~830 CSS px on a laptop, which is 1660 device pixels at 2x — enough
        # to make a 580px crop look like a blurry upscale, because it is one.
        # Capping at natural width keeps every view sharp; narrow ones simply
        # centre instead of filling.
        cap = ' style="max-width:%dpx"' % size[0] if size else ""
        panels.append(
            '<div class="viewer__panel%s" id="vp-%d" role="tabpanel" aria-labelledby="vt-%d">'
            '<button class="shot__btn viewer__zoom" type="button" data-full="%s" '
            'aria-label="Open full size: %s"%s>'
            '<img src="%s" alt="%s"%s loading="lazy" decoding="async"></button>'
            '%s</div>'
            % (on, i, i, e(full), e(img.get("alt", "")), cap, e(src), e(img.get("alt", "")), dims,
               ('<p class="viewer__cap">%s</p>' % e(img["caption"])) if img.get("caption") else ""))
        tabs.append(
            '<button class="viewer__tab%s" id="vt-%d" role="tab" type="button" '
            'aria-controls="vp-%d" aria-selected="%s" data-i="%d">%s</button>'
            % (on, i, i, "true" if i == 0 else "false", i,
               e(img.get("label") or img.get("caption") or "View %d" % (i + 1))))
    return (
        '<div class="viewer" data-viewer>'
        '<div class="viewer__frame"><div class="viewer__bar" aria-hidden="true">'
        '<span></span><span></span><span></span></div>'
        '<div class="viewer__stage">%s</div></div>'
        '<div class="viewer__tabs" role="tablist" aria-label="%s">%s</div>'
        '</div>' % ("".join(panels), e(label), "".join(tabs)))


def section_opens(idx, section, live_sections):
    """Which case-study sections start expanded.

    Everything is collapsible; these are the ones a visitor should not
    have to click for. The first, because a page whose every section is
    shut reads as empty rather than as tidy and gives nothing to begin
    reading. And the outcome, because it is the payoff -- a case study
    that hides what came of the work behind a disclosure control has
    buried the one part a recruiter came for.

    A page with a single live section is always open: there is no length
    problem to solve and a lone collapsed heading is just an obstacle.
    """
    if len(live_sections) <= 1:
        return True
    if idx == 1:
        return True
    return section.get("id") == "outcome"


def screen_count(images):
    """"6 screens" on a collapsed section's summary.

    A closed section is a promise about its own contents, and a heading
    alone does not say whether there is a paragraph or twenty-one
    screenshots behind it. This is the smallest honest hint.
    """
    n = len(images or [])
    if not n:
        return ""
    return ('<span class="section__count">%d screen%s</span>'
            % (n, "" if n == 1 else "s"))


TINTS = ("sand", "clay", "ash")


def project_tint(project):
    """The project's container tint, as a `data-tint` value.

    Every screenshot in this portfolio is cooler than the paper the site is
    printed on -- measured at the image borders, the warmest cover is pure
    white (R-B 0) and the coolest is Fixerloop's blue at -143, against
    paper's +12. Not one is warm. So an image dropped straight onto the
    page always announces itself as a foreign rectangle.

    The fix is a tinted field behind the image, close enough to paper to
    merge with it and close enough to the image to meet it halfway: the eye
    reads paper -> tint -> image instead of paper -> image. The tint is
    chosen per project from the SAME three tokens the hero cards already
    use, so this is one colour system rather than two.

    Unknown or missing tints fall back to the neutral warm paper-alt rather
    than raising, because a wrong tint is a cosmetic bug and a broken build
    is not.
    """
    tint = project.get("tint")
    return tint if tint in TINTS else ""


def project_year(project):
    """The year segment of `meta`, or "" when there is none.

    Taken from `meta` rather than `year` because `year` is prose -- "January
    2024 — present", "February 2021 — September 2021" -- and one of the eight
    is still TODO. `meta` carries a short form already written for display.

    Deliberately the segment CONTAINING a year rather than the first one.
    "First segment" looked right on seven projects and quietly printed
    "Design and brand studio" on the eighth, because Smarthub's meta is
    "Design and brand studio · Founder" and has no date in it at all. A
    project with no year renders no year, which is the rule the rest of the
    build follows for a fact that does not exist yet.
    """
    meta = project.get("meta")
    if not usable(meta):
        return ""
    for segment in (s.strip() for s in meta.split("\u00b7")):
        if re.search(r"\b(19|20)\d{2}", segment):
            return segment
    return ""


# ─────────────────────────────────────────── pages

def project_domain(project):
    """The middle segment of `meta`: "2024-now \u00b7 AI \u00b7 Senior product
    designer" -> "AI".

    Returns "" when meta has no middle, which is the same rule the rest of
    this build follows: a fact that does not exist renders nothing rather
    than an empty cell.
    """
    meta = project.get("meta")
    if not usable(meta):
        return ""
    parts = [x.strip() for x in meta.split("\u00b7") if x.strip()]
    return parts[1] if len(parts) > 2 else ""


#: The widths tools/make-index-thumbs.py renders, smallest first. They
#: are 1x, 2x and 3x of the sizes this cover is actually displayed at --
#: see that file for the arithmetic.
COVER_WIDTHS = (480, 960, 1440)

#: What the browser is told the cover will occupy, so it can pick a width
#: before layout exists. The cover spans the shell, which is the viewport
#: less two 1.5rem gutters, capped at the 1200px --max-width.
COVER_SIZES = "(min-width: 1200px) 1152px, calc(100vw - 3rem)"


def thumb_sources(project):
    """[(width, avif, jpg)] for a project's index cover, smallest first.

    Built by tools/make-index-thumbs.py from assets/_src, so the set is
    regenerated from originals rather than recompressed. A width is only
    included when BOTH halves exist -- a <picture> whose <source> 404s
    shows nothing at all rather than falling back, so it is both files
    or neither, per width.
    """
    cover = project.get("indexImage") or project.get("cover")
    if not cover:
        return None
    stem = "projects/%s/%s" % (project["_dir"], cover)
    stem = stem.rsplit(".", 1)[0] + ".card-"
    out = []
    for w in COVER_WIDTHS:
        avif, jpg = "%s%d.avif" % (stem, w), "%s%d.jpg" % (stem, w)
        if (ROOT / avif).is_file() and (ROOT / jpg).is_file():
            out.append((w, avif, jpg))
    return out or None


def index_row(project, n, depth=0):
    """One line of the work index.

    This replaces a 1152x720 cover card. Three of those filled two and a
    half screens and said four words each; five of these fit in one
    screen and each says what the project WAS.

    Nothing here is authored twice. The line is the project's own
    tagline, the domain and the year are segments of its meta, and the
    cover is the one the case study already uses -- the homepage had
    been carrying its own copy of all of it.

    The cover has not gone away, it moved: it is on `data-peek`, and
    enhance.js shows it following the cursor. A row that cannot show an
    image on hover still reads perfectly, which is why the image is an
    attribute rather than markup.
    """
    up = "../" * depth
    d = project["_dir"]
    cover = "projects/%s/%s" % (d, project["cover"])
    # indexLine first, tagline second.
    #
    # The two want different sentences and used to share one. On the case
    # study the tagline sits directly above the summary, so it should say
    # what the PROJECT was -- the paragraph underneath already covers the
    # role and the outcome. In this index there is no paragraph
    # underneath, so the one line has to carry both or the row says
    # nothing a reader could not guess from the company name.
    #
    # Sharing one string meant the index inherited descriptions written
    # for a context that supplies the rest: "End-to-end solutions to
    # reinvent the automotive retail industry" is fine above a summary
    # and is agency boilerplate on its own.
    #
    # Falling back to tagline keeps a project that has not been given an
    # indexLine rendering exactly as before.
    line = (project.get("indexLine") if usable(project.get("indexLine"))
            else project.get("tagline") if usable(project.get("tagline")) else "")
    # The cover, IN THE LAYOUT, for anyone who cannot hover.
    #
    # The covers used to exist only as data-peek, feeding the cursor
    # preview, which is gated on `(hover: hover) and (pointer: fine)`.
    # That gate is right -- a cursor preview with no cursor is nothing --
    # but it meant the homepage rendered ONE image, the portrait, and a
    # visitor on a phone saw a product designer's portfolio with no work
    # in it. An outside reviewer caught it and was right.
    #
    # A 480px derivative, not the 900px grid file: those five covers are
    # 1.4 MB between them and Groupado alone is 622 KB. As AVIF at 480
    # the five come to 170 KB, and the JPEG beside it is what <picture>
    # falls back to -- it is shipped, not assumed, because a <source>
    # that 404s renders NOTHING rather than falling back.
    #
    # loading="lazy" so the rows below the fold cost nothing until they
    # are scrolled to, and width/height so they reserve their space and
    # the list does not reflow as they arrive.
    card = thumb_sources(project)
    pic = ""
    if card:
        # The browser picks ONE of these. The ladder exists so a DPR-3
        # phone stops being handed 480 pixels for a 327pt box, which is
        # what shipped first and measured visibly soft.
        srcset = lambda i: ", ".join(
            "%s%s%s %dw" % (up, e(f[i]), asset_v(f[i]), f[0]) for f in card)
        widest = card[-1]
        w, h = png_size(ROOT / widest[2])
        # Real alt text, not alt="".
        #
        # The row's own text would normally make this image decorative,
        # and an empty alt would be the textbook call. It is authored
        # instead because the cover is not a decoration of the row: it
        # is four product screenshots and a claim, and on a phone it is
        # the ONLY look at the work above the fold. A visitor who cannot
        # see it should be told what is in it.
        alt = project.get("indexImageAlt")
        if not usable(alt):
            alt = "%s project cover" % project["title"]
        pic = (
            '<picture class="index__cover">'
            '<source type="image/avif" srcset="%s" sizes="%s">'
            '<img src="%s%s%s" srcset="%s" sizes="%s" alt="%s"'
            ' loading="lazy" decoding="async" width="%d" height="%d">'
            '</picture>'
            % (srcset(1), COVER_SIZES,
               up, e(widest[2]), asset_v(widest[2]), srcset(2), COVER_SIZES,
               e(alt), w or widest[0], h or int(widest[0] * 10 / 16)))

    return """        <li class="index__row">
          <a class="index__link" href="{up}projects/{slug}" data-peek="{up}{peek}{pv}">
            <span class="index__num" aria-hidden="true">{n:02d}</span>
            {pic}
            <span class="index__name">{title}</span>
            <span class="index__line">{line}</span>
            <span class="index__domain">{domain}</span>
            <span class="index__year">{year}</span>
            <span class="index__arrow" aria-hidden="true">&#8599;</span>
          </a>
        </li>""".format(
        up=up, slug=e(project["slug"]), n=n,
        # The peek shows the same image as the inline cover, at the same
        # 480px derivative. Pointing it at the 900px grid file would fetch
        # lightbox-grade pixels for a preview 250px wide, and the four
        # designed covers have no 900px rendering at all -- only an _src
        # original and this pair.
        peek=e(card[0][2] if card else cover),
        pv=asset_v(card[0][2] if card else cover),
        pic=pic, title=e(project["title"]), line=e(line),
        domain=e(project_domain(project)), year=e(project_year(project)))


def band_bar(heading, years, heading_id=None):
    """A section title, with the years opposite it where there are any.

    THERE USED TO BE A TALLY HERE -- "05" against the apps, "10"
    against the capabilities, "03" against the ways to work, and a
    count in front of each year span. The argument was that the page is
    a list of lists and a reader found out how many of each there were
    only by reaching the bottom of one.

    Removed at the owner's call, and the argument does not survive the
    question of who was asking. Nobody counts the things on a portfolio
    before reading them, so the numeral answered in advance a question
    nobody had put -- and it answered it in the register of an
    inventory. "10" beside what I do turns a list of skills into a
    quantity; "03" beside the ways to work prices a menu before anyone
    has read it; "05" beside the apps is a number the next portfolio
    can beat. A count is only ever reassuring when it is large, and
    none of these will be.

    The YEARS stay, because a span is not a tally. "2020-now" says how
    long, which is the one thing a reader wants there and cannot get by
    counting rows, and it is the only numeral on these bars that gets
    better as the list grows rather than inviting a comparison.
    Derived, like the count was, so it cannot go stale: year_span reads
    the years off the entries themselves.

    So the second argument is now whatever belongs opposite the title,
    which in practice is a span of years or nothing at all. Three of
    the five bars pass nothing, and a bar with no tail is just a
    heading -- which is what `if years` is for.

    Called __bar and not __head because `.band__head` already means
    something on the case-study pages, where it is the title block of a
    chapter. Reusing the name would have made one stylesheet rule reach
    two unrelated things.
    """
    hid = ' id="%s"' % e(heading_id) if heading_id else ""
    tail = ('<p class="band__years">%s</p>' % e(years)) if years else ""
    return ('      <div class="band__bar">'
            '<h2 class="band__title"%s>%s</h2>%s</div>'
            % (hid, e(heading), tail))


def year_span(strings):
    """"2020-now", derived from whatever wrote the years down.

    Typed, it would start lying the first time a project is added or the
    current role ends. The years it reads are free text -- "October 2021
    - November 2023", "January 2024 - present", "2024-now" -- so this
    takes the four-digit years out of them and keeps the earliest; the
    end is the word "now" when any of them is still running, and the
    latest year when none is.
    """
    years, running = [], False
    for y in strings:
        y = y or ""
        if re.search(r"present|now|ongoing", y, re.I):
            running = True
        years += [int(m) for m in re.findall(r"(?:19|20)\d{2}", y)]
    if not years:
        return ""
    end = "now" if running else str(max(years))
    start = str(min(years))
    # A hyphen, not an en dash: the rows beside it already print
    # "2024-now" and "2020-21", and the build refuses dashes in copy.
    return start if start == end else "%s-%s" % (start, end)


def work_span(projects):
    """The span of a list of projects, read off their meta lines."""
    return year_span(project_year(p) for p in projects)


def ways_block(depth=0):
    """Three things someone can actually buy, named.

    The site was good at showing what the work WAS and silent on what
    engaging looks like, so a visitor who liked the work had one move
    available: book a call and find out. This names the three shapes the
    work usually takes, which is the question that otherwise gets asked
    on the call.

    NO PRICES, on purpose. A number here would be answering a question
    nobody has asked yet, and every one of these is scoped per project.

    NO ASK UNDER THE CARDS. There used to be a quiet "Book a call" here,
    on the argument that the cards name three things someone can buy and
    the next move should be within reach. It was the THIRD copy of that
    button on one page -- header, here, closing band -- and the closing
    band is one scroll below this one. A page that asks three times is
    not being helpful, it is being anxious. The ask is now in exactly two
    places: the header, once you are past the hero, and the end.

    Each card carries its number. The cards are a set of three and said
    so only by sitting next to each other; the numeral says it in the
    same mono the rest of the page counts in, and gives the signal's bus
    a visible thing to tap.
    """
    block = SITE.get("ways") or {}
    items = [i for i in block.get("items", [])
             if usable(i.get("title")) and usable(i.get("body"))]
    if not items:
        return ""
    cards = "\n".join(
        '        <li class="way">'
        '<span class="way__num" aria-hidden="true">%02d</span>'
        '<h3 class="way__title">%s</h3>'
        '<p class="way__body">%s</p></li>' % (n, e(i["title"]), e(i["body"]))
        for n, i in enumerate(items, 1))
    return """
    <section class="band shell band--ways" aria-labelledby="ways">
%s
      <ul class="ways">
%s
      </ul>
    </section>
""" % (band_bar(block.get("heading", "Ways to work together"),
                "", heading_id="ways"), cards)


#: How far each row sits from the centre line, as a fraction of the
#: arc's half-width. The rows are points on an ellipse, so the middle
#: one is the widest and the ends tuck back in -- that curve is what
#: makes a column of text read as an arc rather than as a list with a
#: line drawn near it.
#:
#: Computed here and written into the markup rather than left to CSS
#: `cos()`, which is recent enough that a browser without it would
#: collapse every row onto one straight edge and leave the drawn arc
#: cutting across the labels. A number in a style attribute cannot be
#: unsupported.
#:
#: 140 degrees, not 180: a full half-ellipse puts the end rows almost
#: on the centre line, where their labels collide with the other
#: column. The arc continues past the first and last row on its own.
CAP_ARC_SPAN = 140.0


def _bulge(row, rows):
    if rows < 2:
        return 1.0
    import math
    t = (row / (rows - 1.0)) - 0.5
    return math.cos(math.radians(t * CAP_ARC_SPAN))


def app_asset(slug, suffix):
    """site/apps/<slug><suffix> if it is there, else None.

    Found by slug rather than named in site.json, for the same reason
    assets/tools works that way: the clips are being recorded one at a
    time, and dropping a file in should be the whole of adding it. No
    JSON edit, no build change.
    """
    rel = "site/apps/%s%s" % (slug, suffix)
    return rel if (ROOT / rel).is_file() else None


def apps_block(depth=0):
    """The shelf: one big frame and a row of tiles that swap it.

    MARKUP ONLY -- the switching is the viewer module enhance.js
    already runs for the case studies' screen-in-screen tabs, the
    play-in-view behaviour is the `.shot__video` watcher it already
    runs for their clips, and the "Open" that rides the pointer over
    the frame is the `.cursor-label` it already runs for screenshots
    and work rows. All three are reused as they are. A new section
    that behaves like the rest of the site is worth more than a new
    module that behaves like the reference.

    Which means the no-JS story is inherited too: `.js .viewer__panel`
    is what hides the inactive ones, so without script every app is on
    the page, stacked, each with its own still. The shelf of tiles
    hides itself in that case -- `html:not(.js) .viewer__tabs` -- since
    tabs that cannot switch anything are furniture.

    Every piece of media is optional and independently so. A missing
    icon falls back to a monogram in the site's own type; a missing
    clip falls back to the still; neither leaves an empty frame that
    says the recording is coming. The shelf has to look finished while
    it is being filled, because it will be half-filled for weeks.
    """
    block = SITE.get("apps") or {}
    items = [i for i in block.get("items", []) if usable(i.get("name"))]
    if len(items) < 2:
        return ""
    up = "../" * depth
    tabs, panels = [], []
    for n, app in enumerate(items):
        slug = app.get("slug") or re.sub(r"[^a-z0-9]+", "-", app["name"].lower()).strip("-")
        icon = app_asset(slug, "-icon.png")
        # WebM first, because it is a fraction of the MP4's weight and
        # every current browser plays it; the MP4 is the fallback for the
        # ones that do not, and a slug may ship either or both.
        sources = [(app_asset(slug, ".webm"), "video/webm"),
                   (app_asset(slug, ".mp4"), "video/mp4")]
        sources = [(rel, kind) for rel, kind in sources if rel]
        # An animated PNG is a clip for an app whose own art is pixels:
        # it needs no codec to make and none to play, and it carries its
        # first frame as the still every fallback already wants.
        loop = app_asset(slug, ".png")
        poster = app_asset(slug, ".jpg") or app_asset(slug, "-still.png")
        on = " is-on" if n == 0 else ""
        mark = ('<img src="%s%s%s" alt="" width="44" height="44" loading="lazy" decoding="async">'
                % (up, e(icon), asset_v(icon))) if icon else (
                '<span class="app__mono" aria-hidden="true">%s</span>'
                % e(app["name"].strip()[:1].upper()))
        tabs.append(
            '          <button class="viewer__tab app__tab%s" type="button" role="tab"'
            ' aria-selected="%s" aria-controls="app-%s" id="apptab-%s" tabindex="%d">'
            '%s<span class="visually-hidden">%s</span></button>'
            % (on, "true" if n == 0 else "false", slug, slug, 0 if n == 0 else -1,
               mark, e(app["name"])))

        if sources:
            size = png_size(ROOT / poster) if poster else None
            dims = ' width="%d" height="%d"' % size if size else ""
            media = ('<video class="shot__video app__media" muted loop playsinline'
                     ' preload="none"%s%s>%s</video>'
                     % (' poster="%s%s%s"' % (up, e(poster), asset_v(poster)) if poster else "",
                        dims,
                        "".join('<source src="%s%s%s" type="%s">'
                                % (up, e(rel), asset_v(rel), kind)
                                for rel, kind in sources)))
        elif loop or poster:
            src = loop or poster
            size = png_size(ROOT / src)
            dims = ' width="%d" height="%d"' % size if size else ""
            img = ('<img class="app__media" src="%s%s%s" alt="%s"%s'
                   ' loading="lazy" decoding="async">'
                   % (up, e(src), asset_v(src), e("%s, in use" % app["name"]), dims))
            # A looping PNG cannot be paused the way a <video> can, so anyone
            # who asked not to be moved is served the still instead. <picture>
            # does that in markup: no script, and the choice is made before
            # the animation is ever fetched.
            if loop and poster:
                media = ('<picture><source media="(prefers-reduced-motion: reduce)"'
                         ' srcset="%s%s%s">%s</picture>'
                         % (up, e(poster), asset_v(poster), img))
            else:
                media = img
        else:
            media = ('<p class="app__empty">Recording on the way.</p>')

        # The frame IS the link, so the thing you want to click is the
        # thing you are looking at -- the same move the work rows make.
        # One control per app: there is no second "Open" to tab past,
        # and the word lives inside this link rather than beside it.
        #
        # Where there is a pointer, enhance.js says "Open" in the cursor
        # label it already runs for screenshots and work rows, and the
        # word hides itself. Where there is not -- a touch screen, or no
        # script at all -- the word stays put, because a screenshot that
        # is secretly clickable is not an affordance. The CSS and the
        # JS gate on the same media query, and a test holds them to it.
        frame = '<div class="app__frame">%s</div>' % media
        if usable(app.get("url")):
            frame = ('<a class="app__open" href="%s"%s>%s'
                     '<span class="app__open-word" aria-hidden="true">Open</span>'
                     '<span class="visually-hidden">Open %s%s</span></a>'
                     % (e(app["url"]), NEW_TAB, frame, e(app["name"]), NEW_TAB_NOTE))
        blurb = ('<p class="app__blurb">%s</p>' % e(app["blurb"])) if usable(app.get("blurb")) else ""
        panels.append(
            '        <div class="viewer__panel app__panel%s" id="app-%s" role="tabpanel"'
            ' aria-labelledby="apptab-%s">\n'
            '          %s\n'
            '          <div class="app__say"><h3 class="app__name">%s</h3>%s</div>\n'
            '        </div>' % (on, slug, slug, frame, e(app["name"]), blurb))

    return """
    <section class="band shell band--apps" aria-labelledby="apps">
%s
      <div class="apps" data-viewer>
%s
        <div class="viewer__tabs app__shelf" role="tablist" aria-label="%s">
%s
        </div>
      </div>
    </section>
""" % (band_bar(block.get("heading", "Apps"), "", heading_id="apps"),
       "\n".join(panels), e(block.get("heading", "Apps")), "\n".join(tabs))


def capabilities_block():
    """What I do, as two lists the arc is drawn through.

    The arc is the point of this section and it is NOT in here. What
    ships is two labelled lists and a claim; signal.js measures where
    the items landed and draws an ellipse through them. That split is
    deliberate and it is the bargain the rest of this site makes: with
    no JavaScript, or at a width where an ellipse would be nonsense,
    the section is two columns of plain text saying the same thing.

    Each item carries its row index. The arc has to pull the items
    sideways to sit against it -- the rows nearest the middle of the
    curve sit furthest out -- and `--row` is what lets the script
    address them without re-deriving the order from the DOM.

    The claim's line breaks are authored, like the hero's: the break
    before the last line is what sets it apart, and letting the measure
    decide it moves the break at every width.
    """
    block = SITE.get("capabilities") or {}
    cols = [c for c in block.get("columns", []) if c.get("items")]
    if len(cols) < 2:
        return ""
    claim = block.get("claim", "")
    lines = claim.split("\n") if usable(claim) else []
    claim_html = "".join(
        '<span class="cap__claim-line%s">%s</span>'
        % (" cap__claim-line--last" if i == len(lines) - 1 else "", e(line))
        for i, line in enumerate(lines))

    def column(col, side):
        n_rows = len(col["items"])
        items = "\n".join(
            '            <li class="cap__item" style="--row: %d; --bulge: %.4f">'
            '<span class="cap__pin" aria-hidden="true"></span>'
            '<span class="cap__name">%s</span>'
            '<span class="cap__line">%s</span></li>'
            % (n, _bulge(n, n_rows), e(i["title"]), e(i.get("line", "")))
            for n, i in enumerate(col["items"]))
        return ('        <div class="cap__col cap__col--%s">\n'
                '          <p class="cap__label">%s</p>\n'
                '          <ul class="cap__list">\n%s\n          </ul>\n'
                '        </div>' % (side, e(col["label"]), items))

    return """
    <section class="band shell band--cap" aria-labelledby="capabilities">
%s
      <div class="cap">
        <h3 class="cap__claim">%s</h3>
        <div class="cap__cols">
%s
%s
        </div>
      </div>
    </section>
""" % (band_bar(block.get("heading", "What I do"), "",
                heading_id="capabilities"),
       claim_html, column(cols[0], "a"), column(cols[1], "b"))


def build_index(projects):
    """The homepage: a hero, the work, and one way to get in touch.

    It used to say 557 words before the footer. It carried an availability
    badge, a portfolio-year label, a supporting paragraph, four stat
    blocks, a fanned stack of three cards, an "A bit about me" section
    duplicating /about, two bands of projects each with chips and a
    summary, and a "Let's talk" band repeating the email, LinkedIn and CV
    that the footer repeated again.

    Every one of those was defensible on its own and the sum was noise: a
    visitor arriving to see the work had to scroll past four asks and two
    biographies to reach it. What is left is a greeting, the work, and the
    same two buttons twice.
    """
    slugs = by_slug(projects)
    out = [head(
        "%s - %s" % (SITE["name"], SITE["title"]),
        page_description("home"),
        page_url="work",
        nav_current="work",
        hook=True,
    )]

    # Resolved before the hero, not with the index below it: the hero
    # shows the first three of these, so one list decides both and they
    # cannot drift into disagreeing about what the recent work is.
    sel = SITE.get("sections", {}).get("selected") or {}
    items = [i["slug"] for i in sel.get("items", []) if i.get("slug") in slugs]

    hero_img = SITE.get("heroImage") or SITE["profileImage"]
    psize = png_size(ROOT / hero_img)
    pdims = ' width="%d" height="%d"' % psize if psize else ""

    # Authored line breaks, same mechanism as before: the break is the
    # joke, and letting the measure decide it moves the break on every
    # viewport. Each line is its own block, so there is no <br> between
    # them -- a <br> between two blocks renders a phantom empty line.
    claim = SITE.get("heroClaim") or SITE["title"]
    claim_lines = claim.split("\n")
    # Each line sits in its own clip so it can slide up from behind one.
    # The outer span clips and the inner one moves -- the same two-element
    # shape as `masked()` further up, but on a CSS animation rather than
    # the IntersectionObserver, because the hero is on screen at load and
    # has nothing to scroll into.
    #
    # The clip is clip-path rather than overflow:hidden, and that is not a
    # style preference. The last line carries the selection frame, drawn
    # on pseudo-elements at `inset: -4px calc(-0.08em - 4px)` -- 4px
    # OUTSIDE the line box on every side, with handles on the corners.
    # overflow:hidden clips at the padding box and would cut all four
    # edges and every handle off it. clip-path clips at the border box and
    # takes negative insets, so the stylesheet opens it horizontally and
    # pads it vertically, and the frame survives the reveal intact.
    claim_html = "".join(
        '<span class="claim__reveal">'
        '<span class="claim__line%s">%s</span></span>'
        % (" claim__line--built" if i == len(claim_lines) - 1 else "", e(line))
        for i, line in enumerate(claim_lines))

    meta_line = SITE.get("heroMeta", "")
    meta_html = ('\n      <p class="opening__meta">%s</p>' % e(meta_line)
                 ) if usable(meta_line) else ""

    # The greeting, demoted from headline to eyebrow.
    #
    # It used to be line one of the h1, which spent a third of the
    # largest type on the site introducing a person rather than the
    # work. It is not worthless though -- it is the only warm thing
    # above the fold -- so it keeps its place in the reading order and
    # loses its weight. aria-hidden is NOT set: it is real text a
    # screen reader should read, just small.
    greeting = SITE.get("heroGreeting", "")
    greet_html = ('      <p class="opening__greeting">%s</p>\n' % e(greeting)
                  ) if usable(greeting) else ""

    # Four names, as text, under the ask.
    #
    # The nearest thing this page has to social proof, and the only
    # version of it that is honest right now: these are employers and
    # clients, not endorsements, so they are set as a sentence rather
    # than a logo wall. A logo wall implies permission that was never
    # asked for and a relationship -- "trusted by" -- that a job does
    # not make true.
    worked = SITE.get("workedWith", "")
    worked_html = ('\n      <p class="opening__worked">%s</p>' % e(worked)
                   ) if usable(worked) else ""

    # TWO BLOCKS, not one column. The hero used to stack portrait,
    # greeting, headline, meta and ask from the top and stop, leaving the
    # rest of the first screen empty. Now the headline takes the top and
    # everything that qualifies it is a foot row sitting on the fold, so
    # the first screen reads as one composition with air in the middle
    # instead of a pile of text with a gap under it.
    #
    # The foot used to carry three project covers on its right. They are
    # gone at the owner's call, so what is left spans the strip instead
    # of huddling in a 420px column beside them: who and where on the
    # left, the one way in on the right, both sitting on the fold.
    out.append(f"""
    <div class="shell hero-band">
    <section class="opening">
      <div class="opening__top">
        <figure class="opening__portrait">
          <img src="{e(hero_img)}{asset_v(hero_img)}" alt="Portrait of {e(SITE['name'])}"{pdims} decoding="async">
        </figure>
{greet_html}        <h1 class="opening__claim">{claim_html}</h1>
      </div>
      <div class="opening__foot">
        <div class="opening__says">{meta_html}{worked_html}
        </div>
        {ask_row()}
      </div>
    </section>
    </div>
""")

    # ── Selected work ────────────────────────────────────────────────
    # Every live project, in one index. The split into "three cards and a
    # More work line" existed because a cover card is expensive: three was
    # all that fit. A row costs a line, so the two tiers collapse into one
    # list and nothing is relegated to a footnote.
    if items:
        rows = "\n".join(index_row(slugs[sl], n)
                         for n, sl in enumerate(items, 1))
        bar = band_bar(sel.get("heading", "Selected work"),
                       work_span([slugs[sl] for sl in items]))
        out.append(f"""
    <section class="band shell band--work" id="work">
{bar}
      <ol class="index">
{rows}
      </ol>
    </section>
""")

    # ── What I do ── the capabilities arc ───────────────────
    # After the work and before the offer: what was done, then what
    # can be done, then how to start. The order is the argument.
    out.append(capabilities_block())

    # ── The apps shelf ────────────────────────────────
    out.append(apps_block())

    # ── Ways to work together ────────────────────────────────────────
    out.append(ways_block())

    # ── The closing ask ──────────────────────────────────────────────
    # The hero's ask again, in its loud form, plus the two things the
    # quiet version at the top deliberately leaves out.
    #
    # The proof line is here and not in the hero because it answers the
    # h1 rather than introducing it. "I build what I design" is the
    # claim the whole site rests on and until now the homepage asserted
    # it and changed the subject; this is the sentence that cashes it,
    # placed where a visitor who has just read five projects can check
    # it against what they saw.
    #
    # A ROW, not a column. The band used to stack heading, proof,
    # buttons and address down the left edge and leave the right half of
    # a 1440px screen empty -- the same lost space the hero was fixing,
    # repeated at the end of the page. The buttons now sit on the left,
    # where the signal's trace lands, and the two lines that qualify
    # them share a baseline with the buttons on the right.
    proof = SITE.get("buildProof", "")
    proof_html = ('<p class="close__proof">%s</p>\n        '
                  % e(proof)) if usable(proof) else ""
    out.append(f"""
    <section class="band shell band--close" id="contact">
      <h2 class="band__close">{e(SITE.get("closingLine", "Have something in mind?"))}</h2>
      <div class="close__row">
      {actions_row()}
        <div class="close__side">{proof_html}{reach_line()}
        </div>
      </div>
    </section>
""")

    out.append(foot(scripts=("hook.js", "signal.js")))

    # The homepage is served at two URLs on purpose. /work is what the nav
    # points at and what the canonical names, because "work" says what the
    # page is; / has to keep working because it is what people type and what
    # gets shared. Writing the same bytes to both avoids a redirect hop on
    # the most-shared URL in the site, and the shared canonical tells a
    # crawler which of the two is the real one, so there is no split.
    page = "\n".join(out)
    (ROOT / "index.html").write_text(page, encoding="utf-8")
    (ROOT / "work.html").write_text(page, encoding="utf-8")


def experience_list(index):
    """Company, role, years. Nothing else.

    This was a reverse-chronological history with a note under every job,
    a place, and a row of linked case studies -- the longest block on the
    page. The notes said in prose what the case studies say properly one
    click away, so they went and the link stayed.

    A company whose name IS a case study links straight to it. A company
    that ran more than one, and whose own name has no page, carries them
    in parentheses instead: "T-ledger (Konnect, Fissa3)". That rule is
    what produces the four rows without a special case for any of them.

    Years are hyphenated, not en-dashed. The brief wrote "2024-now" with
    an en dash; every year on the site is a hyphen, and TestNoEmDashes
    bans en dashes in anything a visitor can see.
    """
    roles = SITE.get("experience") or []
    if not roles:
        return ""
    # Same bar as Selected work on the homepage, and the same rule for
    # what goes in it: counted, and spanned off the years already
    # written down rather than typed next to them.
    span = year_span(job.get("years", "") for job in roles)
    rows = []
    for job in roles:
        company = job.get("company", "")
        linked = [index[s] for s in job.get("projects", []) if s in index]
        own = next((x for x in linked if x["title"] == company), None)
        if own:
            name = '<a href="projects/%s">%s</a>' % (e(own["slug"]), e(company))
        elif linked:
            inner = ", ".join('<a href="projects/%s">%s</a>'
                              % (e(x["slug"]), e(x["title"])) for x in linked)
            name = "%s (%s)" % (e(company), inner)
        else:
            name = e(company)
        rows.append(
            '        <li class="job">'
            '<span class="job__company">%s</span>'
            '<span class="job__role">%s</span>'
            '<span class="job__years">%s</span>'
            '</li>' % (name, e(job.get("role", "")), e(job.get("years", ""))))
    return """
    <section class="band shell band--jobs" aria-labelledby="experience">
%s
      <ul class="jobs">
%s
      </ul>
    </section>
""" % (band_bar(SITE.get("experienceHeading", "Experience"), span,
                heading_id="experience"),
       "\n".join(rows))


def values_block():
    """How I work, as a paragraph or as a list of claims.

    It was "Values I believe in": an intro paragraph, numbered counters
    and a longer body under each. The numbers implied a ranking that was
    never meant, and the intro explained what the three items already
    say.

    Then it was three lines, each an imperative and its consequence --
    "Stay next to the build." / "Design that stops at handoff gets built
    as something else." Which is a shape, and the shape is the problem:
    a parallel triplet of maxims is the single most machine-written
    thing a person can put on a portfolio. The content was fine. It
    reads as prose and as a human the moment it stops being a list.

    So `body` renders a paragraph and `items` renders the list, and the
    data decides which. Both are supported because the list is still the
    right form for a page that genuinely has three separate claims to
    make; this page turned out to have one.
    """
    block = SITE.get("values") or {}
    heading = block.get("heading", "How I work")
    body = block.get("body", "")
    if usable(body):
        inner = '      <p class="values__prose">%s</p>' % e(body)
    else:
        items = [i for i in block.get("items", [])
                 if usable(i.get("label")) and usable(i.get("body"))]
        if not items:
            return ""
        rows = "\n".join(
            '        <li class="value">'
            '<strong class="value__label">%s</strong> '
            '<span class="value__body">%s</span></li>'
            % (e(i["label"]), e(i["body"])) for i in items)
        inner = "      <ul class=\"values\">\n%s\n      </ul>" % rows
    # The bar carries no count: one paragraph is not a list, and "01"
    # opposite it would be counting for the sake of the pattern.
    return """
    <section class="band shell band--values" aria-labelledby="values">
%s
%s
    </section>
""" % (band_bar(heading, "", heading_id="values"), inner)


def build_about(index):
    """About: the headline, one paragraph, the jobs, the tools, how I work.

    478 words before this. Four paragraphs of intro, a "Six years and four
    companies" line, a note under every job, three grouped tool lists and
    a numbered values section with its own introduction.

    THE PORTRAIT CAME BACK, and the round trip is worth writing down
    because the two halves of it were each reasonable and together they
    deleted the man from his own site.

    It went out of here on the argument that it was "the same
    photograph the homepage hero now opens with, one click away, and
    this page is a page of words". Later the desktop hero dropped it
    too -- at 76px beside a 136px headline it was a thumbnail
    competing with the loudest thing on the page, and the first screen
    was 148px over budget -- on the argument that "it is still the
    first thing on /about".

    Each rule cited the other. Neither was wrong on its own day. The
    net was that above 1100px, which is every laptop a recruiter opens
    this on, there was no photograph of him anywhere on the site: this
    page's only <img> was a Figma logo, and the hero's figure was
    display:none. The share card still had a face, so links looked
    right and nobody saw it.

    So it comes back HERE rather than to the desktop hero, because
    this is the page someone opens to find out who they would be
    working with, and because the hero's two measured objections --
    the thumbnail next to the headline, the fold budget -- are real
    and are not reopened by putting it on a different page.

    test_the_face_is_on_the_site_at_every_width is what stops the
    round trip happening a third time: it reads the hiding rules out
    of the stylesheet and fails if there is any width where every
    portrait on the site is switched off at once.
    """
    out = [head("About - %s" % SITE["name"],
                page_description("about"),
                image=SITE.get("shareImage") or SITE["profileImage"],
                page_url="about",
                nav_current="about",
                og_type="profile",
                image_alt="%s - %s, %s" % (SITE["name"], SITE["title"],
                                           SITE.get("location", "")))]
    # The same file the homepage hero uses, not a second crop of the
    # same face: framing lives in the image (cropped square on the way
    # in, see site/_src), so both pages get it right for free, and a
    # reader who arrives from the homepage has it cached.
    face = SITE.get("heroImage") or SITE.get("profileImage")
    portrait_html = ""
    if usable(face) and (ROOT / face).is_file():
        fsize = png_size(ROOT / face)
        fdims = ' width="%d" height="%d"' % fsize if fsize else ""
        portrait_html = (
            '\n        <figure class="about__portrait">'
            '<img src="%s%s" alt="Portrait of %s"%s decoding="async">'
            '</figure>' % (e(face), asset_v(face), e(SITE["name"]), fdims))

    intro = SITE.get("aboutIntro") or {}
    heading = intro.get("heading") or "About"
    # No <br> between the lines: .mask and .mask__in are both display:block,
    # so a <br> between two of them renders a phantom empty line box.
    intro_heading = "".join(masked(line) for line in heading.split("\n"))
    intro_body = "\n        ".join(
        "<p>%s</p>" % e(x) for x in intro.get("paragraphs", []) if usable(x))

    # Chips with the real marks, not a line of names.
    #
    # The About rewrite flattened this to "Figma \u00b7 Framer \u00b7 ..." because
    # the brief capped the page at 160 words and the toolkit was three
    # labelled groups costing about sixteen. The flattening threw out the
    # logos with the labels, which was the wrong half to lose: a mark is
    # an image, so it costs the budget NOTHING, and a row of marks is
    # read in one glance where a list of names has to be read.
    #
    # Same seven tools, same seven words. tool_chips supplies the mark
    # when assets/tools/<slug> exists and a monogram when it does not,
    # and it is the same function the case studies use, so the two
    # cannot drift.
    tools = SITE.get("tools") or []
    tools_html = ""
    if tools:
        tools_html = """
        <div class="about__tools">
          <p class="band__title" id="tools">%s</p>
          %s
        </div>""" % (e(SITE.get("toolsHeading", "Tools")), tool_chips(tools))

    # NO CV AND LINKEDIN UNDER THE BUTTONS. They sat in the closing
    # band's right-hand column, and the footer of the same page carries
    # both about eighty pixels below -- close enough to be in the same
    # glance. The footer is the right home for them: it is on every page
    # rather than this one, and a reader looking for a CV looks at the
    # bottom of a site, not at the end of an About page.
    #
    # The band is a heading and the two actions now, which is the shape
    # every other closing band on the site has.

    # THE SAME SHAPE AS THE HOMEPAGE, which it did not have. That page
    # opens with a headline across the full column and a foot row under
    # it -- what qualifies the claim on the left, something to look at on
    # the right. This one opened with a pink headline at two thirds the
    # size, a narrow column of prose, and the right half of the screen
    # empty, and then a separate band for seven logos. Read one after the
    # other they did not look like the same site.
    #
    # So the tools come up into the foot row, where the homepage keeps
    # its covers, and the band they had to themselves goes. Same
    # structure, same hairline, same two columns.
    out.append(f"""
    <div class="shell about">
      <section class="about__lead">{portrait_html}
        <h1 class="about__statement">{intro_heading}</h1>
        <div class="about__foot">
          <div class="about__intro prose">
            {intro_body}
          </div>{tools_html}
        </div>
      </section>
    </div>
{experience_list(index)}{values_block()}
    <section class="band shell band--close">
      <h2 class="band__close">{e(SITE.get("closingLine", "Have something in mind?"))}</h2>
      {actions_row()}
    </section>
""")
    out.append(foot())
    (ROOT / "about.html").write_text("\n".join(out), encoding="utf-8")


def build_project(project, prev_p, next_p):
    d = project["_dir"]
    # A cover doubles as the link preview, and most covers here are full-page
    # screenshots — 900x4009 in the worst case. Every platform crops a preview
    # to about 1.91:1, so those arrived as an unrecognisable band lifted out of
    # the middle of a page. tools/make-share-cards.py renders a proper
    # 1200x630 card where one is needed; use it when it exists.
    # EVERY page previews as the site card, case studies included.
    #
    # Each case study used to carry its own assets/share.jpg, and all
    # three that had one were the CLIENT's asset rather than a card
    # about this work: InstaDeep's corporate logo lockup, and
    # screenshots of Steer's and Groupado's marketing homepages. So
    # posting a case study to LinkedIn previewed as that company's
    # advertising, with nothing on it to say whose portfolio it was --
    # and in InstaDeep's case it put a company's brand mark forward as
    # the preview for a personal site. Konnect had no card at all and
    # fell through to a 900x640 screenshot that a scraper crops to
    # 1.91:1 and shows a slice of.
    #
    # One card instead: 1200x630, the name, the claim, the face and
    # the four clients. The share.jpg files are left on disk, so a
    # project that is given a real card of its own can have this
    # changed back for it.
    og_img = SITE.get("shareImage") or "projects/%s/%s" % (d, project["cover"])
    out = [head(
        "%s - %s" % (project["title"], SITE["name"]),
        # summary is body copy — 3-4 sentences, up to 346 chars. Google cuts at
        # ~155, so a dedicated description is written for the slot.
        project.get("description") or project["summary"],
        depth=1,
        image=og_img,
        page_url="projects/%s" % project["slug"],
        # A case study is a written piece, not a site. og:type was hardcoded
        # "website" on all twelve pages.
        og_type="article",
        image_alt="%s - %s" % (project["title"], project["tagline"])
            if usable(project.get("tagline")) else project["title"],
    )]

    def facts_block(label, rows):
        if not rows:
            return ""
        body = "".join(
            '<div class="facts__row"><dt>%s</dt><dd>%s</dd></div>' % (e(k), e(v))
            for k, v in rows)
        return ('<div class="facts-group"><p class="facts-group__label">%s</p>'
                '<dl class="facts">%s</dl></div>' % (e(label), body))

    # engagement facts and craft facts answer different questions, so they are
    # two labelled blocks rather than one undifferentiated table
    engagement = [(f.capitalize(), project[f]) for f in FACTS if usable(project.get(f))]
    facts_html = facts_block("The engagement", engagement)
    # Platforms and Toolkit are groups whose label already names the field, so
    # they render as bare values — a "Platforms" row under a "Platforms" heading
    # says the same word twice.
    if project.get("platforms"):
        facts_html += ('<div class="facts-group"><p class="facts-group__label">Platforms</p>'
                       '<p class="facts-group__value">%s</p></div>'
                       % e(", ".join(project["platforms"])))
    if project.get("tools"):
        facts_html += ('<div class="facts-group"><p class="facts-group__label">Toolkit</p>'
                       '%s</div>' % tool_chips(project["tools"], depth=1))

    # Research numbers read as findings when they are set large with a short
    # caption underneath, rather than as a row of small stats in the header.
    metrics_html = ""
    if project.get("metrics"):
        cells = "".join(
            '<div class="insight"><span class="insight__value">%s</span>'
            '<span class="insight__label">%s</span></div>' % (e(m["value"]), e(m["label"]))
            for m in project["metrics"]
        )
        metrics_html = ('<section class="insights shell" aria-label="Research at a glance">'
                        '<div class="insights__grid">%s</div></section>' % cells)

    links_html = ""
    if project.get("links"):
        items = "".join(
            link_btn(l["label"], l["url"], 1, rel_attr=' rel="noopener"')
            for l in project["links"]
        )
        links_html = '<div class="btn-row">%s</div>' % items

    tags_html = ""
    if project.get("tags"):
        tags_html = '<ul class="tags">%s</ul>' % "".join(
            "<li>%s</li>" % e(t) for t in project["tags"])

    # BUILD.md: skip any field whose value starts with TODO. That has to hold
    # for prose too, not just the facts table — a placeholder tagline or an
    # unwritten section body would otherwise ship straight to the page.
    tagline_html = ('<p class="project__tagline">%s</p>' % e(project["tagline"])
                    if usable(project.get("tagline")) else "")

    csize = png_size(ROOT / "projects" / d / project["cover"])
    cover_dims = ' width="%d" height="%d"' % csize if csize else ""

    # A section whose body is still a placeholder and which has no images has
    # nothing to render, so it is dropped rather than left as a bare heading.
    live_sections = [
        sec for sec in project.get("sections", [])
        if usable(sec.get("body")) or sec.get("images")
    ]

    # A highlights page keeps the headings and the screens and drops the
    # prose. Sections with nothing to show once the prose goes are dropped
    # whole: a heading over an empty div is worse than no section. The source
    # dicts are copied rather than mutated -- load_projects() hands out the
    # parsed JSON itself, and blanking a body in place would also blank it for
    # write_sitemap and the figure count.
    if page_format(project) == "highlights":
        # `viewer` is dropped alongside the prose. The component browser is a
        # case-study device -- it shows one board at a time behind a tablist,
        # which is the right call when surrounding prose is walking the reader
        # through them one by one. On a gallery page there is no prose to do
        # that walking, so a tabbed frame just hides six of seven boards
        # behind controls nobody has been given a reason to click. Same
        # images, laid out flat.
        live_sections = [dict(sec, body="", viewer=False) for sec in live_sections
                         if sec.get("images") or sec.get("autoImages")]

    # Asymmetric header: narrative on the left, facts pinned on the right.
    toc_html = ""
    toc_items = [sec for sec in live_sections if sec.get("id")]
    # A highlights page has no prose to navigate, so its TOC would be a list
    # of links to image blocks.
    if len(toc_items) > 2 and page_format(project) != "highlights":
        rows = "".join(
            '<li><a href="#%s">%s</a></li>' % (e(sec["id"]), e(sec["heading"]))
            for sec in toc_items)
        toc_html = ('<nav class="toc" aria-label="On this page">'
                    '<p class="toc__label">On this page</p>'
                    '<ol class="toc__list">%s</ol></nav>' % rows)

    # One tint for the whole article: every shot inside inherits it through a
    # custom property, so a case study reads as a single colour world rather
    # than a column of unrelated white boxes.
    _tint = project_tint(project)
    tint_attr = ' data-tint="%s"' % _tint if _tint else ""

    # The sidebar has to stick for the length of the article, so it sits in a
    # grid whose height is the whole reading section — not inside the header,
    # where its containing block ended after a couple of hundred pixels.
    # Title, cover and insights stay full width above that grid.
    out.append(f"""
    <article class="project"{tint_attr}>
      <div class="progress" aria-hidden="true"><span class="progress__bar"></span></div>

      <header class="shell project__head">
        <p class="eyebrow">{e('Project' if page_format(project) == 'highlights' else 'Case study')}</p>
        <h1>{masked(project['title'])}</h1>
        {tagline_html}
        <p class="prose project__summary">{e(project['summary'])}</p>
        {tags_html}
        {links_html}
      </header>

      <figure class="cover-band">
        <!-- decorative: the <h1> immediately above names the project, so an
             alt of "<title> cover" only repeats it. -->
        <img src="{e(d)}/{e(project['cover'])}" alt=""{cover_dims} loading="eager" decoding="async">
      </figure>

      {metrics_html}

      <div class="project__layout shell">
        <aside class="project__meta">
          {toc_html}
          {facts_html}
        </aside>
        <div class="project__main">
""")

    # The expand-all control. Hidden until JS wires it, the same contract
    # as every other enhancement here: with script off each <summary>
    # still opens on its own, so nothing on screen offers a control that
    # cannot work. Only rendered when there is more than one section --
    # "expand all" over a single section is noise.
    if len(live_sections) > 1:
        out.append(
            '<div class="sections__control" hidden>'
            '<button type="button" class="sections__toggle" aria-expanded="false">'
            'Expand all</button></div>')

    # A leading "01" claims a position in a sequence. On a page with exactly
    # one live section there is no sequence, and the number reads as a
    # numbering bug rather than as structure -- most visibly on the highlights
    # pages whose single survivor is titled "The outcome", where "01 The
    # outcome" invites the question "the outcome of what?".
    # §9.F of the taste skill bans section-number eyebrows outright: "if the
    # user can count, they don't need the label". The headers read
    # "01 · Product · DeepPCB" and the number carried nothing the ordered
    # table of contents beside them does not already carry. The phase stays,
    # because the same rule asks eyebrows to NAME the topic in plain
    # language, which "Product" / "System" / "States" does.
    #
    # The flag is kept rather than deleted: a section with no phase then
    # renders no eyebrow at all, which is the behaviour this guards.
    numbered = False

    def eyebrow(idx, section):
        """The `NN · PHASE` line above a section heading.

        pleurat.com runs this on every case study and it is the device that
        makes one "easy to explore": the eyebrow carries the generic stage
        name, which frees the heading itself to be a sentence rather than a
        label. Scannable and in a voice, instead of one or the other.

        The number used to live INSIDE the h2, which also meant its text
        content was the string "01DeepPCB" -- no separator, so that is what
        a screen reader announced and what the table of contents inherited.
        Out here it is a sibling, and the heading is just the heading.

        `phase` is optional. Where a section has none the eyebrow is the
        number alone, which is exactly what shipped before, so no project
        has to be rewritten for this to be safe.
        """
        phase = section.get("phase")
        bits = []
        if numbered:
            bits.append('<span class="project__num">%02d</span>' % idx)
        if usable(phase):
            bits.append('<span class="project__phase">%s</span>' % e(phase))
        if not bits:
            return ""
        # aria-hidden on the whole line: the number is decorative and the
        # phase repeats what the heading under it already says. Announcing
        # "zero one overview, overview" helps nobody.
        # A span, not a p. <summary>'s content model is phrasing content
        # optionally intermixed with heading content, and a <p> is flow
        # content -- it renders fine and is invalid to the parser.
        return ('<span class="project__eyebrow" aria-hidden="true">%s</span>'
                % '<span class="project__eyebrow-sep"></span>'.join(bits))

    for idx, section in enumerate(live_sections, start=1):
        num_html = eyebrow(idx, section)
        section_imgs = section.get("images", [])
        if section.get("autoImages"):
            section_imgs = section_imgs + auto_images(d, section["autoImages"])
        # a section marked "viewer" renders as a browsable frame instead of a grid
        # ── collapsible section ────────────────────────────────────
        # Fixerloop measured 26,747px, about 35 screens for one case
        # study, and the owner's read was that there is too much in it.
        # There is. The answer is not to delete the work; it is to stop
        # requiring that all of it be scrolled past to reach the end.
        #
        # <details> rather than a scripted accordion, because it is the
        # one disclosure widget that needs no script: <summary> is already
        # a button to the keyboard and to assistive tech, it already
        # carries its own expanded state, and it still opens with
        # JavaScript off. The JS added for this does only the TOC wiring
        # and the expand-all control -- never the opening itself.
        #
        # The FIGURES go inside. They were siblings following each
        # section, so collapsing a section alone would have hidden 500
        # words and left 21 screenshots exactly where they were.
        open_attr = " open" if section_opens(idx, section, live_sections) else ""
        count_html = screen_count(section_imgs)
        if section.get("viewer") and section_imgs:
            out.append(f"""
      <details class="project__section" id="{e(section.get('id',''))}"{open_attr}>
        <summary class="section__summary">
{num_html}
          <h2>{e(section['heading'])}</h2>
          {count_html}
        </summary>
        <div class="section__body">
        {('<div class="prose">%s</div>' % paragraphs(section.get("body"))) if usable(section.get("body")) else ""}
        {viewer(section_imgs, d, depth=1, label=section['heading'])}
        </div>
      </details>
""")
            continue
        figs = "\n".join(figure(img, d, depth=1) for img in section_imgs)
        # A grid of phone screens wants more, narrower columns. `.get("src")`
        # rather than `["src"]`: a motion entry carries `video`/`poster` and no
        # `src` at all, and indexing it here is what broke the build the first
        # time a clip was added. A clip is never a phone screen, so it counts
        # as not-a-phone and a section containing one keeps the normal grid.
        phones = sum(1 for img in section_imgs
                     if img.get("src")
                     and is_phone(png_size(ROOT / "projects" / d / img["src"])))
        variant = " shots--phone" if section_imgs and phones == len(section_imgs) else ""
        body_html = ('<div class="prose">%s</div>' % paragraphs(section.get("body"))
                     if usable(section.get("body")) else "")
        figs_html = ('\n      <div class="shots%s">\n%s\n      </div>' % (variant, figs)) if figs else ""
        out.append(f"""
      <details class="project__section" id="{e(section.get('id',''))}"{open_attr}>
        <summary class="section__summary">
{num_html}
          <h2>{e(section['heading'])}</h2>
          {count_html}
        </summary>
        <div class="section__body">
        {body_html}{figs_html}
        </div>
      </details>
""")

    nav = []
    if prev_p:
        nav.append('<a class="pager__link pager__link--prev" href="%s">'
                   '<span>Previous</span><strong>%s</strong></a>'
                   % (e(prev_p["slug"]), e(prev_p["title"])))
    if next_p:
        nav.append('<a class="pager__link pager__link--next" href="%s">'
                   '<span>Next project</span><strong>%s</strong></a>'
                   % (e(next_p["slug"]), e(next_p["title"])))
    out.append("""
        </div><!-- /.project__main -->
      </div><!-- /.project__layout -->

      <nav class="shell pager" aria-label="More projects">
        %s
      </nav>
    </article>
""" % "\n        ".join(nav))

    out.append(foot(depth=1))
    (ROOT / "projects" / ("%s.html" % project["slug"])).write_text(
        "\n".join(out), encoding="utf-8")


# ─────────────────────────────────────────── main

def write_sitemap(projects):
    """sitemap.xml + robots.txt, but only once site.url is set.

    A sitemap of relative paths is worse than none — it tells a crawler
    nothing it could not already reach, and an absolute one built on the
    wrong host would point every URL somewhere that does not exist.
    """
    base = (SITE.get("url") or "").rstrip("/")
    if not base:
        return 0
    # <lastmod> per page, from the JSON that page is generated out of, so a
    # crawler can tell which single case study changed instead of re-fetching
    # twelve pages. Project pages get their own content.json date; the home
    # and about pages are driven by site.json, which is also the floor for
    # everything else, so they use the site-wide stamp.
    site_iso = content_updated()[0]

    by_page = {}
    for p in projects:
        src = ROOT / "projects" / p["_dir"] / "content.json"
        if src.is_file():
            own = datetime.date.fromtimestamp(src.stat().st_mtime).isoformat()
            # max, not the project's own date: site.json drives the shared
            # head, nav and footer, so editing it really does change every
            # page. Claiming otherwise would be a lie a crawler acts on.
            by_page["projects/%s" % p["slug"]] = max(own, site_iso)

    def stamp(page):
        return by_page.get(page, site_iso)

    # The clean URLs, matching each page's own canonical. index.html is
    # deliberately absent: it is the same bytes as /work, which is the
    # canonical of the pair, and listing both would ask a crawler to decide
    # something the canonical already decided.
    pages = ["work", "about"] + [
        "projects/%s" % p["slug"] for p in projects]
    urls = "\n".join(
        "  <url><loc>%s/%s</loc><lastmod>%s</lastmod></url>"
        % (base, e(page), stamp(page)) for page in pages)
    (ROOT / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n%s\n</urlset>\n' % urls,
        encoding="utf-8")
    (ROOT / "robots.txt").write_text(
        "User-agent: *\nAllow: /\n\nSitemap: %s/sitemap.xml\n" % base, encoding="utf-8")
    return len(pages)


#: What the homepage word budget does NOT count, beyond the nav and footer.
#:
#: The brief excludes project names. It does not excuse tags or years, so
#: those are counted. js-copy-fallback is the mailto twin of the copy
#: button: it is in the DOM for a visitor with no Clipboard API and is
#: display:none for everyone else, so counting it would charge the page
#: for words almost nobody sees.
HOME_NOT_COPY = frozenset({"card__name", "more-work__name", "js-copy-fallback"})


def body_words(path, drop=frozenset()):
    """Visible words on a built page, excluding the chrome.

    The brief caps the homepage at 60 words of body copy and the about
    page at 160, so the build counts them and the test asserts them --
    a budget nobody measures is a budget nobody keeps.

    Dropped: the nav, the footer, anything hidden from sight, and any
    class named by the caller. The homepage passes its project names,
    which the brief excludes from the count.
    """
    from html.parser import HTMLParser

    class Counter(HTMLParser):
        SKIP = {"script", "style", "nav", "footer", "header", "head"}

        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.stack, self.depth, self.words = [], 0, []

        def handle_starttag(self, tag, attrs):
            if tag in ("br", "img", "input", "meta", "link", "hr", "source"):
                return
            cls = (dict(attrs).get("class") or "").split()
            hide = tag in self.SKIP or "visually-hidden" in cls or any(c in drop for c in cls)
            self.stack.append((tag, hide))
            if hide:
                self.depth += 1

        def handle_endtag(self, tag):
            for i in range(len(self.stack) - 1, -1, -1):
                if self.stack[i][0] == tag:
                    self.depth -= sum(1 for _, h in self.stack[i:] if h)
                    del self.stack[i:]
                    return

        def handle_data(self, data):
            if self.depth == 0:
                self.words += re.findall(r"[A-Za-z0-9][A-Za-z0-9'\u2019@./+-]*", data)

    c = Counter()
    c.feed(Path(path).read_text(encoding="utf-8"))
    return len(c.words)


def build_contact_redirect():
    """/contact, kept alive as a redirect and nothing else.

    The page is gone -- it existed to hold the Cal embed, and the embed
    went when it turned out Cal's free plan paints an unremovable white
    attribution bar across a near-black page.

    The URL is NOT gone, and the commit that removed the page said it
    was, which was wrong: /contact is live, returns 200, sits in the
    published sitemap and carries its own canonical. Deleting the file
    would 404 an indexed page and break every link anyone has to it.

    So: the GitHub Pages pattern for a moved page on a host with no
    redirect rules -- a refresh and a canonical at the destination, plus
    a real link for anything that honours neither. No noindex: the
    canonical is what passes the signal on to /work, and noindex would
    stop it being read.

    It is deliberately NOT in the sitemap. A sitemap lists destinations.

    Everything this page used to say now sits in the homepage's closing
    band -- the address as text, the reply time, both actions -- under
    the id this points at.
    """
    target = "/#contact"
    canonical = "%s/work" % SITE["url"].rstrip("/")
    (ROOT / "contact.html").write_text("""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Contact - %s</title>
<link rel="canonical" href="%s">
<meta http-equiv="refresh" content="0; url=%s">
%s
<style>
  body { margin:0; min-height:100vh; display:grid; place-items:center;
         background:%s; color:%s; font:400 16px/1.5 system-ui, sans-serif; }
  a { color:%s; }
</style>
</head>
<body>
  <p>Taking you to the contact section&hellip;
     <a href="%s">Continue</a> if nothing happens.</p>
  <!-- The meta refresh above is the no-JavaScript path and fires on its
       own. This runs first where scripts are on, which matters: an
       outside reviewer reported landing on "This page has moved" from a
       cached old page, and whatever the browser was doing with the
       refresh, a visitor should never READ this page. replace() rather
       than assign() so the stub does not take a slot in history and
       trap the back button. -->
  <script>location.replace("%s");</script>
</body>
</html>
""" % (e(SITE["name"]), e(canonical), e(target),
       stub_og("Contact %s" % SITE["name"],
               "The address, the reply time and both ways to start."),
       e(TOKENS["color"]["bg"]), e(TOKENS["color"]["text"]),
       e(TOKENS["color"]["accent"]), e(target), e(target)), encoding="utf-8")



def stub_og(title, description):
    """The four tags a link preview needs, for a page that is a hop.

    /call and /contact are redirects, not destinations, and neither is
    in the sitemap -- so for a long time neither carried Open Graph
    tags, on the reasoning that nobody shares a hop.

    People share hops. /call is what the header button points at, which
    makes it the URL somebody copies out of a right-click menu and
    pastes into a message, and a paste with no tags previews as a bare
    link with the domain under it. LinkedIn's Post Inspector reports
    exactly that as two warnings. Four tags and the same card the rest
    of the site uses, and every URL on this domain previews.

    This does not fight the noindex on /call: noindex is about search
    results and Open Graph is about what a chat window draws. The two
    have nothing to say to each other.
    """
    img = SITE.get("shareImage") or SITE.get("profileImage")
    tags = [
        '<meta property="og:type" content="website">',
        '<meta property="og:site_name" content="%s">' % e(SITE["name"]),
        '<meta property="og:title" content="%s">' % e(title),
        '<meta property="og:description" content="%s">' % e(description),
    ]
    if img:
        tags.append('<meta property="og:image" content="%s%s">'
                    % (e(abs_url(img)), asset_v(img)))
        tags.append('<meta property="og:image:alt" content="%s - %s">'
                    % (e(SITE["name"]), e(SITE["title"])))
    tags.append('<meta name="twitter:card" content="summary_large_image">')
    return "\n".join(tags)


def build_call_redirect():
    """/call, the bookable address on this domain.

    Same mechanism as build_contact_redirect and a different purpose.
    That one preserves a URL the site used to serve; this one creates a
    URL the site never had, so that the booking address is something
    Abdou can say out loud and write in an email.

    THE CANONICAL IS DELIBERATELY ABSENT and robots is noindex. /contact
    carries a canonical because it had years of inbound signal to pass
    on to a real page here. /call has none to pass, and the only place
    it could point is off-site, which is not what a canonical is for. A
    redirect with nothing of its own to say should stay out of the
    index; the pages worth finding are already in the sitemap.

    GitHub Pages has no redirect rules -- no vercel.json, no _redirects,
    no .htaccess, just CNAME and .nojekyll -- so this is a directory
    with an index.html in it, which is the only server-independent way
    to own a path. The trailing slash in CALL_PATH is what makes
    /call and /call/ both resolve.
    """
    target = BOOKING_URL
    out = ROOT / "call"
    out.mkdir(exist_ok=True)
    (out / "index.html").write_text("""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Book a call - %s</title>
<meta name="robots" content="noindex">
<meta http-equiv="refresh" content="0; url=%s">
%s
<style>
  body { margin:0; min-height:100vh; display:grid; place-items:center;
         background:%s; color:%s; font:400 16px/1.5 system-ui, sans-serif;
         padding:24px; text-align:center; }
  a { color:%s; }
</style>
</head>
<body>
  <p>Opening the booking page&hellip;<br>
     <a href="%s">Book a 30-minute call</a> if nothing happens.</p>
  <!-- The meta refresh is the no-JavaScript path. This runs first where
       scripts are on; replace() rather than assign() so the hop does not
       take a slot in history and trap the back button on the way out. -->
  <script>location.replace("%s");</script>
</body>
</html>
""" % (e(SITE["name"]), e(target),
       stub_og("Book a call with %s" % SITE["name"],
               "A 30-minute intro. Tell me what you are building and "
               "where the design is stuck."),
       e(TOKENS["color"]["bg"]), e(TOKENS["color"]["text"]),
       e(TOKENS["color"]["accent"]), e(target), e(target)), encoding="utf-8")


def build_404():
    """The page a bad link lands on.

    GitHub Pages serves /404.html for any path it cannot find, and
    without one it serves its own: a bare page with GitHub's branding,
    no nav, and no route back here. /projects/fixerloop already 404s
    today, and /contact links are about to start arriving at URLs this
    build no longer writes, so this is not hypothetical.

    EVERY PATH ON THIS PAGE IS ABSOLUTE. It renders at /anything, and
    /deep/missing/path would resolve "assets/styles.css" against
    /deep/missing/ -- an error page with no stylesheet, which is the
    worst possible page to get wrong. That is what head(up="/") is for.

    Not in the sitemap, for the obvious reason.
    """
    out = [head("Page not found - %s" % SITE["name"],
                "That link points at something this site no longer has.",
                up="/")]
    out.append("""
    <section class="band shell band--close">
      <h1 class="band__close">That link has nothing behind it.</h1>
      <p class="close__proof">Either it moved, or it never existed. The work
         is all still here.</p>
      <p class="reach">
        <a class="reach__addr" href="/work">Selected work</a>
        <span class="reach__sep" aria-hidden="true"> \u00b7 </span>
        <a class="reach__addr" href="/about">About</a>
      </p>
    </section>
""")
    out.append(foot(up="/"))
    (ROOT / "404.html").write_text("\n".join(out), encoding="utf-8")


FONT_SRC = re.compile(r"url\('(fonts/[^']+\.woff2)(\?v=[0-9a-f]+)?'\)")


def write_fonts_css():
    """Stamp each font file's hash into its own @font-face URL.

    MEASURED BUG, and the comment in `head` warns about the shape of it
    without catching this instance. The preload asked for

        assets/fonts/bricolage-variable.woff2?v=e8a27852

    and @font-face asked for

        assets/fonts/bricolage-variable.woff2

    Two URLs, so two cache entries, so BOTH FACES WERE DOWNLOADED TWICE
    and the preload bought nothing. From the live waterfall: the preload
    landed at 784ms and the request @font-face actually waits on did not
    start until 1234ms and finished at 1524.

    That is what a visitor sees as "it bugs for a second and then the
    animation starts". First paint lands at ~976ms in the fallback face,
    the display face swaps in around 1.5s, and the hook -- which waits
    on document.fonts.ready -- cannot begin until then either. So the
    first screen is a reflowing headline in the wrong face with the rest
    of the hero still hidden, for about 600ms, and then everything moves
    at once.

    Stamping the hash here makes the two URLs identical, which is the
    whole fix: one request, served to both. It also means the font URL
    is finally cache-busted at the place that actually requests it --
    before this, the hash was only ever on a URL nothing else asked for.

    Idempotent: the hash is of the woff2 bytes, so a second run writes
    the same text and the build stays a no-op.
    """
    path = ROOT / "assets" / "fonts.css"
    css = path.read_text(encoding="utf-8")
    out = FONT_SRC.sub(
        lambda m: "url('%s%s')" % (m.group(1), asset_v("assets/" + m.group(1))),
        css)
    if out != css:
        path.write_text(out, encoding="utf-8")
    return len(FONT_SRC.findall(out))


def main():
    projects = load_projects()
    # Before anything that links to fonts.css: patching it changes its
    # own hash, and the pages have to carry the patched one.
    n_fonts = write_fonts_css()
    n_vars = write_tokens_css()
    build_index(projects)
    build_about(by_slug(projects))
    for i, p in enumerate(projects):
        build_project(p, projects[i - 1] if i else None,
                      projects[i + 1] if i + 1 < len(projects) else None)
    build_contact_redirect()
    build_call_redirect()
    build_404()
    n_urls = write_sitemap(projects)

    # autoImages boards are figures on the page like any other, so they
    # belong in this count. Leaving them out made the line under-report by
    # however many exports were sitting in a components/ folder -- quietly,
    # and by more the more the feature got used.
    imgs = 0
    for p in projects:
        for s in p.get("sections", []):
            imgs += len(s.get("images", []))
            if s.get("autoImages"):
                imgs += len(auto_images(p["_dir"], s["autoImages"]))
    print("fonts.css    %d faces, hashed at the @font-face url" % n_fonts)
    print("tokens.css   %d custom properties" % n_vars)
    sel = SITE.get("sections", {}).get("selected", {})
    print("index.html   %d rows, %d words of body copy"
          % (len(sel.get("items", [])),
             body_words(ROOT / "index.html", drop=HOME_NOT_COPY)))
    print("about.html   %d jobs, %d values, %d words"
          % (len(SITE.get("experience", [])),
             len((SITE.get("values") or {}).get("items", [])),
             body_words(ROOT / "about.html", drop={"js-copy-fallback"})))
    print("projects/    %d pages, %d figures" % (len(projects), imgs))
    if n_urls:
        print("sitemap.xml  %d URLs, robots.txt written" % n_urls)
    else:
        print('sitemap.xml  skipped — set "url" in site.json to enable')


if __name__ == "__main__":
    main()
