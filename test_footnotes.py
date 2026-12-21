"""Footnotes, two-page scans and reproducibility."""
import io
import json
import posixpath
import re
import shutil
import unittest
from unittest.mock import patch
from xml.etree import ElementTree
import zipfile

import pymupdf
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

import footnotes as notes
import extraction as app
from test_books import BaseConversion, rag_only

WIDTH, HEIGHT = 380, 560
BODY = ("La historia de los ríos comienza en la montaña y termina en el mar abierto. "
          "Cada pueblo conserva una memoria distinta de las crecidas y de los puentes. ")


def wrap_lines(text, font, size, width, indent=14):
    rows, current = [], ""
    for word in text.split():
        limit = width - (0 if rows else indent)
        if current and stringWidth(re.sub(r"\^\d+\^", "", f"{current} {word}"), font, size) > limit:
            rows.append(current)
            current = word
        else:
            current = f"{current} {word}".strip()
    return rows + [current]


def draw_line(doc, x, y, row, size, font="Times-Roman"):
    """Draw a line with superscripts marked as ^3^."""
    t = doc.beginText(x, y)
    for i, piece in enumerate(row.split("^")):
        t.setFont(font, size * .6 if i % 2 else size)
        t.setRise(size * .38 if i % 2 else 0)
        t.textOut(piece)
    doc.drawText(t)


def paragraph(doc, x, y, text, size=11, spacing=14.4, indent=14, width=300):
    for i, row in enumerate(wrap_lines(text, "Times-Roman", size, width, indent)):
        draw_line(doc, x + (0 if i else indent), y, row, size)
        y -= spacing
    return y


def page(doc, paragraphs, footer=(), x=40, continues=False):
    y = 510
    for i, text in enumerate(paragraphs):
        y = paragraph(doc, x, y, text, indent=0 if continues and not i else 14)
    y -= 16
    for text, indent in footer:
        y = paragraph(doc, x, y, text, 9, 11.8, indent)


PAGES = [
    (dict(paragraphs=[BODY * 2 + "Así lo contó Ana.^1^ " + BODY,
                    BODY + "Nadie lo negó.^2^ Los vecinos guardaron silencio y"],
          footer=[("^1^ Ana Ruiz, Memorias del agua, Madrid, Alba, 1990, p. 12.", 14),
               ("^2^ Archivo municipal de la comarca, legajo segundo, donde se afirma que las obras "
                "del puente viejo quedaron interrumpidas durante", 14)])),
    (dict(paragraphs=["después volvieron a sus casas. " + BODY * 2,
                    BODY + "La cuenta es exacta.^3^ " + BODY], continues=True,
          footer=[("muchos años por falta de piedra.", 0),
               ("^3^ Luis Vega, Puentes, Lima, Sur, 2001, p. 40. El autor revisa todas las cifras "
                "publicadas hasta entonces en los anuarios.", 14)])),
]


def make_notes(path, pages=PAGES):
    doc = canvas.Canvas(str(path), pagesize=(WIDTH, HEIGHT))
    for data in pages:
        page(doc, **data)
        doc.showPage()
    doc.save()


def make_spread(path, pages=PAGES, rotation=0):
    """Create a two-page scan with no text layer."""
    buffer = io.BytesIO()
    doc = canvas.Canvas(buffer, pagesize=(WIDTH * 2, HEIGHT))
    for i, data in enumerate(pages):
        page(doc, x=40 + i * WIDTH, **data)
    doc.showPage()
    doc.save()
    with pymupdf.open(stream=buffer.getvalue(), filetype="pdf") as font:
        matrix = pymupdf.Matrix(300 / 72, 300 / 72).prerotate(rotation)
        image = font[0].get_pixmap(matrix=matrix)
        width, height = image.width * 72 / 300, image.height * 72 / 300
        png = image.tobytes("png")
    doc = canvas.Canvas(str(path), pagesize=(width, height), invariant=1)
    doc.drawImage(ImageReader(io.BytesIO(png)), 0, 0, width, height)
    doc.showPage()
    doc.save()


