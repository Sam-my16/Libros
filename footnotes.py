"""Separate footnotes by geometry and numbering. Keep linked references as ⟦p1-1⟧ until export."""
from array import array
from collections import Counter
import html
import re
from statistics import median

SUPER = re.compile("\ue000(.*?)\ue001")
TOKEN = re.compile(r"⟦(p\d+-\d+)⟧")
NUMBER = re.compile(r"\d{1,3}|[*†‡]{1,3}")
# OCR may read a raised number as up to five symbols.
OCR_MARK = re.compile(r"""^([\d'"*%$?!°º#“”»/\\.,|&IlVNYW]{1,5}?)\s?(?=[“"«¿¡(]?[A-ZÁÉÍÓÚÑÜ])""")
# Superscript joined to a word or preceded by a letter, as in M4 Daniel.
BROKEN_MARK = re.compile(r"""^(?!\d{4}\b)([A-Z]\d{1,2}(?=\s)|[\d%*$?!'"/|]{1,4})[\s:]*(?=\S)""")
# Possible misread superscripts when indentation is inconclusive.
SYMBOL = re.compile(r"""[\d*%†‡'"?!|$º°]""")
# Isolated symbols following a word or closing punctuation.
OCR_REFERENCE = re.compile(
    r"""(?<=[\w.,:;”"»)\]…—-])\s?((?:['"*?!%$“”º°]|\d){1,4}|[YP])(?=\s|$)""")
CITATION = re.compile(
    r"(?:\b(?:de|del|el|la|las|los|y|o|en|a|al|entre|hasta|desde|siglo|año|tesis|capítulo|cap|vol|núm|n|pp?|"
    r"of|and|in|to|the|chapter|no)\.?|\d[,.:;–-]?|\b[IVXLC]+,|\b[A-Z]{1,3},)\s*$", re.I)


def strip_marks(text):
    return SUPER.sub(r"\1", text)


def read_blocks(originals):
    """Return rows with geometry. Private-use delimiters mark superscripts."""
    blocks = []
    for block in originals:
        rows = []
        for line in block.get("lines", []):
            spans = [s for s in line["spans"] if s["text"]]
            if not any(s["text"].strip() for s in spans):
                continue
            larger = max(s["size"] for s in spans)
            base = max(s["origin"][1] for s in spans if s["size"] == larger)
            text = ""
            for s in spans:
                value = s["text"].strip()
                raised = s["size"] < larger * .85 and s["origin"][1] < base - larger * .1
                if NUMBER.fullmatch(value) and (s["flags"] & 1 or raised):
                    text += s["text"].replace(value, f"\ue000{value}\ue001")
                else:
                    text += s["text"]
            x0, y0, x1, y1 = line["bbox"]
            rows.append({"x0": x0, "y0": y0, "x1": x1, "y1": y1, "base": base, "size": larger, "text": text})
        if rows:
            rows = merge_fragments(rows)
            if blocks and continues_block(blocks[-1]["rows"], rows):
                blocks[-1]["rows"] += rows
            else:
                blocks.append({"rows": rows, "zone": ""})
    return sorted(blocks, key=lambda b: (min(f["y0"] for f in b["rows"]), min(f["x0"] for f in b["rows"])))


def continues_block(prior, rows):
    """Rejoin blocks that MuPDF split at a trailing superscript."""
    last, first = prior[-1], rows[0]
    return (last["text"].rstrip().endswith("\ue001") and last["size"] == first["size"]
            and 0 < first["base"] - last["base"] < 1.5 * first["size"]
            and abs(first["x0"] - min(f["x0"] for f in prior)) < 2)


