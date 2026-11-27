# Capturing an app for the shelf

Everything in `site/apps/` is the app itself: its own interface, its own
artwork, its own typefaces. Nothing on the shelf is a drawing of a
screen that does not exist. There are two ways in, depending on whether
the app can be driven by a browser.

| | tool | used for |
|---|---|---|
| **Record it** | `record.py` | anything with a URL: Vellum, jolli |
| **Composite it** | `serve.py` + `capture-ui.html` + `stage.html` | an app with no URL to point a browser at: Migi |
| **Lift its icon** | `icon.py`, `sprite-icon.html` | a logo file, a favicon, a sprite drawn in code |

Both recording paths need two things this machine does not ship with:

```bash
pip install playwright imageio-ffmpeg
```

Playwright drives the **installed** Chrome (`channel="chrome"`), so no
browser is downloaded, and `imageio-ffmpeg` brings its own ffmpeg
binary. Neither is a dependency of the site; they are only needed to
make an asset.

## Recording a running app

```bash
python3 tools/app-capture/record.py vellum
python3 tools/app-capture/record.py jolli --url http://localhost:5520/en/index.html
```

Writes `<slug>.webm`, `<slug>.mp4` and `<slug>.jpg` straight into
`site/apps/`. Frames come from Chrome's own screencast with their
timestamps, so the pauses in a tour are the pauses you see; ffmpeg
resamples them to a constant rate at the end.

A tour is a plain async function in `record.py` — scroll here, wait,
drag that — and `TOURS` maps a slug to its URL, its tour and its
encoding rates. The rates are per app because what is on screen decides
them: flat UI survives a high CRF, a page of hairline rules and 12px
labels does not. Settle them by eye rather than by rule:

```bash
python3 tools/app-capture/record.py vellum --keep        # prints the frames dir
python3 tools/app-capture/record.py vellum --from <dir> --crf 46 --fps 20
```

`--from` re-encodes a kept recording, so a rate can be argued over
without driving the browser again. The rough ceiling is 600KB for the
WebM; above that, drop a beat from the tour before dropping quality.

Keep a tour honest. Drive the real controls, let the app answer in its
own time, and never stage a result the app would not produce.

## Compositing an app that has no URL

Migi is an Electron app, so there is nothing to point a browser at — but
its chat window is plain HTML and CSS, and `src/shared/dev-shim.js`
fakes the main process so it runs in an ordinary browser with a canned
question, real citations and real sources. So the window is photographed
and the desktop around it is drawn.

```bash
python3 tools/app-capture/serve.py Migi=../Migi
```

That symlinks each checkout under `src/` and serves this folder on
<http://127.0.0.1:8198>. One origin matters: `chat.html` sets
`connect-src 'self'`, so a page can only POST captures back to where it
came from.

Then, in a browser:

1. open `/capture-ui.html`, run `await __ready()`, and
   call `__shoot(name, 1.0)` around `__chip('Where are we on bottles?')`
   to save `c0, c1, c2, c4, c6` into `out/`;
2. open `/stage.html` and run `await __run()`, which composites the Mac
   desktop, the Dock, Migi and those captures into every animation frame,
   plus `icon.png` and a `manifest.json` of delays;
3. `python3 tools/make_migi_loop.py` turns `out/` into the three files in
   `site/apps/`.

The Dock's shape matches a real one, because that is where the app says
it lives. The icons sitting in it are invented: imitating real app
artwork would be passing off someone else's work.

## Icons

```bash
python3 tools/app-capture/icon.py jolli  ../Jolli/1-Brandbook/logo/favicon.svg
python3 tools/app-capture/icon.py vellum tools/app-capture/icons/vellum.html
```

256×256, transparent outside the artwork, written to
`site/apps/<slug>-icon.png`. The source is the app's own file wherever
one exists — jolli's favicon, AlienAI's own 512px app icon (just scaled
down), Saint Hollow's `SPR.wren` sprite through `sprite-icon.html`.

Vellum has no icon at all, and its mark is a wordmark that is
unreadable at 44px. `icons/vellum.html` builds a monogram out of the
same typeface, tracking, ink and blue that `VellumLanding.tsx` sets —
derived from the brand rather than invented for it, and kept as a file
so it can be rebuilt and argued with. The shelf already falls back to a
monogram in the *site's* type when a tile is missing; this is the same
idea in the app's own voice.

## Four traps worth keeping in mind

- A `blob:` URL taints a canvas where a `data:` URL does not.
- CSS custom properties have to go in a style *rule*: `--font`'s value
  contains double quotes and would close a style *attribute*.
- Every gradient in `stage.html` is painted one flat row at a time,
  because Chrome dithers `createLinearGradient` and that noise cost
  200KB of PNG on its own.
- A top-level `const` in a classic script is script-scoped and never
  lands on `window`; reach it with `iframe.contentWindow.eval(expr)`.