class Base(BaseConversion):
    name = "Ríos.pdf"

    def run_cli(self, *args, **options):
        super().run_cli(self.pdf, *args, **options)


class DigitalFootnotes(Base):
    def test_default_markdown_and_translated_pdf(self):
        make_notes(self.pdf)
        self.run_cli(only=True)
        self.assertEqual([p.name for p in self.book.iterdir()], ["book.md"])
        md = self.base / "Translation.md"
        md.write_text(self.read("book.md").replace("Así lo contó", "Así lo explicó"), encoding="utf-8")
        for _ in range(2):
            self.convert(md, "--pdf", only=True)
        destination = self.output / md.stem
        self.assertEqual([p.name for p in destination.iterdir()], ["book.pdf"])
        pdf = destination / "book.pdf"
        self.assertEqual(pdf.read_bytes(), (self.output / "Translation (2)/book.pdf").read_bytes())
        with pymupdf.open(pdf) as doc:
            text = " ".join(" ".join(p.get_text() for p in doc).split())
            self.assertIn("Así lo explicó Ana", text)
            self.assertIn("Memorias del agua", text)
            self.assertNotIn("<sup>", text)
            links = [e for p in doc for e in p.get_links()]
            self.assertEqual(len(links), 6)
            self.assertTrue(all(0 <= e["page"] < len(doc) for e in links))

    def test_assemble_markdown_parts_with_notes(self):
        make_notes(self.pdf)
        self.run_cli("--parts", "--pages", 1, "--md", only=True)
        parts = self.book / "md_parts"
        self.assertEqual(sorted(p.name for p in parts.iterdir()), ["0001.md", "0002.md", "notes.md"])
        self.convert(parts, "--pdf", "--md", only=True)
        assembled = self.output / "md_parts"
        self.assertEqual(self.read("book.md"), self.read("book.md", assembled))
        with pymupdf.open(assembled / "book.pdf") as doc:
            self.assertEqual(sum(len(p.get_links()) for p in doc), 6)

    def test_notes_in_final_section(self):
        make_notes(self.pdf)
        self.run_cli("--ocr", "never")
        body, footer = self.read("book.txt").split("\n\nNotes\n\n")
        self.assertNotIn("Memorias del agua", body)
        self.assertIn("Así lo contó Ana.[1] La historia", body)
        self.assertIn("[1] Ana Ruiz, Memorias del agua", footer)
        self.assertEqual(self.report()["notes"], 3)
        self.assertEqual(self.report()["notes_to_review"], [])

    def test_note_and_paragraph_continue_on_next_page(self):
        make_notes(self.pdf)
        self.run_cli("--ocr", "never")
        for name in ("book.txt", "book.md"):
            text = self.read(name)
            self.assertIn("interrumpidas durante muchos años por falta de piedra.", text)
            self.assertIn("guardaron silencio y después volvieron a sus casas.", text)

    def test_closing_quote_is_not_a_note(self):
        doc = canvas.Canvas(str(self.pdf), pagesize=(WIDTH, HEIGHT))
        page(doc, [BODY * 5])
        y = 250
        for row in wrap_lines(BODY * 2, "Times-Roman", 9, 250):
            draw_line(doc, 70, y, row, 9)
            y -= 11.8
        doc.save()
        self.run_cli("--ocr", "never")
        self.assertNotIn("\nNotes\n", self.read("book.txt"))
        self.assertEqual(self.report()["notes"], 0)

    def test_preserve_unmatched_superscript(self):
        make_notes(self.pdf, [dict(paragraphs=["La superficie mide 20 m^2^ en total. " + BODY * 3])])
        self.run_cli("--ocr", "never")
        self.assertIn("20 m2 en total", self.read("book.txt"))

    def test_report_note_without_reference(self):
        make_notes(self.pdf, [dict(paragraphs=[BODY * 4],
                                    footer=[("^1^ Ana Ruiz, Memorias del agua, Madrid, 1990, y también el "
                                          "segundo tomo de la misma obra.", 14)])])
        self.run_cli("--ocr", "never")
        self.assertIn("[1] Ana Ruiz", self.read("book.txt").split("\nNotes\n")[1])
        self.assertEqual(self.report()["notes_to_review"], [{"page": 1, "notes": ["1"]}])

    def test_parts_keep_notes_separate(self):
        make_notes(self.pdf)
        self.run_cli("--ocr", "never")
        self.assertNotIn("Memorias del agua", self.read("parts/p0001-0002.txt"))
        self.assertIn("[3] Luis Vega", self.read("parts/notes.txt"))

    @rag_only
    def test_rag_includes_notes(self):
        make_notes(self.pdf)
        self.run_cli("--ocr", "never", "--rag")
        self.assertIn("Memorias del agua", self.read("rag.jsonl"))

    def test_docling_preserves_notes(self):
        make_notes(self.pdf)
        heights = []

        def analyze(data, *_):
            with pymupdf.open(stream=data, filetype="pdf") as copy:
                heights.append(copy[0].rect.height)
                text = " ".join(copy[0].get_text().split())
            return text, [], []
        with patch("docling_engine.analyze", side_effect=analyze):
            self.run_cli("--ocr", "never", "--engine", "docling")
        self.assertTrue(all(a < HEIGHT for a in heights))
        body, footer = self.read("book.txt").split("\n\nNotes\n\n")
        self.assertNotIn("Memorias del agua", body)
        self.assertIn("Ana.[1]", body)
        self.assertIn("[2] Archivo municipal", footer)

    def test_docling_reuses_ocr_and_crops_only_footer(self):
        make_notes(self.pdf, PAGES[:1])
        data = self.pdf.read_bytes()
        with pymupdf.open(self.pdf) as pdf:
            page = {"footer": None, "rows": []}
            self.assertIs(app.docling_engine.crop(pdf, 0, data, page), data)
            blocks, _ = app.read_blocks(pdf[0])
            pages, _ = app.separate_notes([blocks], [False], False)
            body = app.docling_engine.crop(pdf, 0, data, pages[0])
            with pymupdf.open(stream=body, filetype="pdf") as clip:
                self.assertIn("Ana", clip[0].get_text())
                self.assertNotIn("Memorias del agua", clip[0].get_text())

    def test_identical_notes_are_not_repeated_footers(self):
        make_notes(self.pdf, [dict(paragraphs=[BODY * 7 + "Fin.^1^"], footer=[("^1^ Ibíd.", 14)])] * 3)
        with patch.object(app, "FOOTER", .5):
            self.run_cli("--ocr", "never")
        self.assertEqual(self.report()["notes"], 3)

    @unittest.skipUnless(shutil.which("pandoc"), "Pandoc missing")
    def test_epub_links_both_ways(self):
        make_notes(self.pdf)
        self.run_cli("--ocr", "never", "--epub", "--pdf")
        with pymupdf.open(self.book / "book.pdf") as doc:
            self.assertEqual(sum(len(p.get_links()) for p in doc), 6)
        links, ids = {}, {}
        with zipfile.ZipFile(self.book / "book.epub") as epub:
            for name in epub.namelist():
                if not name.endswith(".xhtml") or name.endswith("nav.xhtml"):
                    continue
                for e in ElementTree.fromstring(epub.read(name)).iter():
                    if e.get("id"):
                        ids[e.get("id")] = name
                    if e.tag.endswith("}a") and e.get("id"):
                        path, _, anchor = e.get("href").partition("#")
                        path = posixpath.join(posixpath.dirname(name), path) if path else name
                        links[e.get("id")] = (path, anchor)
        self.assertEqual(len(links), 6)
        self.assertEqual(set(links), {f"{kind}-p{page}-{n}" for kind in ("ref", "note")
                                        for page, n in ((1, 1), (1, 2), (2, 1))})
        for source, (path, anchor) in links.items():
            self.assertEqual(ids[anchor], path)
            self.assertEqual(links[anchor][1], source)


