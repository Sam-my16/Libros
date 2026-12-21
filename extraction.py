"""Read PDF pages, recognize scans and reconstruct paragraphs."""
from collections import Counter
from difflib import SequenceMatcher
import os
from pathlib import Path
import re
import unicodedata

import pymupdf

import formats
import docling_engine
import footnotes as notes

BASE = Path(__file__).resolve().parent
LIST_ITEM = re.compile(r"^(?:[•●▪–—*-]|\d+[.)])\s")
FLAGS = pymupdf.TEXTFLAGS_BLOCKS & ~pymupdf.TEXT_PRESERVE_LIGATURES


def vocabulary(texts):
    """Collect complete words with and without hyphens, excluding line breaks."""
    words = set()
    for text in texts:
        for line in notes.strip_marks(text).splitlines():
            line = line.strip()
            found = re.findall(r"[^\W\d_]+(?:-[^\W\d_]+)*", line)
            words.update(p.lower() for p in (found[:-1] if line.endswith("-") else found))
    return words


def join_text(a, b, hyphens):
    """Use True to remove hyphens, False to keep them, or a vocabulary to decide."""
    if a.endswith("\u00ad"):
        return a[:-1] + b
    if not a.endswith("-"):
        return a + " " + b
    if not hyphens or not a[-2:-1].isalpha() or not b[:1].islower():
        return a + b
    if hyphens is True:
        return a[:-1] + b
    start, end = re.search(r"([^\W\d_]+)-$", a), re.match(r"[^\W\d_]+", b)
    if start and end:
        prefix, suffix = start[1].lower(), end[0].lower()
        if prefix + suffix in hyphens and f"{prefix}-{suffix}" not in hyphens:
            return a[:-1] + b
    return a + b


def clean_text(blocks, remove_hyphens):
    """Join lines in a block and separate list items."""
    paragraphs = []
    for block in blocks:
        current = ""
        for line in block.splitlines():
            line = " ".join(unicodedata.normalize("NFC", line).split())
            if not line or LIST_ITEM.match(line):
                if current:
                    paragraphs.append(current)
                current = ""
            if line:
                current = join_text(current, line, remove_hyphens) if current else line
        if current:
            paragraphs.append(current)
    return "\n\n".join(paragraphs).replace("\u00ad", "")


def continues(previous, text):
    """Check whether a page continues the previous paragraph."""
    end = notes.TOKEN.sub("", previous).rstrip()
    return bool(end and text and text[0].islower() and end[-1] not in ".!?…:»”" and not LIST_ITEM.match(text))


def join_pages(pages, remove_hyphens):
    parts = []
    previous = ""
    for text in pages:
        if text:
            if continues(previous, text):
                parts[-1] = join_text(parts[-1], text, remove_hyphens)
            else:
                parts.append(text)
        previous = text
    return "\n\n".join(parts)


FOOTER = 0.91


def split_header(blocks, height):
    """Split a header merged into a paragraph when the first gap is larger."""
    parts = []
    for block in blocks:
        rows = block["rows"]
        n = sum(f["y1"] <= height * .09 for f in rows)
        if 0 < n < len(rows) - 1 and rows[n]["base"] - rows[n - 1]["base"] > 1.3 * (
                rows[n + 1]["base"] - rows[n]["base"]):
            parts.append({**block, "rows": rows[:n]})
            rows = rows[n:]
        parts.append({**block, "rows": rows})
    return parts


def read_blocks(page, has_ocr=False):
    """Return rows for footnotes and original geometry for column detection."""
    height = page.cropbox.height
    originals = page.get_text("dict", flags=FLAGS)["blocks"]
    blocks = notes.read_blocks(originals)
    if has_ocr:
        blocks = split_header(blocks, height)
    for block in blocks:
        row = block["rows"][0]
        adjacent = all(abs(f["base"] - row["base"]) < 6 for f in block["rows"])
        if adjacent and len(block_text(block)) <= 100:
            if row["y1"] <= height * 0.09:
                block["zone"] = "top"
            elif row["y0"] >= height * FOOTER:
                block["zone"] = "bottom"
    return blocks, originals


def block_text(block):
    return "\n".join(f["text"].strip() for f in block["rows"])