def merge_fragments(rows):
    """Merge non-overlapping fragments on the same baseline."""
    merged = []
    for f in rows:
        previous = merged[-1] if merged else None
        if previous:
            overlap = min(previous["y1"], f["y1"]) - max(previous["y0"], f["y0"])
            smaller, larger = sorted((previous["size"], f["size"]))
            if (overlap > .5 * min(previous["y1"] - previous["y0"], f["y1"] - f["y0"])
                    and -1 <= f["x0"] - previous["x1"] < larger * 1.5):
                a, b = previous["text"], f["text"]
                if smaller < larger * .85:   # A superscript stored as a separate line.
                    if previous["size"] < f["size"] and NUMBER.fullmatch(a.strip()):
                        a = f"\ue000{a.strip()}\ue001"
                    elif f["size"] < previous["size"] and NUMBER.fullmatch(b.strip()):
                        b = f"\ue000{b.strip()}\ue001"
                space = "" if f["x0"] - previous["x1"] < larger * .15 or a.endswith(" ") else " "
                previous.update(text=a + space + b, x1=f["x1"], y0=min(previous["y0"], f["y0"]),
                              y1=max(previous["y1"], f["y1"]), size=larger,
                              base=previous["base"] if previous["size"] == larger else f["base"])
                continue
        merged.append(f)
    return merged


def number_notes(readings, starts=None):
    """Find the lowest-cost numbering consistent with full, partial and missing readings. Consecutive
    numbers cost nothing. Skipping one costs 2 plus 0.5 per additional skip. A page-start reset costs
    3.5, a noninitial start costs 2.5, and a standalone asterisk costs 2. Partial matches cost 0.5 or
    1 and contradictions cost 1 or 2."""
    if not readings:
        return []
    firsts = [n for n, c in zip(readings, starts or []) if c and isinstance(n, int)]
    if len(firsts) >= 3 and firsts.count(1) > .6 * len(firsts):
        series = []      # Numbering restarts on each page.
        for start in starts:
            series.append(1 if start else series[-1] + 1)
        return series
    starts = starts or [True] * len(readings)
    readings = [str(n) if n else "" for n in readings]
    digits = [re.sub(r"\D", "", s) for s in readings]
    upper = min(max(int(c or 0) for c in digits if len(c) < 4) + len(readings) + 2, 999)

    numbers = list(map(str, range(upper + 1)))

    def cost(i, n):
        c = digits[i]
        if not c or readings[i] == numbers[n]:
            return 0
        rest = iter(numbers[n])
        if all(x in rest for x in c):
            return 1 if len(c) > 1 and not readings[i].endswith("?") else .5
        return 1 if len(c) == 1 else 2

    # Keep only the best cost per number. Store the predecessor for backtracking.
    # Negative predecessors mark standalone asterisks.
    indices = range(1, upper + 1)
    infinity = float("inf")
    prior = [infinity] + [cost(0, n) + 2.5 * (n != 1) for n in indices]
    path = []
    spacings = [(d, 1 + d / 2) for d in range(2, 9)]
    for i in range(1, len(readings)):
        updated = [infinity]
        sources = array("h", [0])
        for n in indices:
            source, total = n - 1, prior[n - 1]
            if n == 1 and starts[i]:
                source = min(indices, key=prior.__getitem__)
                total = prior[source] + 3.5
            for d, penalty in spacings:
                if d >= n:
                    break
                # Break ties in favor of the smaller predecessor.
                if (candidate := prior[n - d] + penalty) <= total:
                    source, total = n - d, candidate
            total += cost(i, n)
            if not digits[i] and prior[n] + 2 < total:
                source, total = -n, prior[n] + 2
            sources.append(source)
            updated.append(total)
        path.append(sources)
        prior = updated
    n = min(indices, key=prior.__getitem__)
    series = []
    for sources in reversed(path):
        source = sources[n]
        series.append("*" if source < 0 else n)
        n = abs(source)
    return [n, *reversed(series)]


def metrics(pages):
    """Estimate line spacing and font size separately for OCR and digital text."""
    result = {}
    for ocr in (False, True):
        spacings, letters = [], Counter()
        for rows in (p["rows"] for p in pages if p["ocr"] == ocr and p["rows"]):
            height = median(f["y1"] - f["y0"] for f in rows)
            spacings += [b["base"] - a["base"] for a, b in zip(rows, rows[1:])
                       if .5 * height < b["base"] - a["base"] < 3 * height]
            for f in rows:
                letters[round(f["size"], 1)] += len(f["text"])
        result[ocr] = {"spacing": median(spacings) if spacings else 0,
                          "size": letters.most_common(1)[0][0] if letters else 0}
    return result