class Numbering(unittest.TestCase):
    def test_fill_unreadable_numbers(self):
        self.assertEqual(notes.number_notes([1, None, None, 4, None]), [1, 2, 3, 4, 5])

    def test_correct_isolated_reading(self):
        self.assertEqual(notes.number_notes([10, 11, 2, 13, 14]), [10, 11, 12, 13, 14])

    def test_chapter_reset(self):
        self.assertEqual(notes.number_notes([7, 8, 9, None, 2, 3, 4, 5]), [7, 8, 9, 1, 2, 3, 4, 5])

    def test_missing_note_gap(self):
        self.assertEqual(notes.number_notes([10, 11, 13, 14, 15]), [10, 11, 13, 14, 15])


    def test_partial_readings(self):
        self.assertEqual(notes.number_notes([27, "2?", None, "3?", 1, 32]), [27, 28, 29, 30, 31, 32])

    def test_asterisk_does_not_shift_sequence(self):
        self.assertEqual(notes.number_notes([33, 34, None, 35, 36, 37]), [33, 34, "*", 35, 36, 37])

    def test_numbering_restarts_on_each_page(self):
        starts = [True, True, False, True, True, False, True]
        self.assertEqual(notes.number_notes([1, 1, None, 1, None, 2, 1], starts), [1, 1, 2, 1, 1, 2, 1])

    def test_start_at_one_without_clear_evidence(self):
        self.assertEqual(notes.number_notes([None, "6?", None, None]), [1, 2, 3, 4])

    def test_reset_only_at_page_start(self):
        self.assertEqual(notes.number_notes([7, 8, 9, 10, 1, 2], [True] + [False] * 5), [7, 8, 9, 10, 11, 12])


