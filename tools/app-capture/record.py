#!/usr/bin/env python3
"""Record a real app, running, into the three files the shelf wants.

    python3 tools/app-capture/record.py vellum
    python3 tools/app-capture/record.py jolli --url http://localhost:5520

Writes site/apps/<slug>.webm, <slug>.mp4 and <slug>.jpg. The shelf picks
the WebM first and keeps the MP4 for browsers that cannot play VP9; the
JPG is the poster, which is also what anyone who asked not to be moved
sees instead of the clip.

This is a screen recording of the app itself, driven by a script -- not
a drawing of it, and not a mock-up. Frames come from Chrome's own
screencast with their timestamps, so the pauses in the tour are the
pauses you see.

Needs, neither of which this machine has by default:

    pip install playwright imageio-ffmpeg    # uses the installed Chrome

A tour is a plain function below: scroll here, wait, drag that. Add one
to TOURS to add an app. Keep them honest -- drive the real controls, let
the app answer in its own time, and never fake a result.
"""
import asyncio
import base64
import os
import shutil
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
OUT = os.path.join(ROOT, "site", "apps")

W, H = 1280, 720
FPS = 24

# Page.startScreencast photographs the browser WINDOW, not the viewport
# Playwright emulates, and it ignores deviceScaleFactor. Leave the
# window alone and a 1280x720 viewport arrives as 1280x633 -- Chrome's
# own chrome eats 87px -- which ffmpeg then stretches back to 16:9 by
# setting a non-square SAR. It is not obvious at a glance: the picture
# is geometrically right, it is just 2.02:1, so the shelf's 16:9 frame
# crops a tenth off each side. So --window-size is set to exactly the
# frame wanted, and check_shape refuses anything else rather than
# shipping a quiet crop.
#
# A scrolling page is the worst case for a codec: every pixel moves at
# once. --keep leaves the frames on disk and prints where, so the rate
# can be settled by re-encoding (--from) instead of recording again.


# --- the tours ---------------------------------------------------------
#
# Each takes the page and walks it through what the app is for. Times are
# milliseconds. Nothing here asserts; a tour that misses a control still
# records, it just records less.

async def ease_scroll(page, to, ms=1200):
    """Scroll to `to` on a cosine ease, the way a hand does it."""
    await page.evaluate(
        """([to, ms]) => new Promise(done => {
            const from = window.scrollY, d = to - from, t0 = performance.now();
            (function step(t) {
                const p = Math.min((t - t0) / ms, 1);
                window.scrollTo(0, from + d * (1 - Math.cos(p * Math.PI)) / 2);
                p < 1 ? requestAnimationFrame(step) : done();
            })(t0);
        })""", [to, ms])


async def drag(page, x0, y0, x1, y1, steps=40):
    await page.mouse.move(x0, y0)
    await page.mouse.down()
    await page.mouse.move(x1, y1, steps=steps)
    await page.mouse.up()


async def tour_vellum(page):
    """Vellum: the pitch, the four parts, then the before/after slider."""
    await page.wait_for_timeout(2600)            # hold on the hero
    await ease_scroll(page, 1700, 1500)          # one server, four superpowers
    await page.wait_for_timeout(1800)
    await ease_scroll(page, 2780, 1400)          # same prompt, better output
    await page.wait_for_timeout(900)
    box = await page.evaluate("""() => {
        const r = [...document.querySelectorAll('div,section')]
            .map(e => e.getBoundingClientRect())
            .filter(b => b.width > 700 && b.height > 300 && b.top > 60 && b.top < 500)
            .sort((a, b) => b.width * b.height - a.width * a.height)[0];
        return r ? {x: r.x, y: r.y, w: r.width, h: r.height} : null;
    }""")
    if box:                                      # drag the comparison handle
        y = box["y"] + box["h"] / 2
        await drag(page, box["x"] + box["w"] * 0.55, y, box["x"] + box["w"] * 0.18, y)
        await page.wait_for_timeout(500)
        await drag(page, box["x"] + box["w"] * 0.18, y, box["x"] + box["w"] * 0.82, y)
        await page.wait_for_timeout(900)
    await ease_scroll(page, 4850, 1500)          # tune it once
    await page.wait_for_timeout(2400)


