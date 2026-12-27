#!/usr/bin/env python3
"""Draws the OSYR Browser artwork from OSYR's own mark (the green hexagon with a dot of web/index.html).
Standard library only, deterministic. The generated files are committed: run this again only to change them.

    python3 -I gen_branding.py            # writes branding/osyr
debrand.py imports it for the placeholders that replace other artwork.
"""
import os
import struct
import zlib

POINTS = ((50, 4), (92, 30), (92, 86), (50, 112), (8, 86), (8, 30))  # viewBox 100 x 116
STROKE, DOT_R, DOT_C = 8, 16, (50, 58)
DARK, GREEN = (0x00, 0x11, 0x00), (0x00, 0xC8, 0x3C)


def svg_body():
    pts = " ".join("%d,%d" % p for p in POINTS)
    return ('<polygon points="%s" fill="#001100" stroke="#00c83c" stroke-width="%d"/>'
            '<circle cx="%d" cy="%d" r="%d" fill="#00c83c"/>' % (pts, STROKE, DOT_C[0], DOT_C[1], DOT_R))


def mark_svg(view=(0, 0, 100, 116), size=None):
    """The mark, centred in the given viewBox."""
    x, y, w, h = view
    scale = min(w / 100.0, h / 116.0)
    tx, ty = x + (w - 100 * scale) / 2, y + (h - 116 * scale) / 2
    dims = ' width="%s" height="%s"' % size if size else ""
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="%g %g %g %g"%s>'
            '<g transform="translate(%g %g) scale(%g)">%s</g></svg>\n' % (x, y, w, h, dims, tx, ty, scale, svg_body())).encode()


def wordmark_svg(fill):
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 372 99" width="372" height="99">\n'
            '  <text x="0" y="70" font-family="sans-serif" font-size="52" font-weight="600" fill="%s" '
            'textLength="370" lengthAdjust="spacingAndGlyphs">OSYR Browser</text>\n</svg>\n' % fill).encode()


def _distance(px, py):
    """Signed distance (negative inside) from a point to the convex hexagon, in viewBox units."""
    best = -1e9
    for i, (ax, ay) in enumerate(POINTS):
        bx, by = POINTS[(i + 1) % len(POINTS)]
        ex, ey = bx - ax, by - ay
        n = (ex * ex + ey * ey) ** 0.5
        best = max(best, ((px - ax) * ey - (py - ay) * ex) / n)  # the points go clockwise on screen
    return best


def png(width, height):
    """An RGBA PNG of the mark, centred."""
    scale = min(width / 100.0, height / 120.0)
    ox, oy = (width - 100 * scale) / 2, (height - 116 * scale) / 2
    rows = []
    cover = lambda d: max(0.0, min(1.0, 0.5 - d * scale))  # antialiasing over one pixel
    for y in range(height):
        row = bytearray(b"\0")
        vy = (y + 0.5 - oy) / scale
        for x in range(width):
            vx = (x + 0.5 - ox) / scale
            d = _distance(vx, vy)
            alpha = cover(d - STROKE / 2)
            if alpha <= 0:
                row += b"\0\0\0\0"
                continue
            dot = cover(((vx - DOT_C[0]) ** 2 + (vy - DOT_C[1]) ** 2) ** 0.5 - DOT_R)
            ring = cover(abs(d) - STROKE / 2)
            g = max(dot, ring)
            row += bytes([int(DARK[i] * (1 - g) + GREEN[i] * g + 0.5) for i in range(3)] + [int(alpha * 255 + 0.5)])
        rows.append(bytes(row))
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"".join(rows), 9)) + chunk(b"IEND", b""))


def ico(size=32):
    p = png(size, size)
    return struct.pack("<HHHBBBBHHII", 0, 1, 1, size, size, 0, 0, 1, 32, len(p), 22) + p


def main():
    root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "branding", "osyr")
    out = {}
    for n in (16, 22, 24, 32, 48, 64, 128, 256):
        out["default%d.png" % n] = png(n, n)
    for name, n in (("about-logo", 192), ("about-logo-private", 192)):
        out["content/%s.png" % name] = png(n, n)
        out["content/%s@2x.png" % name] = png(2 * n, 2 * n)
    out["content/about.png"] = png(300, 236)
    out["content/about-logo.svg"] = mark_svg((0, 0, 512, 512), (512, 512))
    out["content/document_pdf.svg"] = mark_svg((0, 0, 256, 256), (256, 256))
    out["content/about-wordmark.svg"] = wordmark_svg("context-fill #00c83c")
    out["content/firefox-wordmark.svg"] = wordmark_svg("context-fill #00c83c")  # (the name is fixed by the code)
    out["document.ico"] = ico(32)
    for path, data in out.items():
        p = os.path.join(root, path)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data)
    print(len(out), "files written under", root)


if __name__ == "__main__":
    main()