class OCRRegion(unittest.TestCase):
    """OCR page geometry. Rows contain spacing, indentation and text."""
    BODY = [(14.4, 0, "renglón corriente del cuerpo")] * 20

    def page(self, *footer):
        y, rows = 50, []
        for spacing, indent, text in [*self.BODY, *footer]:
            y += spacing
            rows.append({"x0": 40 + indent, "x1": 320, "y0": y - 9, "y1": y + 2, "base": y, "size": 11, "text": text})
        return {"number": 1, "ocr": True, "rows": rows}

    def test_unreadable_note_number(self):
        p = self.page((32, 22, "Irving Wohlfarth, ensayo"), (12, 0, "que sigue al margen"), (12, 0, "y termina."))
        found = notes.analyze([p], lambda a, b: f"{a} {b}")
        self.assertEqual([n["text"] for n in found], ["Irving Wohlfarth, ensayo que sigue al margen y termina."])

    def test_discard_stray_marks_outside_text(self):
        p = self.page()
        symbol = {**p["rows"][5], "x0": 4, "x1": 5, "text": "|"}
        interior = {**p["rows"][6], "x0": 60, "x1": 70, "text": "***"}
        rows, omitted = notes.remove_symbols([*p["rows"], symbol, interior])
        self.assertEqual((len(rows), omitted), (21, ["|"]))

    def test_misread_image_has_no_footer(self):
        p = self.page((32, 14, "7, Benjamin, carta"), (12, 0, "sigue aquí"), (12, 0, "y más"))
        for f in p["rows"][:15]:
            f["x1"] = f["x0"] + 20
        self.assertEqual(notes.analyze([p], lambda a, b: f"{a} {b}"), [])

    def test_single_line_note_by_height(self):
        p = self.page((32, 14, "HUY, Benjamin, p. 115."))
        p["rows"][-1].update(size=9.6, x1=180)
        self.assertEqual(len(notes.analyze([p], lambda a, b: f"{a} {b}")), 1)

    def test_misread_markers(self):
        cases = {"2xWW, Benjamin, carta": ("2", "xWW, Benjamin, carta"), "M4 Daniel Bensaid": ("M4", "Daniel Bensaid"),
                 "% ], Habermas, obra": ("%", "], Habermas, obra"), "“La historia” sigue": None,
                 "1940 fue el año": None, "Véase el libro": None}
        for text, expected in cases.items():
            self.assertEqual(notes.mark({"text": text}, True), expected, text)

    def test_continue_note_after_period(self):
        one = self.page((32, 14, "1 Ana Ruiz, Memorias"), (12, 0, "termina aquí."))
        two = self.page((32, 0, "Hay otra observación"), (12, 0, "que ocupa"), (12, 0, "tres renglones."))
        two["number"] = 2
        found = notes.analyze([one, two], lambda a, b: f"{a} {b}")
        self.assertEqual(len(found), 1)
        self.assertIn("tres renglones.", found[0]["text"])

    def test_report_unmatched_reference(self):
        p = self.page()
        p["rows"][4]["text"] = "como dijo Benjamin”. 12"
        notes.analyze([p], lambda a, b: f"{a} {b}")
        self.assertTrue(p["missing_footer"])

    def test_internal_gap_keeps_footer_start(self):
        one = self.page((32, 14, "1 Ana Ruiz, Memorias"), (12, 0, "termina aquí."))
        two = self.page((32, 14, "2 Luis Vega, Puentes"), (12, 0, "sigue."), (12, 0, "y más"), (12, 0, "y más"),
                          (20, 0, "otro renglón"), (12, 0, "final."))
        two["number"] = 2
        self.assertEqual(len(notes.analyze([one, two], lambda a, b: f"{a} {b}")), 2)

    def test_unconfirmed_number(self):
        p = self.page((32, 14, "1 Ana"), (12, 0, "one"), (12, 14, "% Eva"), (12, 0, "two"), (12, 14, "3 Luis"),
                        (12, 0, "tres"), (12, 14, "% Rosa"), (12, 0, "cuatro"))
        found = notes.analyze([p], lambda a, b: f"{a} {b}")
        self.assertEqual([(n["number"], n["uncertain"]) for n in found],
                         [("1", False), ("2", False), ("3", False), ("4", True)])

    def test_internal_paragraph_does_not_start_note(self):
        p = self.page((32, 14, "1 Ana Ruiz, Memorias"), (12, 0, "sigue."), (12, 14, "Segundo párrafo"), (12, 0, "end."))
        self.assertEqual(len(notes.analyze([p], lambda a, b: f"{a} {b}")), 1)

    def test_indented_quote_in_footer(self):
        p = self.page((25, 28, "La Historia observa"), (12, 28, "los trabajos"), (12, 28, "sangrientos."))
        self.assertEqual(notes.analyze([p], lambda a, b: f"{a} {b}"), [])

    def test_gap_inside_footer(self):
        p = self.page((32, 14, "7, Benjamin, carta"), (12, 0, "sigue aquí"), (12, 0, "y más"), (12, 0, "y más"),
                        (22, 0, "tras un hueco"), (15, 0, "termina."))
        self.assertEqual(len(notes.analyze([p], lambda a, b: f"{a} {b}")), 1)
        self.assertEqual(p["footer"], 20)


    def test_do_not_link_mismatched_counts(self):
        p = self.page((32, 14, "% Ana Ruiz, Memorias"), (12, 0, "termina aquí."))
        p["rows"][3]["text"] = "dijo Benjamin”. ?"
        p["rows"][6]["text"] = "en Lukács en 1924. *"
        self.assertFalse(notes.analyze([p], lambda a, b: f"{a} {b}")[0]["link"])
        self.assertEqual(p["rows"][6]["text"], "en Lukács en 1924. *")