def remove_margins(sheets, has_ocr, report, options):
    """Remove folios and recurring headers, allowing minor OCR differences."""
    if options.keep_margins:
        return sheets
    frequency, headers = Counter(), Counter()
    for i, (sheet, ocr) in enumerate(zip(sheets, has_ocr)):
        if ocr:
            rows, stray = notes.remove_symbols([f for b in sheet for f in b["rows"]])
            if stray:
                report["omitted_margins"][i + 1] = stray
                remaining = {id(f) for f in rows}
                for b in sheet:
                    b["rows"] = [f for f in b["rows"] if id(f) in remaining]
                sheet[:] = [b for b in sheet if b["rows"]]
        for b in sheet:
            if b["zone"]:
                line = notes.strip_marks(block_text(b)).replace("\n", " ")
                b["margin"] = line
                frequency[b["zone"], line] += 1
                if ocr and b["zone"] == "top":
                    b["key"] = "".join(c for c in line.lower() if c.isalpha())
                    headers[b["key"]] += 1

    def repeated(block):
        if frequency[block["zone"], block["margin"]] >= 3:
            return True
        # Short footnotes look alike. Only exact repetitions count in footers.
        key = block.get("key", "")
        if len(key) < 8:
            return False
        times = 0
        for t, count in headers.items():
            if SequenceMatcher(None, key, t, False).ratio() >= .8:
                times += count
                if times >= 3:
                    return True
        return False

    result = []
    for i, sheet in enumerate(sheets):
        body = []
        for block in sheet:
            if block["zone"] and len(sheet) > 1:
                line = block["margin"]
                folio = re.fullmatch(r"(?:pág(?:ina)?\.?\s*)?\d{1,4}", line, re.I)
                note = block["zone"] == "bottom" and notes.SUPER.match(block_text(block))
                if folio or (not note and repeated(block)):
                    report["omitted_margins"].setdefault(i + 1, []).append(line)
                    continue
            body.append(block)
        result.append(body)
    return result


def detect(page, originals, has_ocr=False):
    """Detect columns, aligned cells, vector paths and illustrations."""
    width, height = page.cropbox.width, page.cropbox.height
    left, right, rows = [], [], Counter()
    for block in originals:
        for line in block.get("lines", []):
            x0, y0, x1, y1 = line["bbox"]
            rows[round(y0 / 5)] += 1
            if has_ocr and (sum(c.isalnum() for s in line["spans"] for c in s["text"]) < 8
                            or not height * .09 < y0 < height * .91):
                continue    # Ignore folios, headers and stray symbols.
            if x1 <= width * .56 and x0 < width * .35:
                left.append((y0, y1))
            elif x0 >= width * .44 and x1 > width * .55:
                right.append((y0, y1))
    reasons = []
    if min(len(left), len(right)) >= 2:
        start = max(min(left)[0], min(right)[0])
        end = min(max(left)[1], max(right)[1])
        # Short OCR lines alone are insufficient. The two columns must overlap vertically.
        if end > start and (not has_ocr or sum(
                any(a < f and b > i for i, f in right) for a, b in left) >= 3):
            reasons.append("columns")
    if sum(n >= 3 for n in rows.values()) >= 2:
        reasons.append("cells")
    if not has_ocr:
        if sum(len(x["items"]) for x in page.get_cdrawings()) >= 5:
            reasons.append("paths")
        if any(pymupdf.Rect(im["bbox"]).get_area() >= page.rect.get_area() * .04
               for im in page.get_image_info()):
            reasons.append("image")
    return reasons


def recognize(page, options):
    """Recognize each side once for both PyMuPDF and Docling."""
    import scans
    models = Path(os.environ.get("TESSDATA_PREFIX") or BASE / "tessdata")
    if not all((models / f"{lang}.traineddata").is_file() for lang in options.languages.split("+")):
        raise RuntimeError(f"Missing OCR models for {options.languages} in {models}")
    sides = []
    for clip in scans.sides(page):
        image, rules = scans.image(page, clip)
        data = image.pdfocr_tobytes(language=options.languages, tessdata=str(models))
        with pymupdf.open(stream=data, filetype="pdf") as copy:
            side = copy[0]
            blocks, originals = read_blocks(side, has_ocr=True)
            reasons = detect(side, originals, has_ocr=True) if options.engine == "auto" else []
            rows = sorted((f for b in blocks for f in b["rows"]), key=lambda f: f["base"])
            for y in rules:     # Mark the first row below each rule.
                below = next((f for f in rows if f["base"] - f["size"] * .5 > y), None)
                if below:
                    below["rule"] = True
            sides.append((blocks, data, reasons, None))
    return sides


def needs_ocr(page, blocks):
    # Invisible text over an image may be an old OCR layer with unreliable geometry.
    letters = sum(c.isalnum() for b in blocks for f in b["rows"] for c in f["text"])
    if not letters:
        return True
    half = page.rect.get_area() * .5
    image = any(pymupdf.Rect(im["bbox"]).get_area() > half for im in page.get_image_info())
    return image and (letters < 40 or not any(t["type"] != 3 for t in page.get_texttrace()))


def prepare_page(page, options):
    """Return blocks, OCR PDF, layout hints and a warning for each side."""
    blocks, originals = read_blocks(page)
    warning = None
    if options.ocr == "always" or (options.ocr == "auto" and needs_ocr(page, blocks)):
        try:
            sides = recognize(page, options)
            if any(side[0] for side in sides):
                return sides
            if blocks:
                warning = "OCR returned no text. Kept the original text."
        except (RuntimeError, OSError, ValueError) as error:
            warning = f"OCR failed. {error}"
    reasons = detect(page, originals) if options.engine == "auto" and not warning else []
    return [(blocks, None, reasons, warning)]