async def tour_jolli(page):
    """jolli: the offer, the published prices, the booking calendar --
    then the same page in Arabic, which is the part worth showing: the
    whole layout turns around, it is not a translated copy."""
    await page.wait_for_timeout(2200)
    await ease_scroll(page, 3750, 1700)          # fixed prices, published
    await page.wait_for_timeout(2000)
    await ease_scroll(page, 5000, 1300)          # which package fits you
    await page.wait_for_timeout(1800)
    await ease_scroll(page, 8980, 1900)          # shall we talk 15 minutes
    await page.wait_for_timeout(2000)
    await ease_scroll(page, 0, 1100)
    await page.wait_for_timeout(500)
    arabic = page.locator('header a[href*="/ar/"]').first
    if await arabic.count():
        await arabic.click()
        await page.wait_for_load_state("networkidle")
        await page.wait_for_timeout(2600)        # same page, right to left


# slug -> (url, tour, webm crf, mp4 crf, fps). The rates are per app
# because what is on screen decides them: flat UI survives a high crf,
# a page of hairline rules and 12px labels does not. Each was settled by
# encoding the same frames at several rates and looking at the result,
# against a rough ceiling of 600 KB for the WebM.
TOURS = {
    "vellum": ("https://vellummcp.framer.website", tour_vellum, 44, 33, 18),
    "jolli": ("http://localhost:5520/en/index.html", tour_jolli, 48, 33, 18),
}


# --- the recorder ------------------------------------------------------

def ffmpeg_exe():
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError:
        exe = shutil.which("ffmpeg")
        if not exe:
            sys.exit("no ffmpeg: pip install imageio-ffmpeg, or put ffmpeg on PATH")
        return exe


async def capture(url, tour, frames_dir):
    from playwright.async_api import async_playwright
    frames = []
    async with async_playwright() as p:
        browser = await p.chromium.launch(
            channel="chrome", headless=True,
            args=["--window-size=%d,%d" % (W, H), "--hide-scrollbars"])
        ctx = await browser.new_context(viewport={"width": W, "height": H},
                                        reduced_motion="no-preference")
        page = await ctx.new_page()
        await page.goto(url, wait_until="networkidle", timeout=90_000)
        # Walk the whole page once so anything that loads on sight has
        # loaded before the tour starts, then go back to the top.
        height = await page.evaluate("document.documentElement.scrollHeight")
        for y in range(0, height, 600):
            await page.evaluate("window.scrollTo(0, %d)" % y)
            await page.wait_for_timeout(50)
        await page.evaluate("window.scrollTo(0, 0)")
        await page.wait_for_timeout(1200)

        cdp = await ctx.new_cdp_session(page)

        def on_frame(ev):
            path = os.path.join(frames_dir, "f%05d.jpg" % len(frames))
            with open(path, "wb") as fh:
                fh.write(base64.b64decode(ev["data"]))
            frames.append((path, ev["metadata"]["timestamp"]))
            asyncio.ensure_future(
                cdp.send("Page.screencastFrameAck", {"sessionId": ev["sessionId"]}))

        cdp.on("Page.screencastFrame", on_frame)
        await cdp.send("Page.startScreencast", {
            "format": "jpeg", "quality": 92,
            "maxWidth": W, "maxHeight": H, "everyNthFrame": 1})
        await tour(page)
        await cdp.send("Page.stopScreencast")
        await browser.close()
    return frames


def jpeg_size(path):
    """Width and height out of a JPEG's first SOF marker."""
    with open(path, "rb") as fh:
        data = fh.read()
    i = 2
    while i < len(data) - 9:
        while data[i] != 0xFF:
            i += 1
        while data[i] == 0xFF:
            i += 1
        marker, i = data[i], i + 1
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            h, w = struct.unpack(">HH", data[i + 3:i + 7])
            return w, h
        i += struct.unpack(">H", data[i:i + 2])[0]
    return None


def check_shape(frames):
    got = jpeg_size(frames[0][0])
    if got != (W, H):
        sys.exit("frames are %s, not %dx%d -- the window is the wrong size, "
                 "and scaling them would hand the shelf a clip that is "
                 "quietly cropped"
                 % ("%dx%d" % got if got else "unreadable", W, H))