class LayoutTests(unittest.TestCase):
    """Check the same rules across different layouts."""
    def book(self, spacing=14.4, note_spacing=12, note_size=9, gap=30, indent=14, hanging=0, rule=False, mark="{} ",
              last_body=(), notes_per_page=2):
        pages = []
        for p in range(3):
            y, rows = 50, []

            def row(height, x, text, size=11, right=320, **extra):
                nonlocal y
                y += height
                rows.append({"x0": 40 + x, "x1": right, "y0": y - size * .8, "y1": y + size * .2,
                              "base": y, "size": size, "text": text, **extra})
            for i in range(20):
                row(spacing, 14 if i % 5 == 0 else 0, "renglón corriente del cuerpo del libro")
            for text, x, size, height in last_body:
                row(height, x, text, size)
            for k in range(notes_per_page):
                first = {"rule": True} if rule and not k else {}
                row(note_spacing if k else gap, indent, mark.format(p * notes_per_page + k + 1) + "Ana Ruiz, Memorias",
                     note_size, **first)
                row(note_spacing, hanging, "del agua, Madrid, donde se trata del puente", note_size)
                row(note_spacing, hanging, "y de otras obras.", note_size, 120)
            pages.append({"number": p + 1, "ocr": True, "rows": rows})
        return pages

    def check(self, **layout):
        pages = self.book(**layout)
        found = notes.analyze(pages, lambda a, b: f"{a} {b}")
        self.assertEqual([n["number"] for n in found], list("123456"))
        self.assertTrue(all(n["text"].endswith("otras obras.") for n in found))
        self.assertEqual([p["footer"] for p in pages], [20] * 3)

    def test_unindented_notes(self):
        self.check(indent=0)

    def test_hanging_indent(self):
        self.check(indent=0, hanging=14)

    def test_same_line_spacing(self):
        self.check(note_spacing=14.4)

    def test_no_gap_before_footer(self):
        self.check(gap=15)

    def test_widely_spaced_body(self):
        self.check(spacing=22, gap=34)

    def test_small_body_and_number_with_period(self):
        self.check(spacing=11, note_spacing=9, gap=20, mark="{}. ")

    def test_same_font_with_separator(self):
        self.check(note_size=11, note_spacing=14.4, gap=24, rule=True)

    def without_notes(self, *final):
        pages = self.book(notes_per_page=0, last_body=final)
        self.assertEqual(notes.analyze(pages, lambda a, b: f"{a} {b}"), [])
        return pages

    def test_numbered_list_is_not_a_footer(self):
        self.without_notes(("1. Primera condición", 14, 11, 24), ("que sigue", 0, 11, 14.4), ("2. Segunda condición", 14, 11, 14.4))

    def test_small_quote_is_not_a_note(self):
        self.without_notes(("“Cuando llegó el día", 20, 9, 28), ("todos callaron", 20, 9, 12), ("y se fueron”.", 20, 9, 12))

    def test_narrow_quote_is_not_a_note(self):
        pages = self.book(notes_per_page=0, last_body=[("La historia de los ríos", 30, 9, 28)] + [
            ("sigue la cita estrecha", 30, 9, 12)] * 3)
        for p in pages:
            for f in p["rows"][-4:]:
                f["x1"] = 290
        self.assertEqual(notes.analyze(pages, lambda a, b: f"{a} {b}"), [])

    def test_superscript_one_misread_as_symbol(self):
        pages = self.book(indent=0)
        for p, symbol in zip(pages, "!|?"):
            p["rows"][20]["text"] = symbol + " Ana Ruiz, Memorias"
        notes.analyze(pages, lambda a, b: f"{a} {b}")
        self.assertEqual([len(p["notes"]) for p in pages], [2, 2, 2])

    def test_symbol_after_period_is_reference(self):
        def parsed(text):
            return [c[2] for c in notes.references({"text": text}, True)]
        self.assertEqual(parsed("Así lo contó Ana.? La historia"), ["?"])
        self.assertEqual(parsed("¿Lo contó Ana? La historia. ¡Sí! Y “ella”. Fin"), [])

    def test_footer_starts_at_first_note(self):
        pages = self.book(gap=15)
        for p in pages:       # Only the second reference is legible.
            p["rows"][20]["text"] = "! Ana Ruiz, Memorias"
            p["rows"][4]["text"] = "lo contó Ana. " + p["rows"][23]["text"].split()[0]
        notes.analyze(pages, lambda a, b: f"{a} {b}")
        self.assertEqual([p["footer"] for p in pages], [20] * 3)

    def test_report_poor_ocr(self):
        clean, dirty = self.book()[:2]
        dirty["rows"] = [g for f in dirty["rows"] for g in (f, {**f, "x0": 100, "x1": 103, "text": ":"})]
        self.assertFalse(notes.poor_ocr(clean["rows"]))
        self.assertTrue(notes.poor_ocr(dirty["rows"]))

    def test_verse_is_not_a_note(self):
        self.without_notes(("Para el vuelo están listas", 60, 9, 28), ("mis alas,", 70, 9, 13), ("me gustaría volver", 60, 9, 13))

    def test_misread_illustration_is_not_a_note(self):
        pieces = [(f"{i % 9} ~ a", 10 + 40 * (i % 5), 7, 14 if i % 5 == 0 else 0) for i in range(25)]
        self.without_notes(*pieces)

    def test_report_likely_footer(self):
        pages = self.without_notes(("1 Ana Ruiz, Memorias", 0, 10, 24), ("del agua.", 0, 10, 14.4))
        self.assertTrue(all(p["missing_footer"] for p in pages))


