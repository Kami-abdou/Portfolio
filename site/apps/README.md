# The apps shelf

One folder, a few files per app, all optional and all found by slug.
`site.json` -> `apps.items[].slug` is the only name that matters.

    site/apps/<slug>.webm        the clip, muted and looping
    site/apps/<slug>.mp4         the same clip, for browsers without WebM
    site/apps/<slug>.png         an animated PNG, if there is no clip
    site/apps/<slug>.jpg         the still shown before it plays
    site/apps/<slug>-still.png   the still, when a JPEG is the wrong format
    site/apps/<slug>-icon.png    the tile on the shelf

The frame takes the first of these it finds: the clip, then the
animated PNG, then the still. Ship WebM and MP4 together and the WebM
is offered first -- a browser takes the first source it can play, and
every current one plays VP9, so the MP4 costs only the repository.

Nothing here is required. A slug with no icon gets a monogram in the site's own type, the same fallback
`assets/tools/` uses; a slug with nothing at all gets an empty frame
that says so. That is deliberate -- the clips are being recorded one at
a time, and the shelf has to look finished while that happens.

## What is on the shelf, and where it came from

Every frame is the app running. None of it is a mock-up, and where
something was composited rather than recorded it says so here.

| slug | the frame | the tile |
|---|---|---|
| `migi` | animated PNG: the app's real chat window, composited onto a drawn Mac desktop | the app's own `avatar()` |
| `alienai` | its own `recording/alienai-showcase.mp4`, trimmed to 20s and re-encoded | its own 512px app icon, scaled down |
| `vellum` | a scripted tour of the live site, recorded with `record.py` | a monogram built from the brand's own type and colour |
| `jolli` | a scripted tour of the site running locally, ending in Arabic | the brand's own `favicon.svg` |
| `saint-hollow` | the game's own recording, as recorded | the game's own `SPR.wren` sprite |

`tools/app-capture/README.md` has the how, per app.

## The clip

Muted, looping, no audio track at all. `enhance.js` plays it only while
it is on screen and the panel is open, and only for a visitor who has
not asked for less motion -- that is the `.shot__video` behaviour the
case studies already use, not a second implementation.

Keep it short. Ten seconds that show the one thing the app does beats
sixty of a tour; it loops, so the end meets the beginning.

16/9, and SMALL. These sit on a page whose entire JavaScript budget is
24KB, so a 12MB screen recording is the heaviest thing on the site by
two orders of magnitude. Target under 600KB for the WebM, which is the
file almost everyone actually fetches, and keep the MP4 near it: VP9
is reliably a third smaller than H.264 for the same picture, which is
the whole argument for shipping both and offering the WebM first.

For an app a browser can drive, `tools/app-capture/record.py` does all
of this -- tour, capture, both encodes and the poster -- in one command.
By hand:

    ffmpeg -i in.mov -vf "scale=1280:-2,fps=24" -c:v libvpx-vp9 -crf 38 \
           -b:v 0 -an site/apps/<slug>.webm

and the MP4 fallback:

    ffmpeg -i in.mov -vf "scale=1280:-2,fps=24" -c:v libx264 -crf 30 \
           -profile:v main -pix_fmt yuv420p -an -movflags +faststart \
           site/apps/<slug>.mp4

## The animated PNG

For an app that can be photographed but not recorded, and for the case
where there is no ffmpeg on the machine -- `pip install imageio-ffmpeg`
brings one, but the asset should not need it. `tools/apng.py` writes one
with nothing but the standard library: frames are per-frame rectangles
with their own delays, so a demo that is mostly held states costs a
fraction of what a fixed frame rate would.

It is a worse clip than a real recording in every way except being
makeable, so a `.mp4` wins the frame whenever one exists. Prefer the
recording.

`migi.png` is the one on the shelf, and it is not a drawing. Migi is an
Electron app whose chat window is plain HTML and CSS, with a dev shim
that runs it in an ordinary browser, so the window in the frame is the
app's real interface answering a real question: streaming text, numbered
citations, and a Sources block quoting the lines it used. The Mac
desktop around it -- menu bar, wallpaper, Dock -- and Migi hopping onto
that Dock are composited around the capture. The Dock's shape is drawn
to match a real one, because that is where the app says it lives; the
icons in it are invented rather than copied.

    python3 tools/app-capture/serve.py ../Migi   # then drive the pages
    python3 tools/make_migi_loop.py               # frames -> the asset

`tools/app-capture/README.md` has the steps. Rerunning is
byte-identical, so the asset is never a blob nobody can account for.

One thing it cannot do: an animated PNG in an `<img>` starts on load and
runs forever, and no CSS pauses it. So a slug with an animated `.png`
**must** also ship a still, and the build hands that still to anyone who
asked for less motion, through `<picture>`. Without it the shelf animates
at a reader who asked it not to, and
`test_a_loop_that_cannot_be_paused_offers_a_still` fails.

## The still

Same frame the clip opens on, so there is no jump when it starts.

    ffmpeg -i site/apps/<slug>.mp4 -frames:v 1 -q:v 3 site/apps/<slug>.jpg

For an animated PNG the still is frame 0, written as `<slug>-still.png`
by the same script that wrote the loop.

Either way it stays under 500KB: an image loads as the section scrolls
into view whether the reader wants it or not, which is the difference
between it and the clip.

## The icon

Square PNG, 96px or larger, transparent or on its own tile. The shelf
draws it at 44px, so a wordmark will not survive -- a mark will.

    python3 tools/app-capture/icon.py <slug> <the app's own logo.svg>

It has to come from the app: its icon, its favicon, its sprite. Where
an app has no mark at all, a monogram set in that app's own typeface
and colour is the honest substitute, and it lives as a file in
`tools/app-capture/icons/` so the claim can be checked.
