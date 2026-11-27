"""A minimal APNG writer: stdlib only, RGBA, per-frame delta rectangles.

There is no ffmpeg or PIL on this machine, so the loop for the apps shelf is
assembled here from Migi's own sprite grids. APNG is the only animated format
a browser plays from an <img> that can also be written without a codec.
"""
import struct, zlib

SIG = b"\x89PNG\r\n\x1a\n"


def _chunk(tag, data):
    return (struct.pack(">I", len(data)) + tag + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))


def _paeth(a, b, c):
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def _filter_rows(buf, w, h):
    """Pick the best PNG filter per row (min sum of absolute differences)."""
    bpp, stride = 4, w * 4
    out = bytearray()
    prev = bytes(stride)
    for y in range(h):
        row = buf[y * stride:(y + 1) * stride]
        cands = []
        # 0 None
        cands.append((0, row))
        # 1 Sub
        s = bytearray(stride)
        for i in range(stride):
            s[i] = (row[i] - (row[i - bpp] if i >= bpp else 0)) & 0xFF
        cands.append((1, s))
        # 2 Up
        u = bytearray(stride)
        for i in range(stride):
            u[i] = (row[i] - prev[i]) & 0xFF
        cands.append((2, u))
        # 3 Average
        a = bytearray(stride)
        for i in range(stride):
            left = row[i - bpp] if i >= bpp else 0
            a[i] = (row[i] - ((left + prev[i]) >> 1)) & 0xFF
        cands.append((3, a))
        # 4 Paeth
        p = bytearray(stride)
        for i in range(stride):
            left = row[i - bpp] if i >= bpp else 0
            ul = prev[i - bpp] if i >= bpp else 0
            p[i] = (row[i] - _paeth(left, prev[i], ul)) & 0xFF
        cands.append((4, p))
        ft, best = min(cands, key=lambda c: sum(b if b < 128 else 256 - b for b in c[1]))
        out.append(ft)
        out += best
        prev = row
    return bytes(out)


def _idat_bytes(buf, w, h):
    return zlib.compress(_filter_rows(buf, w, h), 9)


class Canvas:
    """RGBA pixel buffer. Origin top-left."""

    def __init__(self, w, h):
        self.w, self.h = w, h
        self.px = bytearray(w * h * 4)

    def copy(self):
        c = Canvas(self.w, self.h)
        c.px[:] = self.px
        return c

    def clear(self):
        self.px = bytearray(self.w * self.h * 4)

    def rect(self, x, y, w, h, rgba):
        r, g, b, a = rgba
        if a == 0:
            return
        x0, y0 = max(0, x), max(0, y)
        x1, y1 = min(self.w, x + w), min(self.h, y + h)
        if x1 <= x0 or y1 <= y0:
            return
        if a == 255:
            run = bytes((r, g, b, 255)) * (x1 - x0)
            for yy in range(y0, y1):
                o = (yy * self.w + x0) * 4
                self.px[o:o + len(run)] = run
            return
        for yy in range(y0, y1):
            for xx in range(x0, x1):
                self.blend(xx, yy, r, g, b, a)

    def blend(self, x, y, r, g, b, a):
        if a <= 0 or x < 0 or y < 0 or x >= self.w or y >= self.h:
            return
        o = (y * self.w + x) * 4
        da = self.px[o + 3]
        if da == 0:
            self.px[o:o + 4] = bytes((r, g, b, a))
            return
        sa = a / 255.0
        na = sa + (da / 255.0) * (1 - sa)
        if na <= 0:
            self.px[o:o + 4] = b"\0\0\0\0"
            return
        for i, sc in enumerate((r, g, b)):
            dc = self.px[o + i]
            self.px[o + i] = int(round((sc * sa + dc * (da / 255.0) * (1 - sa)) / na))
        self.px[o + 3] = int(round(na * 255))


