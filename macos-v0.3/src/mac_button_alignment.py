"""Measure the positions of visible symbol and title ink in a captured macOS button."""
from collections import Counter
from statistics import median


_LINEAR = tuple((value / 255 / 12.92 if value <= 10 else ((value / 255 + .055) / 1.055) ** 2.4)
                for value in range(256))


def _luma(rgb):
    return .2126 * _LINEAR[rgb[0]] + .7152 * _LINEAR[rgb[1]] + .0722 * _LINEAR[rgb[2]]


def glyph_alignment(picture, rect_px, *, scale, label, symbol, primary=False, button_class="ttk.Button"):
    """rect_px is the complete control in screenshot pixels, with exclusive right/bottom."""
    left, top, right, bottom = map(round, rect_px)
    assert scale > 0 and 0 <= left < right <= picture.width() and 0 <= top < bottom <= picture.height(), (label, rect_px)
    width, height = right - left, bottom - top
    # Tk's Aqua widget frame includes its bezel, focus ring and shadow. On both
    # flat and glass buttons select the body rows by their *local* fill colour.
    # No assumed tint, antialiasing colour, exact symbol size or font baseline.
    inset = max(2, round(5 * scale))
    xs = range(left + inset, right - inset)
    rows = {}
    backgrounds = {}
    for y in range(top + max(1, round(2 * scale)), bottom - max(1, round(2 * scale))):
        pixels = [(x, picture.get(x, y)[:3]) for x in xs]
        assert pixels, (label, "empty button body", rect_px)
        # Quantization keeps a small AppKit gradient from giving solid title
        # pixels more votes than the bezel on a row.
        bins = Counter(tuple(c // 12 for c in rgb) for _, rgb in pixels)
        bucket, count = bins.most_common(1)[0]
        offset = 0
        if button_class == "NSButton":
            # The SDK 15 bezel on macOS 26 can straddle a bin boundary
            # (e.g. red 191/192). Then a single line of the title wins the
            # vote and looks like the end of the button. Try a second grid
            # shifted half a bin before measuring the unchanged ink limits.
            shifted = Counter(tuple((c + 6) // 12 for c in rgb) for _, rgb in pixels)
            other, other_count = shifted.most_common(1)[0]
            if other_count > count:
                offset, bucket = 6, other
        fill = next(rgb for _, rgb in pixels if tuple((c + offset) // 12 for c in rgb) == bucket)
        backgrounds[y] = _luma(fill)
        fill_luma = backgrounds[y] + .05
        ink = []
        for x, rgb in pixels:
            luma = _luma(rgb) + .05
            ratio = max(fill_luma, luma) / min(fill_luma, luma)
            if ratio >= 2.0:
                ink.append((x, y))
        rows[y] = ink

    center = top + height // 2
    body_fill = median(backgrounds[y] for y in backgrounds if abs(y - center) <= max(1, round(2 * scale)))
    # Stop at the first upper/lower transition out of the actual button fill.
    # Reject a line that is mostly ink (a horizontal focus ring or bezel edge).
    ink = []
    for direction in (-1, 1):
        y = center if direction < 0 else center + 1
        while y in rows:
            if abs(backgrounds[y] - body_fill) > .17 or len(rows[y]) > .68 * len(xs):
                break
            ink.extend(rows[y])
            y += direction
    # Older SDKs draw the native bezel inside the NSButton frame. Its
    # contrasting exterior can occupy both edges across the entire body.
    # Remove only contiguous edge runs on those rows, never isolated glyphs.
    if button_class == "NSButton":
        points = set(ink)
        edges = (xs.start, xs.stop - 1)
        paired = [y for y in rows if all((x, y) in points for x in edges)]
        if len(paired) >= height / 2:
            for y in paired:
                for x, step in zip(edges, (1, -1)):
                    while (x, y) in points:
                        points.remove((x, y))
                        x += step
            ink = sorted(points)
    assert ink, (label, symbol, "no visible symbol/title ink", rect_px)
    counts = Counter(x for x, _ in ink)
    columns = sorted(x for x, count in counts.items() if count >= max(1, round(scale * .65)))
    assert columns, (label, "no repeatable ink column", rect_px)
    candidates = []
    for a, b in zip(columns, columns[1:]):
        gap = (b - a - 1) / scale
        icon_width = (a - columns[0] + 1) / scale
        if gap >= 2 and 3 <= icon_width <= 24 and (columns[-1] - b) / scale >= 7:
            candidates.append((gap - .16 * abs(icon_width - 12), a, b))
    assert candidates, (label, symbol, "no whitespace separating symbol and title", rect_px, columns)
    _, icon_end, title_start = max(candidates)
    split_gap = title_start - icon_end - 1
    # An ordinary inter-character gap must not be mistaken for an icon-title
    # boundary if the icon actually overlaps the first character.
    title_gaps = [b - a - 1 for a, b in zip(columns, columns[1:]) if a >= title_start]
    if split_gap / scale < 3.5:
        assert sum(g >= split_gap for g in title_gaps) < 3, (label, symbol, "indistinct icon-title gap", rect_px)
    icon = [(x, y) for x, y in ink if columns[0] <= x <= icon_end]
    title = [(x, y) for x, y in ink if title_start <= x <= columns[-1]]
    def bounds(points):
        xx, yy = zip(*points)
        return [min(xx), min(yy), max(xx) + 1, max(yy) + 1]
    icon_box, title_box = bounds(icon), bounds(title)
    combined = bounds(icon + title)
    margins = [(combined[0] - left) / scale, (combined[1] - top) / scale,
               (right - combined[2]) / scale, (bottom - combined[3]) / scale]
    # The vertical center of mass accounts for visually asymmetric SF Symbols.
    icon_center = sum(y + .5 for _, y in icon) / len(icon)
    title_center = sum(y + .5 for _, y in title) / len(title)
    dy = (icon_center - title_center) / scale
    gap = (title_box[0] - icon_box[2]) / scale
    evidence = {"label": label, "symbol": symbol, "class": button_class, "primary": bool(primary),
                "control_pixels": list(rect_px), "scale": round(scale, 3), "icon_ink_pixels": icon_box,
                "text_ink_pixels": title_box, "icon_text_gap_pt": round(gap, 2),
                "icon_minus_text_center_y_pt": round(dy, 2),
                "text_minus_control_center_y_pt": round((title_center - (top + height / 2)) / scale, 2),
                "margins_ltrb_pt": [round(m, 2) for m in margins]}
    assert len(icon) / scale**2 >= 4 and len(title) / scale**2 >= 8, evidence
    assert 2 <= gap <= 16 and abs(dy) <= 4.5, evidence
    assert abs(evidence["text_minus_control_center_y_pt"]) <= 4.5, evidence
    assert min(margins[0], margins[2]) > inset / scale and min(margins[1], margins[3]) >= 1.5, evidence
    assert abs(margins[0] - margins[2]) <= max(10, .09 * width / scale), evidence
    return evidence