def margin(rows):
    """Find the leftmost edge shared by at least one fifth of the rows."""
    rows = [f for f in rows if sum(c.isalnum() for c in f["text"]) > 10] or rows
    counts = Counter(round(f["x0"] / 4) for f in rows)
    group = min((k for k in counts if counts[k] + counts[k + 1] >= len(rows) / 5), default=min(counts, default=0))
    return min((f["x0"] for f in rows if round(f["x0"] / 4) in (group, group + 1)), default=0)


def remove_symbols(rows):
    """Separate stray OCR characters outside the text area."""
    text = [f for f in rows if sum(c.isalnum() for c in f["text"]) > 10]
    if not text:
        return rows, []
    left, right = margin(text), max(f["x1"] for f in text)
    stray = [f for f in rows if not re.search(r"\w\w|\d", f["text"])
               and (f["x1"] < left - 4 or f["x0"] > right - 4)]
    return [f for f in rows if f not in stray], [f["text"].strip() for f in stray]


def mark(row, ocr):
    """Return the printed mark and remaining text for a possible note opening."""
    text = row["text"].strip()
    m = re.match("\ue000(.*?)\ue001\\s*", text)
    if not m and ocr:
        m = OCR_MARK.match(text) or BROKEN_MARK.match(text)
    elif not m:
        m = re.match(r"(\d{1,3}|[*†‡]{1,3})(?:[.)]\s*|\s+)(?=\S)", text)
    if not m or (m[1] == "“" and m.end() == 1):
        return None         # Opening quotation mark.
    return m[1], text[m.end():]


def digital_region(rows, metric, open_note):
    """Find the first footer row by font size and note marker."""
    i = len(rows)
    while i and rows[i - 1]["size"] <= metric["size"] * .92:
        i -= 1
    if i in (0, len(rows)):
        return None
    left = margin(rows[:i])
    start = next((k for k in range(i, len(rows)) if mark(rows[k], False)), None)
    if start is None:
        return i if open_note and abs(rows[i]["x0"] - left) < metric["size"] else None
    previous = start     # Rows continuing the previous note.
    while previous > i and rows[previous]["base"] - rows[previous - 1]["base"] < metric["spacing"]:
        previous -= 1
    return previous if abs(rows[previous]["x0"] - left) < metric["size"] else start


def ocr_region(rows, metric, open_note):
    """Find the first footer row by gap, reduced spacing and indentation."""
    spacing = metric["spacing"]
    if not spacing or len(rows) < 3:
        return None
    spacings = [b["base"] - a["base"] for a, b in zip(rows, rows[1:])]
    left, right, candidate = margin(rows), max(f["x1"] for f in rows), None
    font_size = median(f["size"] for f in rows)
    indented = [.55 * spacing <= f["x0"] - left <= 2.2 * spacing for f in rows]
    for i in range(len(rows) - 1, 2, -1):
        if spacings[i - 1] < 1.3 * spacing or not .9 * spacing < median(spacings[:i - 1]) < 1.15 * spacing:
            continue
        footer = rows[i:]
        internal = spacings[i:]
        if internal:
            average = sum(internal) / len(internal)
            if average > .93 * spacing and (median(internal) > .93 * spacing or average > 1.05 * spacing):
                continue
        if sum(s < .3 * spacing for s in internal) > len(footer) / 4:
            continue        # Overlapping fragments can indicate a misread image.
        # Misread images tend to produce short lines.
        if sum(f["x1"] - f["x0"] > .5 * (right - left) for f in rows[:i]) < i / 2:
            continue
        # A quotation stays indented. A note returns to the margin on its second line.
        returns = any(abs(f["x0"] - left) < .55 * spacing for f in footer[1:])
        if indented[i]:
            brief = len(footer) <= 2 or all(f["x1"] <= right - spacing for f in footer)
            starts = mark(footer[0], True)
            single = len(footer) == 1 and footer[0]["size"] < .9 * font_size
            if (returns and (starts or candidate is None)) or (brief and starts) or single:
                return i
        elif abs(footer[0]["x0"] - left) < .55 * spacing:
            if any(s and mark(f, True) for s, f in zip(indented[i + 1:], footer[1:])):
                return i
            if open_note:     # Continue the last note unless another one starts higher up.
                candidate = i
    return candidate


