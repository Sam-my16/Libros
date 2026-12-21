"""Split two-page scans and deskew each side before OCR."""
import numpy as np
import pymupdf

DPI = 300


def grayscale(page, dpi, clip=None, rotation=0):
    scale = dpi / 72
    pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale).prerotate(rotation), clip=clip,
                            colorspace=pymupdf.csGRAY, alpha=False)
    return np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)[:, :pix.width]


def sides(page):
    """Return crops in reading order. Split landscape sheets only at a gutter."""
    sheet = page.rect
    if sheet.width < sheet.height * 1.15:
        return [sheet]
    dark = grayscale(page, 72) < 140
    width = dark.shape[1]
    # Ink transitions peak in text and drop in blank areas and shadows.
    changes = (dark[1:] != dark[:-1]).sum(axis=0).astype(float)
    smoothed = np.convolve(changes, np.ones(5) / 5, mode="same")
    a, b = round(width * .42), round(width * .58)
    text = min(np.median(smoothed[round(width * .12):a]), np.median(smoothed[b:round(width * .88)]))
    cut = smoothed[a:b]
    if text < 4 or cut.min() > text * .2:
        return [sheet]
    free = np.flatnonzero(cut <= cut.min() + text * .05) + a
    runs = np.split(free, np.flatnonzero(np.diff(free) > 1) + 1)
    run = max(runs, key=lambda t: (len(t), -abs(t.mean() - width / 2)))
    x = sheet.x0 + (float(run.mean()) + .5) * sheet.width / width
    return [pymupdf.Rect(sheet.x0, sheet.y0, x, sheet.y1), pymupdf.Rect(x, sheet.y0, sheet.x1, sheet.y1)]


def skew(page, clip):
    """Find the rotation within three degrees that concentrates ink in rows."""
    ink = grayscale(page, 100, clip) < 140
    ink = ink & (ink.mean(axis=0) < .5)
    y, x = np.nonzero(ink)
    if len(y) < 200:
        return 0.0

    def sharpness(degrees):
        r = np.radians(degrees)
        rows = np.round(y * np.cos(r) + x * np.sin(r)).astype(int)
        return float((np.bincount(rows - rows.min()).astype(float) ** 2).sum())
    degrees = max((g / 10 for g in range(-30, 31)), key=lambda g: (sharpness(g), -abs(g)))
    return degrees if abs(degrees) >= .2 else 0.0


def remove_lines(data):
    """Remove thin vertical gutter lines away from the text."""
    width, stroke, gap = (round(DPI * score / 72) for score in (20, 3, 10))
    ink = data < 170
    columns = np.flatnonzero(ink.sum(axis=0) > 2)
    if not len(columns):
        return data
    strips = np.split(columns, np.flatnonzero(np.diff(columns) > gap) + 1)
    text_area = max(strips, key=len)
    for strip in strips:
        a, b = strip[0], strip[-1] + 1
        if strip is text_area or b - a > width:
            continue
        piece = ink[:, a:b]
        rows = np.flatnonzero(piece.any(axis=1))
        extension = b - a - piece[rows, ::-1].argmax(axis=1) - piece[rows].argmax(axis=1)
        at_edge = min(a, data.shape[1] - b) < width
        # Gutter lines stay thin across most rows, unlike marginal digits.
        if rows[-1] - rows[0] > len(data) * .15 and (
                at_edge or np.percentile(extension, 80) <= stroke):
            data[:, max(0, a - 3):b + 3] = 255
    return data


def rules(data):
    """Return the heights of isolated horizontal footnote rules in points."""
    ink = data < 150
    height, width = ink.shape
    point = DPI / 72
    found = []
    adjacent = np.zeros(height, int)
    for k in np.flatnonzero(ink.sum(axis=1) > width * .12):
        changes = np.flatnonzero(np.diff(np.r_[0, ink[k].astype(np.int8), 0]))
        adjacent[k] = (changes[1::2] - changes[::2]).max()
    rows = np.flatnonzero(adjacent > width * .12)
    for group in np.split(rows, np.flatnonzero(np.diff(rows) > 1) + 1) if len(rows) else []:
        a, b = group[0], group[-1] + 1
        margin = round(2 * point)
        cleaned = not (ink[max(0, a - margin - 2):max(0, a - 2)].any(axis=0).sum() > width * .03
                      or ink[b + 2:b + margin + 2].any(axis=0).sum() > width * .03)
        if b - a <= 3 * point and cleaned:
            found.append((a + b) / 2 / point)
    return found


def image(page, clip):
    """Return the cleaned, deskewed OCR image and its horizontal rules."""
    data = grayscale(page, DPI, clip, skew(page, clip)).copy()
    height, width = data.shape
    dark_columns = (data < 150).mean(axis=0) > .6
    edge = round(width * .12)
    left, right = np.flatnonzero(dark_columns[:edge]), np.flatnonzero(dark_columns[-edge:])
    if len(left):
        data[:, :left.max() + 4] = 255
    if len(right):
        data[:, max(0, width - edge + right.min() - 4):] = 255
    data = remove_lines(data)
    separators = rules(data)
    cleaned_gray = pymupdf.Pixmap(pymupdf.csGRAY, width, height, data.tobytes(), False)
    pix = pymupdf.Pixmap(pymupdf.csRGB, cleaned_gray)
    pix.set_dpi(DPI, DPI)
    return pix, separators