def separate_notes(sheets, has_ocr, hyphens):
    """Separate notes and keep the linked body text in place."""
    pages = [{"number": i, "ocr": has_ocr[i - 1],
                "rows": sorted((f for b in sheet for f in b["rows"]), key=lambda f: (f["base"], f["x0"]))}
               for i, sheet in enumerate(sheets, 1)]
    found = notes.analyze(pages, lambda a, b: join_text(a, b, hyphens))
    for page, sheet in zip(pages, sheets):
        if page["footer"] is not None:
            footer = {id(f) for f in page["rows"][page["footer"]:]}
            for block in sheet:
                block["rows"] = [f for f in block["rows"] if id(f) not in footer]
            sheet[:] = [b for b in sheet if b["rows"]]
    return pages, found


def extract_pdf(path, folder, options, report):
    sheets, has_ocr, structure, for_docling = [], [], [], {}
    engine_error = None
    with pymupdf.open(path) as pdf:
        if pdf.needs_pass:
            raise ValueError("This PDF requires a password. Use an unlocked copy.")
        if not pdf.is_pdf or not len(pdf):
            raise ValueError("Expected a PDF with at least one page.")
        title = (pdf.metadata.get("title") or "").strip()
        if title.lower() not in {"", "untitled", "anonymous"}:
            report["title"] = title
        report.update(author=pdf.metadata.get("author") or "", pages=len(pdf),
                       ocr=[], omitted_margins={}, engine=options.engine)
        for sheet, page in enumerate(pdf, 1):
            try:
                sides = prepare_page(page, options)
            except (RuntimeError, ValueError, OSError) as error:
                sides = [([], None, [], str(error))]
            for side, (blocks, data, reasons, warning) in enumerate(sides):
                sheets.append(blocks)
                has_ocr.append(bool(data))
                number = len(sheets)
                structure.append({
                    "page": number, "pdf_page": sheet,
                    "side": ("left", "right")[side] if len(sides) > 1 else "single",
                    "engine": "pymupdf", "tables": [], "images": [], "hints": reasons})
                if reasons or options.engine == "docling":
                    for_docling[number] = data
                if data:
                    report["ocr"].append(number)
                if warning:
                    report["warnings"][number] = warning
            if sheet % 25 == 0:
                print(f"  {sheet}/{len(pdf)} PDF pages", flush=True)
        if len(sheets) != len(pdf):
            report.update(pages=len(sheets), pdf_pages=len(pdf))

        hyphens = options.join_hyphens or vocabulary(block_text(b) for sheet in sheets for b in sheet)
        sheets = remove_margins(sheets, has_ocr, report, options)
        pages, found = separate_notes(sheets, has_ocr, hyphens)

        sections = []
        for record, blocks, page in zip(structure, sheets, pages):
            number = record["page"]
            if number in for_docling:
                print(f"  Docling · page {number}/{len(sheets)}", flush=True)
                data = for_docling.pop(number)
                try:
                    if engine_error:
                        raise RuntimeError(engine_error)
                    body = docling_engine.crop(pdf, record["pdf_page"] - 1, data, page)
                    md, tables, images = docling_engine.analyze(
                        body, folder, number, options.keep_margins, page["ocr"])
                    if blocks and not images and not formats.to_text(md):
                        raise ValueError("Docling omitted all text.")
                    sections.append(notes.relocate(md, page) if page["notes"] else md)
                    record.update(engine="docling", tables=tables, images=images)
                    continue
                except Exception as error:
                    if isinstance(error, (ImportError, FileNotFoundError)):
                        engine_error = str(error)
                    if options.engine == "docling":
                        raise RuntimeError(f"Docling failed on page {number}. {error}") from error
                    report["warnings"][number] = f"Used PyMuPDF after a Docling error. {error}"
            text = clean_text((block_text(b) for b in blocks), hyphens)
            sections.append(formats.from_text(notes.strip_marks(text)))
    report["notes"] = len(found)
    report["notes_to_review"] = [
        {"page": p["number"], "notes": pending} for p in pages
        if (pending := [n["number"] for n in p["notes"] if not n["link"]])]
    report["unmatched_references"] = [p["number"] for p in pages if p["missing_footer"]]
    report["poor_ocr"] = [i for i, h in enumerate(sheets, 1)
                                 if has_ocr[i - 1] and notes.poor_ocr([f for b in h for f in b["rows"]])]
    report["numbering_to_review"] = [
        {"page": p["number"], "notes": uncertain} for p in pages
        if (uncertain := [n["number"] for n in p["notes"] if n.get("uncertain")])]
    report["engines"] = dict(Counter(f["engine"] for f in structure))
    report["check_order"] = [f["page"] for f in structure
                                if "columns" in f["hints"] and (f["tables"] or f["images"])]
    return sections, structure, found, hyphens