def poor_ocr(rows):
    """Flag scans with many one- or two-character lines."""
    return len(rows) >= 8 and sum(sum(c.isalnum() for c in f["text"]) < 3 for f in rows) > len(rows) / 4


def font_ratio(rows, i):
    """Compare footnote font size with body text, including the opening lines."""
    body = median(f["size"] for f in rows[:i])
    footer = [f["size"] for f in rows[i:]]
    return max(median(footer), sum(footer[:2]) / len(footer[:2])) / body


def region_by_evidence(rows, open_note, profile):
    """Return the footer boundary and a review flag for ambiguous scans. Score smaller type, tighter
    spacing, a gap, a rule, a matching reference and similarity to other notes. Three points plus a
    marker identify a footer. Two points trigger review."""
    best, score = None, 0
    if len(rows) < 8:
        return None, False
    spacings = [b["base"] - a["base"] for a, b in zip(rows, rows[1:])]
    width = max(f["x1"] for f in rows) - margin(rows)
    minimum = .3 * median(spacings)
    if sum(s < minimum for s in spacings) > len(rows) / 5:
        return None, False  # Overlapping fragments can indicate an illustration.
    for i in range(5, len(rows)):
        marker, rule = mark(rows[i], True), rows[i].get("rule")
        if not marker or not SYMBOL.search(marker[0]):
            continue
        spacing = median(spacings[:i - 1])
        if not spacing:
            continue
        if sum(f["x1"] - f["x0"] > .5 * width for f in rows[:i]) < i / 2:
            continue        # Misread image.
        font_size = font_ratio(rows, i)
        spacing_ratio = median(spacings[i:]) / spacing if i < len(rows) - 1 else 1
        gap = spacings[i - 1] >= 1.3 * spacing
        # Without a gap or rule, the font and spacing must change on the first row.
        if not gap and not rule and (font_size > .9 or spacings[min(i, len(spacings) - 1)] > .95 * spacing):
            continue
        cited = any(c[2] == marker[0] for f in rows[:i] for c in references(f, True))
        similar = profile and abs(font_size - profile[0]) < .06 and abs(spacing_ratio - profile[1]) < .06
        total = (font_size <= .92) + (font_size <= .87) + (spacing_ratio <= .93) + gap + 2 * bool(rule) + cited + bool(similar)
        if (font_size <= .92 or spacing_ratio <= .93 or rule) and total > score:
            best, score = i, total
            if total >= 3:
                break       # Stop at the first qualifying note.
    if score < 3:
        return None, score == 2
    if open_note:     # Include continuation lines between the gap or rule and the first marker.
        for g in range(best - 1, 4, -1):
            if spacings[g - 1] >= 1.3 * median(spacings[:g - 1]) or rows[g].get("rule"):
                if font_ratio(rows, g) <= .92:
                    best = g
                break
    return best, False


def layout(pages):
    """Estimate relative font size, spacing and indentation from known notes."""
    letters, spacings, indents = [], [], []
    for p in pages:
        rows, i = p["rows"], p["footer"]
        if not i or i < 3:
            continue
        footer = rows[i:]
        letters.append(font_ratio(rows, i))
        body = median(b["base"] - a["base"] for a, b in zip(rows[:i], rows[1:i]))
        if len(footer) > 1 and body:
            spacings.append(median(b["base"] - a["base"] for a, b in zip(footer, footer[1:])) / body)
        if mark(footer[0], True):
            rest = [f["x0"] for f in footer[1:] if not mark(f, True)]
            if rest:
                indents.append((footer[0]["x0"] - median(rest)) / (body or 1))
    profile = (median(letters), median(spacings)) if len(letters) >= 3 and spacings else None
    indent = median(indents) if indents else 1
    return profile, "indented" if indent >= .4 else "hanging" if indent <= -.4 else "flush"


