/* Hook: the claim, designed and then built.

   The first two seconds of a first visit act out the sentence the page
   opens with. The claim arrives as outlines, the way a frame looks
   before anyone has filled it. A multiplayer cursor tagged "Abdou ·
   designing" glides in and selects the last line, "Then I build them.".
   The tag flips to "building", the four lines fill left to right like a
   render pass, and the signal (signal.js) leaves the corner handle of
   that selection and heads down the page.

   Rules:
     - Once per session, never for reduced motion. The inline head script
       decides, before first paint, by setting html.hook-on. If that
       class is absent this file does nothing.
     - Skippable by anything that looks like intent: a wheel, a touch, a
       key, a click. Skipping jumps to the finished state at once; it
       does not hurry the animation along. This matters more at the
       current pace than it did: the sequence runs about 4.3 seconds,
       which is a long time to hold someone who already wants the page.
     - The finished state is the page as it would be without this file.
       Every class it adds is removed, the cursor element is removed,
       and the claim is plain text again.
     - It tells the signal when to start (the hook:built event) instead
       of the signal guessing with a timer.
*/
(function () {
  'use strict';

  var root = document.documentElement;
  var opening = document.querySelector('.opening');
  var claim = opening && opening.querySelector('.opening__claim');
  var built = claim && claim.querySelector('.claim__line--built');

  var cursor = null, tag = null;
  var anims = [], timers = [];
  var running = false, signalled = false;

  function later(fn, ms) { timers.push(setTimeout(fn, ms)); }

  function signal() {
    if (signalled) return;
    signalled = true;
    document.dispatchEvent(new Event('hook:built'));
  }

  /* Leave the page exactly as it would be without the hook. */
  function finish() {
    if (!running) return;
    running = false;
    timers.forEach(clearTimeout);
    timers = [];
    anims.forEach(function (a) { try { a.cancel(); } catch (e) {} });
    anims = [];
    if (cursor) cursor.remove();
    cursor = tag = null;
    if (built) built.classList.remove('is-selected');
    root.classList.add('hook-done');
    root.classList.remove('hook-on', 'hook-build');
    unlisten();
    signal();
  }

  var SKIP = ['wheel', 'touchstart', 'keydown', 'pointerdown'];
  function skip() { finish(); }

  /* A resize ends the hook rather than trying to follow it.

     Every position here is measured once, in CSS pixels, against the
     hero as it was when the sequence started -- the cursor has to land
     on the end of a particular word. Change the width and those
     numbers describe a layout that no longer exists: the cursor points
     at nothing, and because it is absolutely positioned it keeps the
     coordinates it was given. Narrow the window from 1280 to 375
     during the four seconds this runs and the pointer sits 600px past
     the right edge, with the document grown to match and a horizontal
     scrollbar to prove it. A phone turned on its side does the same
     thing with no window to drag.

     Finishing is the honest answer, and it is what every other
     interruption here does: the finished state is the page as it would
     be without this file. Width only -- a mobile browser fires resize
     when its address bar collapses, and that is not a new layout. */
  var startWidth = 0;
  function onResize() { if (window.innerWidth !== startWidth) finish(); }

  /* A scroll that leaves the hero ends it too, and the reason is not
     the obvious one.

     start() already refuses to run when the page is restored mid-way
     down -- "the hero is not on screen, so there is nobody to perform
     for". That check could not work. The browser restores the scroll
     position AFTER this script runs, so on a reload of a scrolled page
     scrollY reads 0, the guard passes, and the hook performs in full
     to a hero two thousand pixels above the fold. Measured: hook-on
     stayed set for the whole 4.35s and anyone who scrolled back up
     inside it met the outlined headline and a cursor, with no idea
     why.

     That was survivable while the hook ran once a session, because the
     one load it ran on was almost never a scrolled one. It runs on
     every load now, so it is every reload.

     The restoration fires a scroll event, and that is the first moment
     the real position is knowable. Threshold rather than any scroll at
     all, for the same reason onResize compares widths: a mobile
     address bar collapsing fires one of these and is not a new
     position. This also covers the ways of scrolling that the SKIP
     list misses -- a keyboard, a scrollbar drag, a jump to an
     anchor. */
  function onScroll() { if (window.scrollY > 8) finish(); }

  function listen() {
    startWidth = window.innerWidth;
    SKIP.forEach(function (t) { window.addEventListener(t, skip, { passive: true, once: true }); });
    window.addEventListener('resize', onResize, { passive: true });
    window.addEventListener('scroll', onScroll, { passive: true });
  }
  function unlisten() {
    SKIP.forEach(function (t) { window.removeEventListener(t, skip); });
    window.removeEventListener('resize', onResize);
    window.removeEventListener('scroll', onScroll);
  }

  function makeCursor() {
    var el = document.createElement('div');
    el.className = 'hook-cursor';
    el.setAttribute('aria-hidden', 'true');
    el.innerHTML =
      '<svg class="hook-cursor__arrow" viewBox="0 0 20 22">' +
        '<path d="M2 1.5 L2 18.5 L6.6 14.2 L9.7 21 L12.9 19.6 L9.9 12.9 L16.2 12.9 Z"/>' +
      '</svg>' +
      '<span class="hook-cursor__tag">Abdou · designing</span>';
    opening.appendChild(el);
    tag = el.querySelector('.hook-cursor__tag');
    return el;
  }

  /* Where things are, relative to .opening. Measured once, after fonts,
     because the cursor has to land on the last word. */
  function spot(el) {
    var r = el.getBoundingClientRect(), o = opening.getBoundingClientRect();
    return { x: r.left - o.left, y: r.top - o.top, w: r.width, h: r.height };
  }

  function play() {
    if (!opening || !claim || !built || !Element.prototype.animate) { finish(); return; }

    var b = spot(built);
    var fs = parseFloat(getComputedStyle(built).fontSize) || 48;
    var W = opening.clientWidth;

    /* Lands just inside the end of "them.", a little below centre,
       where a designer would click to select the text layer. */
    var x1 = b.x + b.w - fs * 0.55, y1 = b.y + b.h * 0.58;
    var x0 = Math.min(W + 40, x1 + fs * 6), y0 = y1 - fs * 2.6;

    cursor = makeCursor();

    /* Near the right edge of the screen (phones, and any layout where
       the last line ends close to it) the tag goes to the left of the
       pointer, the way multiplayer cursors do, instead of being cut off.
       Measured with the longer of the two labels. */
    tag.textContent = 'Abdou · designing';
    var o = opening.getBoundingClientRect();
    if (o.left + x1 + 14 + tag.offsetWidth + 12 > window.innerWidth) cursor.classList.add('is-flipped');

    /* 1. Glide in. Three keyframes for a slight arc rather than a ruler
       line.

       SLOWER THAN IT WAS, and the travel is the change. The first
       version had the cursor clicking by 960ms -- the whole design
       half was over before anyone had finished registering that the
       headline was hollow. It takes 1.15s instead of 0.82 now, and the
       pointer is readable for the length of it.

       The delay went back to 120ms, though. At 250 there was a visible
       pause between first paint and anything moving, which with the
       rest of the hero still hidden read as a page that had stalled.
       The slowness belongs in the gesture, not in front of it.

       `fill: 'both'`, NOT 'forwards'. A forwards fill only holds the
       LAST keyframe, and only after the animation ends; through the
       120ms delay the element shows its own static style, which for a
       freshly created div is no transform and no opacity rule. So the
       cursor sat fully opaque at the top-left corner of the hero, then
       snapped to x0 at the right edge and glided back -- one fast
       left-to-right jump, on every first visit. The backwards half of
       'both' applies the first keyframe (x0, opacity 0) through the
       delay, so there is nothing to see until the glide starts. */
    anims.push(cursor.animate([
      { transform: 'translate(' + x0 + 'px,' + y0 + 'px)', opacity: 0 },
      { transform: 'translate(' + (x1 + fs * 1.2) + 'px,' + (y1 - fs * 0.9) + 'px)', opacity: 1, offset: 0.7 },
      { transform: 'translate(' + x1 + 'px,' + y1 + 'px)', opacity: 1 }
    ], { duration: 1150, delay: 120, easing: 'cubic-bezier(.22,1,.36,1)', fill: 'both' }));

    /* 2. Click: select the last line. */
    later(function () {
      var arrow = cursor.querySelector('.hook-cursor__arrow');
      anims.push(arrow.animate(
        [{ transform: 'scale(1)' }, { transform: 'scale(.82)' }, { transform: 'scale(1)' }],
        { duration: 220, easing: 'ease-out' }));
      built.classList.add('is-selected');
    }, 1450);

    /* 3. Build: the tag says so, the lines fill. */
    later(function () {
      tag.textContent = 'Abdou · building';
      anims.push(tag.animate(
        [{ transform: 'scale(.92)' }, { transform: 'scale(1)' }],
        { duration: 260, easing: 'cubic-bezier(.34,1.3,.5,1)' }));
      root.classList.add('hook-build');
      /* 700ms after the click, not 220. The selection frame and its
         "h1" tag are the point of the first half -- they are the one
         moment the page shows its own workings -- and they used to be
         on screen for a fifth of a second before the fill covered
         them. */
    }, 2150);

    /* 4. The last line is filled: hand over to the signal while the
       frame is still showing, so the trace visibly comes out of it. */
    later(function () {
      signal();
      anims.push(cursor.animate([
        { transform: 'translate(' + x1 + 'px,' + y1 + 'px)', opacity: 1 },
        { transform: 'translate(' + (x1 + fs * 0.8) + 'px,' + (y1 + fs * 1.1) + 'px)', opacity: 0 }
      ], { duration: 640, easing: 'cubic-bezier(.4,0,.6,1)', fill: 'forwards' }));
    }, 3150);

    /* 5. Deselect, then clean up. */
    later(function () { built.classList.remove('is-selected'); }, 3900);
    later(finish, 4350);
  }

  function start() {
    if (!root.classList.contains('hook-on')) return;
    /* The head script's failsafe is for a hook.js that never arrives.
       This one did, so it owns the timing from here. */
    if (window.__hookFailsafe) clearTimeout(window.__hookFailsafe);
    running = true;
    signalled = false;
    /* Restored mid-page (a reload, a back button): the hero is not on
       screen, so there is nobody to perform for. */
    if (window.scrollY > 8) { finish(); return; }
    listen();
    /* Wait for the display face, but not for long: outlines in the
       fallback face are better than a page that waits. */
    var go = function () {
      if (!running || cursor) return;
      /* Asked again here, not only above: fonts.ready can settle
         before or after the scroll restoration depending on whether
         the faces are cached, so this is the second of two chances to
         notice, and onScroll is the third. */
      if (window.scrollY > 8) { finish(); return; }
      play();
    };
    if (document.fonts && document.fonts.ready) {
      document.fonts.ready.then(go);
      later(go, 700);
    } else {
      go();
    }
  }

  start();

  /* For the test suite: play the whole sequence again from the top. */
  document.addEventListener('hook:replay', function () {
    finish();
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    root.classList.remove('hook-done');
    root.classList.add('hook-on');
    /* Restart the CSS animations from the outlined state. */
    void claim.offsetWidth;
    start();
  });
})();