class OCRPage(unittest.TestCase):
    """Headers and layout hints on an OCR page."""
    @staticmethod
    def sheet(columns=False):
        doc = pymupdf.open()
        p = doc.new_page(width=400, height=560)
        p.insert_text((40, 30), "28")
        p.insert_text((220, 30), "WALTER BENJAMIN. AVISO DE INCENDIO", fontsize=8)
        for i in range(20):
            if columns:
                p.insert_text((40, 80 + i * 15), "texto de la izquierda", fontsize=11)
                p.insert_text((220, 80 + i * 15), "texto de la derecha", fontsize=11)
            else:
                short = i % 5 == 4
                p.insert_text((40, 80 + i * 15), "fin del párrafo" if short else "renglón que llega hasta el margen derecho de la página", fontsize=11)
        return doc

    def test_split_header_does_not_imply_columns(self):
        for columns in (False, True):
            with self.sheet(columns) as doc:
                _, originals = app.read_blocks(doc[0], has_ocr=True)
                self.assertEqual("columns" in app.detect(doc[0], originals, has_ocr=True), columns)

    def test_split_header_from_paragraph(self):
        def row(y, text):
            return {"x0": 40, "x1": 300, "y0": y - 9, "y1": y + 2, "base": y, "size": 11, "text": text}
        block = {"zone": "", "rows": [row(40, "UNA LECTURA"), row(64, "body"), row(78, "sigue"), row(92, "más")]}
        parts = app.split_header([block], 560)
        self.assertEqual([len(b["rows"]) for b in parts], [1, 3])
        block["rows"][0] = row(50, "cuerpo también")
        self.assertEqual(len(app.split_header([block], 560)), 1)

    def test_remove_folio_and_header_on_same_line(self):
        with self.sheet() as doc:
            sheets = [app.read_blocks(doc[0])[0] for _ in range(3)]
        row = sheets[0][0]["rows"][0]
        sheets[0][0]["rows"].insert(0, {**row, "x0": 1, "x1": 2, "text": "|"})
        report = {"omitted_margins": {}}
        options = type("O", (), {"keep_margins": False})
        for sheet in app.remove_margins(sheets, [True] * 3, report, options):
            self.assertNotIn("WALTER", "".join(app.block_text(b) for b in sheet))
            self.assertNotIn("28", "".join(app.block_text(b) for b in sheet))