def starts_note(footer, i, left, spacing, style):
    """Return the marker and text if this row starts a note in the current layout."""
    row, marker = footer[i], mark(footer[i], True)
    if style == "indented":
        if row["x0"] - left < .55 * spacing:
            return None
        # Only the first line can start a note without a legible number.
        return marker or (None if i else ("", row["text"].strip()))
    if not marker or not SYMBOL.search(marker[0]):
        return None
    if style == "hanging":
        return marker if row["x0"] - min(f["x0"] for f in footer) < .4 * spacing else None
    return marker if not i or footer[i - 1]["text"].rstrip()[-1:] in tuple(".!?…”»)]") else None


def reading(raw):
    """Return the number, None for missing digits, or a partial reading such as 2?."""
    raw = raw.rstrip(".,")
    if not re.search(r"[1-9]", raw):
        return None
    return int(raw) if raw.isdigit() else re.sub(r"\D", "", raw) + "?"


def confirm(series):
    """Confirm exact readings and consecutive numbers between confirmed anchors."""
    anchor = None
    for i, note in enumerate(series):
        if i and (note["number"] == "*" or series[i - 1]["number"] == "*"
                  or int(note["number"]) != int(series[i - 1]["number"]) + 1):
            anchor = None
        if note["raw"].rstrip(".,") == note["number"]:
            for other in series[i if anchor is None else anchor:i + 1]:
                other["uncertain"] = False
            anchor = i


def analyze(pages, join_text):
    """Annotate page footers, link body references and return notes in reading order."""
    metric = metrics(pages)
    # Use unambiguous footers to learn the layout of the remaining pages.
    previous = False
    for p in pages:
        p["notes"], p["missing_footer"] = [], False
        p["footer"] = (ocr_region if p["ocr"] else digital_region)(p["rows"], metric[p["ocr"]], previous)
        previous = p["footer"] is not None or (previous and not p["rows"])
    profile = None
    for _ in range(2):
        previous = False
        for p in pages:
            if p["ocr"] and p["footer"] is None:
                p["footer"], p["missing_footer"] = region_by_evidence(p["rows"], previous, profile)
            previous = p["footer"] is not None
        profile, style = layout([p for p in pages if p["ocr"]])

    found, open_note = [], None
    for p in pages:
        rows, start = p["rows"], p["footer"]
        if start is None:
            p["missing_footer"] = p["missing_footer"] or any(
                not p["ocr"] or re.search(r"\d|[*%º°]", raw) for f in rows for *_, raw in references(f, p["ocr"]))
            if rows:
                open_note = None
            continue
        left, footer = margin(rows), rows[start:]
        for i, row in enumerate(footer):
            marker = (starts_note(footer, i, left, metric[True]["spacing"], style) if p["ocr"] else mark(row, False))
            if marker or open_note is None:
                raw, text = marker or ("", row["text"].strip())
                open_note = {"id": f"p{p['number']}-{len(p['notes']) + 1}", "page": p["number"],
                           "raw": raw, "ocr": p["ocr"], "text": strip_marks(text), "link": False}
                p["notes"].append(open_note)
                found.append(open_note)
            else:
                open_note["text"] = join_text(open_note["text"], strip_marks(row["text"]).strip())
    recognized = [n for n in found if n["ocr"]]
    series = number_notes([reading(n["raw"]) for n in recognized], [n["id"].endswith("-1") for n in recognized])
    for note, n in zip(recognized, series):
        note.update(number=str(n), uncertain=True)
    confirm(recognized)
    for note in found:
        note.setdefault("number", note["raw"] or "?")
    for p in pages:
        link_notes(p)
    return found


