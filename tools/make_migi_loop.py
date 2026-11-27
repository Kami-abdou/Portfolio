#!/usr/bin/env python3
"""Write site/apps/migi.png, -still.png and -icon.png.

The frames are composited in the browser, not here: tools/migi-stage.html
draws a Mac desktop -- menu bar, wallpaper, Dock -- then Migi from the
app's OWN sprite module standing on that Dock, and real screenshots of
the app's chat window above it. It posts every frame; this script turns
them into one animated PNG.

A Mac because that is where the app says it lives: Migi "lives on your
taskbar (or on top of the Mac Dock)". The Dock's shape is drawn to
match; the icons sitting in it are invented, since copying Apple's or
anyone else's artwork would be passing off their work.

Why screenshots: Migi's chat UI is plain HTML and CSS with a dev shim
that runs it in an ordinary browser, so the window in the stage is the
app's real interface -- its streaming answer, its numbered citations and
its Sources block quoting the lines it used. Nothing in the window was
drawn by hand.

Why an animated PNG: there is no ffmpeg on this machine. A .mp4 beats
this in every way except being makeable, and the shelf prefers one if
it is ever dropped in.

    python3 tools/app-capture/serve.py ../Migi   # then drive the two pages
    python3 tools/make_migi_loop.py              # turn the frames into the asset

See tools/app-capture/README.md. frames_dir defaults to
tools/app-capture/out and holds fNN.png, icon.png and a manifest.json
of per-frame delays.
"""
import json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(os.path.dirname(HERE), "site", "apps")
sys.path.insert(0, HERE)
import apng

DEFAULT_FRAMES = os.path.join(HERE, "app-capture", "out")

def main(src_dir):
    man = json.load(open(os.path.join(src_dir, "manifest.json")))
    frames = [apng.read_png(os.path.join(src_dir, m["file"])) for m in man["frames"]]
    delays = [m["ms"] for m in man["frames"]]
    # The loop opens on a bare desktop, which would be a poor poster, so
    # the still is the frame where the answer and its sources are up.
    still = frames[man["still"]]

    n = apng.write_apng(os.path.join(OUT, "migi.png"), frames,
                        delays=delays, still=still)
    print("migi.png       %d frames, %.2fs, %d bytes (%.1f KB)"
          % (len(frames), sum(delays) / 1000.0, n, n / 1024.0))

    # The reduced-motion companion: an animated PNG in an <img> cannot be
    # paused, so <picture> hands this to anyone who asked not to be moved.
    n = apng.write_png(os.path.join(OUT, "migi-still.png"), still)
    print("migi-still.png %d bytes" % n)

    # The shelf tile, written by the same harness from the app's avatar().
    src = os.path.join(src_dir, "icon.png")
    if os.path.isfile(src):
        dst = os.path.join(OUT, "migi-icon.png")
        with open(src, "rb") as a, open(dst, "wb") as b:
            b.write(a.read())
        print("migi-icon.png  %d bytes" % os.path.getsize(dst))
    else:
        print("migi-icon.png  left alone (no icon.png in the capture)")
    return frames


if __name__ == "__main__":
    src = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_FRAMES
    if not os.path.isdir(src):
        sys.exit("no frames in %s -- run the capture harness first" % src)
    main(src)