def diff_box(a, b):
    """Bounding box of pixels that differ between two same-size canvases."""
    w, h, pa, pb = a.w, a.h, a.px, b.px
    stride = w * 4
    top = None
    for y in range(h):
        o = y * stride
        if pa[o:o + stride] != pb[o:o + stride]:
            top = y
            break
    if top is None:
        return None
    bot = h - 1
    while bot > top and pa[bot * stride:(bot + 1) * stride] == pb[bot * stride:(bot + 1) * stride]:
        bot -= 1
    left, right = w, -1
    for y in range(top, bot + 1):
        o = y * stride
        ra, rb = pa[o:o + stride], pb[o:o + stride]
        for x in range(left):
            if ra[x * 4:x * 4 + 4] != rb[x * 4:x * 4 + 4]:
                left = x
                break
        for x in range(w - 1, right, -1):
            if ra[x * 4:x * 4 + 4] != rb[x * 4:x * 4 + 4]:
                right = x
                break
    return (left, top, right - left + 1, bot - top + 1)


def crop(c, x, y, w, h):
    out = bytearray(w * h * 4)
    for yy in range(h):
        s = ((y + yy) * c.w + x) * 4
        d = yy * w * 4
        out[d:d + w * 4] = c.px[s:s + w * 4]
    return bytes(out)


def write_apng(path, frames, fps=12, plays=0, delays=None, still=None):
    """frames: list of Canvas, all the same size.

    delays: per-frame hold in milliseconds. A UI demo is mostly held
    states, so one frame with a 1500ms delay replaces the twenty-four a
    fixed frame rate would have spent drawing the same pixels.

    still: the image non-animating viewers show, and the one a tool that
    reads the first frame picks up. When it is given, the IDAT is the
    DEFAULT IMAGE and sits outside the animation -- which the spec allows
    whenever the first fcTL comes after the IDAT -- so the loop can open
    on an empty stage while the poster is the finished one.
    """
    w, h = frames[0].w, frames[0].h
    if delays is None:
        delays = [int(round(1000.0 / fps))] * len(frames)
    if len(delays) != len(frames):
        raise ValueError("%d delays for %d frames" % (len(delays), len(frames)))

    out = bytearray(SIG)
    out += _chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
    out += _chunk(b"acTL", struct.pack(">II", len(frames), plays))

    seq = 0
    if still is not None:
        if (still.w, still.h) != (w, h):
            raise ValueError("the still is a different size from the frames")
        out += _chunk(b"IDAT", _idat_bytes(bytes(still.px), w, h))
        # The animation starts from a blank canvas, so its first frame
        # has to paint all of it.
        out += _chunk(b"fcTL", struct.pack(">IIIIIHHBB", seq, w, h, 0, 0,
                                           delays[0], 1000, 0, 0))
        seq += 1
        out += _chunk(b"fdAT", struct.pack(">I", seq)
                      + _idat_bytes(bytes(frames[0].px), w, h))
        seq += 1
    else:
        out += _chunk(b"fcTL", struct.pack(">IIIIIHHBB", seq, w, h, 0, 0,
                                           delays[0], 1000, 0, 0))
        seq += 1
        out += _chunk(b"IDAT", _idat_bytes(bytes(frames[0].px), w, h))

    prev = frames[0]
    for f, ms in zip(frames[1:], delays[1:]):
        box = diff_box(prev, f)
        if box is None:
            box = (0, 0, 1, 1)  # APNG has no zero-size frame; send one pixel
        x, y, bw, bh = box
        out += _chunk(b"fcTL", struct.pack(">IIIIIHHBB", seq, bw, bh, x, y,
                                           ms, 1000, 0, 0))
        seq += 1
        out += _chunk(b"fdAT", struct.pack(">I", seq)
                      + _idat_bytes(crop(f, x, y, bw, bh), bw, bh))
        seq += 1
        prev = f

    out += _chunk(b"IEND", b"")
    with open(path, "wb") as fh:
        fh.write(bytes(out))
    return len(out)