def write_kept(frames_dir, frames):
    with open(os.path.join(frames_dir, "times.txt"), "w") as fh:
        for path, ts in frames:
            fh.write("%.6f %s\n" % (ts, os.path.basename(path)))


def read_kept(frames_dir):
    out = []
    with open(os.path.join(frames_dir, "times.txt")) as fh:
        for line in fh:
            ts, name = line.split(None, 1)
            out.append((os.path.join(frames_dir, name.strip()), float(ts)))
    return out


def encode(slug, frames, frames_dir, crf, mp4_crf, fps):
    # The screencast only sends a frame when something changed, so the
    # gaps between them are the timing. Hand ffmpeg each frame with the
    # time it was on screen and let it resample to a constant rate.
    lines = []
    for i, (path, ts) in enumerate(frames):
        nxt = frames[i + 1][1] if i + 1 < len(frames) else ts + 0.4
        lines.append("file '%s'\nduration %.4f" % (path, max(nxt - ts, 0.001)))
    lines.append("file '%s'" % frames[-1][0])
    concat = os.path.join(frames_dir, "frames.txt")
    with open(concat, "w") as fh:
        fh.write("\n".join(lines))

    ff = ffmpeg_exe()
    # setsar=1 so the file cannot claim one shape and store another.
    vf = "fps=%d,scale=%d:%d:flags=lanczos,setsar=1" % (fps, W, H)
    common = [ff, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", concat]
    webm = os.path.join(OUT, slug + ".webm")
    mp4 = os.path.join(OUT, slug + ".mp4")
    jpg = os.path.join(OUT, slug + ".jpg")
    subprocess.run(common + ["-an", "-vf", vf, "-c:v", "libvpx-vp9", "-crf", str(crf),
                             "-b:v", "0", "-row-mt", "1", "-deadline", "good",
                             "-cpu-used", "1", webm], check=True)
    subprocess.run(common + ["-an", "-vf", vf + ",format=yuv420p", "-c:v", "libx264",
                             "-crf", str(mp4_crf), "-preset", "slow",
                             "-movflags", "+faststart", mp4], check=True)
    subprocess.run([ff, "-y", "-loglevel", "error", "-i", webm, "-frames:v", "1",
                    "-q:v", "6", jpg], check=True)
    return webm, mp4, jpg


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        sys.exit(__doc__ + "\ntours: " + ", ".join(sorted(TOURS)))
    slug = argv[0]
    if slug not in TOURS:
        sys.exit("no tour for %r -- add one to TOURS in %s" % (slug, __file__))
    url, tour, crf, mp4_crf, fps = TOURS[slug]
    keep, reuse = False, None
    rest = argv[1:]
    while rest:
        flag, rest = rest[0], rest[1:]
        if flag == "--url":
            url, rest = rest[0], rest[1:]
        elif flag == "--crf":
            crf, rest = int(rest[0]), rest[1:]
        elif flag == "--mp4-crf":
            mp4_crf, rest = int(rest[0]), rest[1:]
        elif flag == "--fps":
            fps, rest = int(rest[0]), rest[1:]
        elif flag == "--keep":
            keep = True
        elif flag == "--from":           # re-encode a kept recording
            reuse, rest = rest[0], rest[1:]
        else:
            sys.exit("unknown flag %r" % flag)

    frames_dir = reuse or tempfile.mkdtemp(prefix="shelf-frames-")
    try:
        if reuse:
            frames = read_kept(frames_dir)
        else:
            frames = asyncio.run(capture(url, tour, frames_dir))
            if len(frames) < 30:
                sys.exit("only %d frames -- the recording failed" % len(frames))
            write_kept(frames_dir, frames)
        check_shape(frames)
        span = frames[-1][1] - frames[0][1]
        paths = encode(slug, frames, frames_dir, crf, mp4_crf, fps)
    finally:
        if not (keep or reuse):
            shutil.rmtree(frames_dir, ignore_errors=True)
    if keep:
        print("frames kept in %s" % frames_dir)
    print("%d frames, %.1fs, %d fps, crf %d" % (len(frames), span, fps, crf))
    for path in paths:
        print("  %-28s %8d bytes" % (os.path.basename(path), os.path.getsize(path)))


if __name__ == "__main__":
    main(sys.argv[1:])