def references(row, ocr):
    """Return possible references as start, end and raw text."""
    if not ocr:
        return [(m.start(), m.end(), m[1]) for m in SUPER.finditer(row["text"])]
    possible = []
    for m in OCR_REFERENCE.finditer(row["text"]):
        previous, raw = row["text"][:m.start()], m[1]
        if m.start() == m.start(1) and (raw in "”“\"'" or raw in "?!" and previous[-1:] not in ".,;"):
            continue        # Ordinary punctuation.
        if raw.isdigit() and (len(raw) > 3 or CITATION.search(previous)):
            continue
        if raw in "YP" and (previous[-1:] not in ".”,»" or m.end() < len(row["text"].rstrip())):
            continue        # Conjunction at the start of a sentence.
        possible.append((m.start(), m.end(), raw))
    return possible


def link_notes(p):
    """Link only matching references and leave uncertain notes unlinked."""
    if not p["notes"]:
        return
    candidates = [(row, *c) for row in p["rows"][:p["footer"]] for c in references(row, p["ocr"])]
    pairs = []
    if p["ocr"] and len(candidates) == len(p["notes"]):
        # Conflicting readings of two or more digits invalidate a match.
        pairs = [(c, n) for c, n in zip(candidates, p["notes"])
                   if not (c[3].isdigit() and 1 < len(c[3]) == len(n["number"]) and c[3] != n["number"])]
    else:
        for n in p["notes"]:
            matches = [c for c in candidates if c[3] == n["number"]]
            if len(matches) == 1:
                pairs.append((matches[0], n))
    for (row, a, b, _), note in sorted(pairs, key=lambda x: -x[0][1]):
        text = row["text"]
        row["text"] = text[:a].rstrip() + f"⟦{note['id']}⟧" + text[b:]
        note["link"] = True


def relocate(md, p):
    """Relocate links in Docling Markdown using the preceding text."""
    text = " ".join(f["text"] for f in p["rows"][:p["footer"]])
    cleaned = [(i, c) for i, c in enumerate(md) if c.isalnum()]
    plain = "".join(c for _, c in cleaned)
    for m in reversed(list(TOKEN.finditer(text))):
        previous = TOKEN.sub("", strip_marks(text[:m.start()]))
        context = "".join(c for c in previous if c.isalnum())[-25:]
        note = next(n for n in p["notes"] if n["id"] == m[1])
        pos = plain.find(context)
        if not context or pos < 0 or plain.find(context, pos + 1) >= 0:
            note["link"] = False
            continue
        end = cleaned[pos + len(context) - 1][0] + 1
        closing = re.compile(r"[.,;:”»\"')\]…]*").match(md, end).end()
        rest = re.compile(r"\s?" + re.escape(note["raw"])).match(md, closing) if note["raw"] else None
        md = md[:closing] + m[0] + md[rest.end() if rest else closing:]
    return md


def to_html(text, found):
    """Convert pending references to anchors in Markdown or HTML."""
    if not found:
        return text
    numbers = {n["id"]: html.escape(n["number"]) for n in found}
    text = re.sub(r"⟪(p\d+-\d+)⟫", lambda m: (
        f'<a id="note-{m[1]}" href="#ref-{m[1]}">{numbers[m[1]]}.</a>' if m[1] in numbers else m[0]), text)
    return TOKEN.sub(lambda m: f'<sup><a id="ref-{m[1]}" href="#note-{m[1]}">{numbers[m[1]]}</a></sup>'
                     if m[1] in numbers else m[0], text)


def to_plain(text, numbers):
    return re.sub(r"[⟦⟪](p\d+-\d+)[⟧⟫]", lambda m: f"[{numbers[m[1]]}]" if m[1] in numbers else m[0], text)


def section(found, escape):
    """Append notes, keeping unlinked numbers without a return link."""
    if not found:
        return ""
    return "# Notes\n\n" + "\n\n".join(
        (f"⟪{n['id']}⟫ " if n["link"] else escape(f"[{n['number']}] ")) + escape(n["text"])
        for n in found)