def write_png(path, canvas):
    w, h = canvas.w, canvas.h
    out = bytearray(SIG)
    out += _chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
    out += _chunk(b"IDAT", _idat_bytes(bytes(canvas.px), w, h))
    out += _chunk(b"IEND", b"")
    with open(path, "wb") as fh:
        fh.write(bytes(out))
    return len(out)


# --- reading -----------------------------------------------------------
# Needed because the apps-shelf stage composites real screenshots of an
# app's UI, and there is no PIL on this machine to open them with.

def _unfilter(raw, w, h, bpp):
    stride = w * bpp
    out = bytearray(stride * h)
    prev = bytearray(stride)
    pos = 0
    for y in range(h):
        ft = raw[pos]; pos += 1
        line = bytearray(raw[pos:pos + stride]); pos += stride
        if ft == 1:
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 0xFF
        elif ft == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 0xFF
        elif ft == 3:
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((a + prev[i]) >> 1)) & 0xFF
        elif ft == 4:
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                c = prev[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + _paeth(a, prev[i], c)) & 0xFF
        elif ft != 0:
            raise ValueError("bad PNG filter type %d on row %d" % (ft, y))
        out[y * stride:(y + 1) * stride] = line
        prev = line
    return out


def read_png(path):
    """Decode an 8-bit, non-interlaced PNG into a Canvas (RGBA)."""
    b = open(path, "rb").read()
    if b[:8] != SIG:
        raise ValueError("%s is not a PNG" % path)
    i, idat, plte, trns, ihdr = 8, bytearray(), None, None, None
    while i < len(b):
        n = struct.unpack(">I", b[i:i + 4])[0]
        tag, data = b[i + 4:i + 8], b[i + 8:i + 8 + n]
        if tag == b"IHDR":
            ihdr = struct.unpack(">IIBBBBB", data)
        elif tag == b"IDAT":
            idat += data
        elif tag == b"PLTE":
            plte = data
        elif tag == b"tRNS":
            trns = data
        elif tag == b"IEND":
            break
        i += 12 + n
    w, h, depth, ctype, comp, filt, interlace = ihdr
    if depth != 8 or interlace != 0:
        raise ValueError("only 8-bit non-interlaced PNG is supported (got depth=%d interlace=%d)"
                         % (depth, interlace))
    chans = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ctype]
    raw = _unfilter(zlib.decompress(bytes(idat)), w, h, chans)

    c = Canvas(w, h)
    px = c.px
    if ctype == 6:
        px[:] = raw
    elif ctype == 2:
        for k in range(w * h):
            px[k * 4:k * 4 + 3] = raw[k * 3:k * 3 + 3]
            px[k * 4 + 3] = 255
    elif ctype == 0:
        for k in range(w * h):
            v = raw[k]
            px[k * 4:k * 4 + 4] = bytes((v, v, v, 255))
    elif ctype == 4:
        for k in range(w * h):
            v = raw[k * 2]
            px[k * 4:k * 4 + 4] = bytes((v, v, v, raw[k * 2 + 1]))
    elif ctype == 3:
        for k in range(w * h):
            p = raw[k]
            px[k * 4:k * 4 + 3] = plte[p * 3:p * 3 + 3]
            px[k * 4 + 3] = trns[p] if trns and p < len(trns) else 255
    return c


def alpha_box(c):
    """Bounding box of everything not fully transparent: (x, y, w, h)."""
    w, h, px = c.w, c.h, c.px
    top = bot = None
    for y in range(h):
        row = px[y * w * 4:(y + 1) * w * 4]
        if any(row[3::4]):
            if top is None:
                top = y
            bot = y
    if top is None:
        return None
    left, right = w, -1
    for y in range(top, bot + 1):
        row = px[y * w * 4:(y + 1) * w * 4]
        a = row[3::4]
        for x in range(left):
            if a[x]:
                left = x
                break
        for x in range(w - 1, right, -1):
            if a[x]:
                right = x
                break
    return (left, top, right - left + 1, bot - top + 1)