class HyphenTests(unittest.TestCase):
    def test_use_book_vocabulary(self):
        vocabulary = app.vocabulary(["La montaña es franco-alemana y la", "mon-", "taña"])
        self.assertEqual(app.join_text("la mon-", "taña", vocabulary), "la montaña")
        self.assertEqual(app.join_text("la franco-", "alemana", vocabulary), "la franco-alemana")
        self.assertEqual(app.join_text("lo teórico-", "práctico", vocabulary), "lo teórico-práctico")


@unittest.skipUnless((app.BASE / "tessdata/spa.traineddata").exists(), "Spanish OCR model missing")
class ScanTests(Base):
    def test_skewed_spread_with_notes(self):
        make_spread(self.pdf, rotation=1)
        self.run_cli("--languages", "spa")
        self.assertEqual(self.report()["pdf_pages"], 1)
        structure = json.loads(self.read("structure.json"))
        self.assertEqual([(f["page"], f["pdf_page"], f["side"]) for f in structure],
                         [(1, 1, "left"), (2, 1, "right")])
        self.assertEqual([f["engine"] for f in structure], ["pymupdf", "pymupdf"])
        body, footer = self.read("book.txt").split("\n\nNotes\n\n")
        self.assertNotIn("Memorias del agua", body)
        self.assertNotIn("Luis Vega", body)
        self.assertIn("silencio y después volvieron", body)
        self.assertRegex(footer, r"\[1\] Ana Ruiz[^\n]*\n\n\[2\] Archivo[^\n]*durante muchos años[^\n]*\n\n\[3\] Luis Vega")
        self.assertEqual(self.report()["notes"], 3)
        linked = len(re.findall(r'<a id="ref-', self.read("book.md")))
        pending = sum(len(x["notes"]) for x in self.report()["notes_to_review"])
        self.assertEqual(linked + pending, 3)

    def test_detect_footnote_rule(self):
        import scans
        import numpy as np
        sheet = np.full((1600, 1000), 255, np.uint8)
        for y in range(100, 1000, 60):
            sheet[y:y + 30, 100:900:12] = 0      # Rows of letters.
        sheet[1100:1104, 100:350] = 0            # Footnote rule.
        sheet[1200:1230, 100:900:12] = 0
        self.assertEqual([round(y) for y in scans.rules(sheet)], [264])

    def test_redo_invisible_ocr_layer(self):
        make_spread(self.pdf)
        with pymupdf.open(self.pdf) as doc:
            for i in range(20):
                doc[0].insert_text((40, 40 + i * 14), "t'cliNDI romant icismo defectuoso", render_mode=3)
            data = doc.tobytes()
        self.pdf.write_bytes(data)
        self.run_cli("--languages", "spa")
        self.assertNotIn("cliNDI", self.read("book.txt"))
        self.assertEqual(self.report()["ocr"], [1, 2])

    def test_remove_gutter_lines_preserve_text(self):
        import scans
        import numpy as np
        sheet = np.full((1600, 1000), 255, np.uint8)
        sheet[100:1500:20, 200:800] = 0          # Text rows.
        sheet[700:720, 850:870] = 0              # Stray margin mark.
        for y in range(100, 1500, 200):
            sheet[y:y + 60, 40 + y // 40:46 + y // 40] = 0   # Broken, slanted shadow.
            sheet[y:y + 20, 840:875] = 0         # Keep verse numbers.
        clean = scans.remove_lines(sheet.copy())
        self.assertTrue((clean[:, :100] == 255).all())
        self.assertTrue((clean[:, 100:] == sheet[:, 100:]).all())

    def test_same_input_same_output(self):
        make_spread(self.pdf)
        self.run_cli("--languages", "spa")
        self.run_cli("--languages", "spa")
        other = self.output / "Ríos (2)"
        for name in ("book.md", "book.txt", "structure.json", "report.json", "parts/notes.txt"):
            self.assertEqual(self.read(name), self.read(name, other), name)


if __name__ == "__main__":
    unittest.main()
