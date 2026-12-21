import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from xml.etree import ElementTree

import pymupdf
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

import extraction
import books as app

rag_only = unittest.skipUnless(os.getenv("TEST_RAG") == "1", "Optional RAG")


class BaseConversion(unittest.TestCase):
    name = "My collection.PDF"

    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.pdf = self.base / self.name
        self.output = self.base / "output"
        self.book = self.output / self.pdf.stem

    def convert(self, *args, code=0, only=False):
        if not only and not any(str(a).lower().endswith(".txt") for a in args):
            args = (*args, "--md", "--txt", "--report")
        log = io.StringIO()
        with redirect_stdout(log), redirect_stderr(log):
            result = app.main(["--output", str(self.output), *map(str, args)])
        self.assertEqual(result, code, log.getvalue())

    run_cli = convert

    def read(self, name, folder=None):
        return ((folder or self.book) / name).read_text(encoding="utf-8")

    def report(self):
        return json.loads(self.read("report.json"))


def make_mixed(path):
    doc = canvas.Canvas(str(path), pagesize=(600, 800))
    doc.drawString(50, 600, "Esta página tiene un solo bloque de prosa.")
    doc.showPage()
    doc.setFont("Helvetica-Bold", 21)
    doc.drawString(40, 747, "Estudio del bosque")
    doc.setFont("Times-Roman", 11)
    for column, x in enumerate((40, 315)):
        for row in range(3):
            n = column * 3 + row + 1
            y = 690 - row * 90
            doc.drawString(x, y, f"Sector {n}. Las lluvias de invierno y primavera")
            doc.drawString(x, y - 15, "alimentan los cauces y aumentan la humedad")
            doc.drawString(x, y - 30, "de los bosques de la región. Este aporte")
            doc.drawString(x, y - 45, "permite regar los campos en verano.")
    doc.showPage()
    doc.save()


def create_pdf(path):
    doc = canvas.Canvas(str(path), pagesize=(600, 800))
    doc.setTitle("Día & noche")
    for i in range(1, 4):
        doc.drawString(70, 765, "La biblioteca de mañana")
        doc.drawString(70, 680, f"Capítulo {i}")
        doc.drawString(70, 610, "Un libro de fotogra-")
        doc.drawString(70, 596, "fía en la montaña.")
        doc.drawCentredString(300, 30, str(i))
        doc.showPage()
    doc.showPage()
    doc.save()


def make_scan(path):
    buffer = io.BytesIO()
    doc = canvas.Canvas(buffer, pagesize=(600, 300))
    doc.setFont("Helvetica", 23)
    doc.drawString(40, 150, "El jardín de la montaña.")
    doc.showPage()
    doc.save()
    with pymupdf.open(stream=buffer.getvalue(), filetype="pdf") as font:
        image = font[0].get_pixmap(dpi=200).tobytes("png")
    doc = canvas.Canvas(str(path), pagesize=(600, 300))
    doc.drawImage(ImageReader(io.BytesIO(image)), 0, 0, 600, 300)
    doc.showPage()
    doc.save()


class ConversionTests(BaseConversion):
    def test_preserve_source_headings(self):
        for heading in ("Part II", "Chapter 2", "Parte II", "Capítulo 2"):
            self.assertEqual(app.formats.from_text(heading), "## " + heading)

    @unittest.skipUnless(shutil.which("pandoc"), "Pandoc missing")
    def test_epub_to_pdf_and_md(self):
        epub = self.pdf.with_suffix(".epub")
        subprocess.run(["pandoc", "-f", "markdown", "-t", "epub3", "-o", str(epub)],
                       input="# Inicio\n\nUn jardín.[^1]\n\n[^1]: Note de prueba.".encode(), check=True)
        self.run_cli(epub, "--pdf", "--md", only=True)
        self.assertEqual({p.name for p in self.book.iterdir()}, {"book.pdf", "book.md"})
        with pymupdf.open(self.book / "book.pdf") as doc:
            text = " ".join(p.get_text() for p in doc)
            self.assertIn("Un jardín.", text)
            self.assertIn("Note de prueba.", text)
            self.assertEqual(sum(len(p.get_links()) for p in doc), 2)

    def test_read_page_once_without_ocr(self):
        make_mixed(self.pdf)
        with pymupdf.open(self.pdf) as pdf:
            page = pdf[1]
            with patch.object(page, "get_text", wraps=page.get_text) as read, \
                    patch.object(page, "get_texttrace") as traces:
                [(blocks, _, hints, _)] = extraction.prepare_page(
                    page, SimpleNamespace(engine="auto", ocr="never"))
            self.assertTrue(blocks)
            self.assertIn("columns", hints)
            read.assert_called_once()
            traces.assert_not_called()

    @unittest.skipUnless(shutil.which("pandoc"), "Pandoc missing")
    def test_reproducible_epub(self):
        txt = self.pdf.with_suffix(".txt")
        txt.write_text("Capítulo I\n\nEl viaje.", encoding="utf-8")
        for _ in range(2):
            self.run_cli(txt, "--epub")
        copy = self.output / f"{txt.stem} (2)"
        self.assertEqual((self.book / "book.epub").read_bytes(), (copy / "book.epub").read_bytes())

    @unittest.skipUnless(shutil.which("pandoc"), "Pandoc missing")
    def test_default_folder_and_epub(self):
        input = self.base / "input"
        input.mkdir()
        create_pdf(input / self.pdf.name)
        with patch.object(app, "BASE", self.base):
            self.run_cli("--epub", "--ocr", "never")
        with zipfile.ZipFile(self.book / "book.epub") as epub:
            opf = next(f for f in epub.namelist() if f.endswith(".opf"))
            self.assertIn("Día & noche", "".join(ElementTree.fromstring(epub.read(opf)).itertext()))
        self.assertIn("Capítulo 3", self.read("book.txt"))
        self.assertFalse((self.book / "rag.jsonl").exists())
        self.assertNotIn("chunks", self.report())

    def test_character_limit_does_not_enable_rag(self):
        create_pdf(self.pdf)
        with patch.object(app, "chunks") as chunks:
            self.run_cli(self.pdf, "--ocr", "never", "--characters", 35)
            chunks.assert_not_called()
        self.assertFalse((self.book / "rag.jsonl").exists())

    def test_pdf_parts(self):
        create_pdf(self.pdf)
        self.run_cli(self.pdf, "--ocr", "never", "--join-hyphens", "--pages", 2)
        text = self.read("book.txt")
        self.assertEqual(text.count("fotografía en la montaña."), 3)
        self.assertNotIn("biblioteca", text)
        self.assertNotIn("[Page", text)
        self.assertIn("[Page 4]", self.read("parts/p0003-0004.txt"))
        report = self.report()
        self.assertEqual(report["no_text"], [4])
        self.assertEqual(report["omitted_margins"]["2"], ["La biblioteca de mañana", "2"])

    @rag_only
    def test_explicit_pdf_rag(self):
        create_pdf(self.pdf)
        self.run_cli(self.pdf, "--ocr", "never", "--join-hyphens", "--rag", "--characters", 35)
        text = self.read("book.txt")
        rows = [json.loads(line) for line in self.read("rag.jsonl").splitlines()]
        self.assertEqual({f["page"] for f in rows}, {1, 2, 3})
        self.assertEqual(len({f["id"] for f in rows}), len(rows))
        self.assertTrue(all(0 < len(f["text"]) <= 35 for f in rows))
        self.assertEqual(" ".join(f["text"] for f in rows).split(), text.split())

    def test_batch_error_and_rerun(self):
        create_pdf(self.pdf)
        (self.base / "broken.pdf").write_bytes(b"Broken PDF")
        self.run_cli(self.base, "--ocr", "never", code=1)
        (self.book / "book.txt").write_text("My edits", encoding="utf-8")
        self.run_cli(self.pdf, "--ocr", "never", "--keep-margins")
        self.assertEqual(self.read("book.txt"), "My edits")
        copy = self.output / "My collection (2)" / "book.txt"
        self.assertIn("La biblioteca de mañana", copy.read_text(encoding="utf-8"))

    def test_missing_ocr_model(self):
        make_scan(self.pdf)
        self.run_cli(self.pdf, "--languages", "nonexistent", code=1)
        self.assertFalse((self.book / "book.txt").exists())
        self.assertIn("OCR", self.report()["warnings"]["1"])

    @unittest.skipUnless((app.BASE / "tessdata/spa.traineddata").exists(), "Spanish OCR model missing")
    def test_automatic_ocr(self):
        make_scan(self.pdf)
        self.run_cli(self.pdf, "--languages", "spa")
        self.assertIn("jardín de la montaña", self.read("book.txt"))
        self.assertEqual(self.report()["ocr"], [1])

    @unittest.skipUnless(shutil.which("pandoc"), "Pandoc missing")
    def test_translated_epub(self):
        txt = self.pdf.with_suffix(".txt")
        txt.write_text("Primer párrafo.\n\n2 < 3 & 5 > 4.", encoding="utf-8")
        self.run_cli(txt, "--epub", "--epub-language", "es")
        with zipfile.ZipFile(self.book / "book.epub") as epub:
            self.assertEqual(epub.read("mimetype"), b"application/epub+zip")
            pages = [ElementTree.fromstring(epub.read(f)) for f in epub.namelist()
                       if f.endswith(".xhtml")]
            content = " ".join("".join(p.itertext()) for p in pages)
            self.assertIn("Primer párrafo.", content)
            self.assertIn("2 < 3 & 5 > 4.", content)

    @rag_only
    def test_chunk_limits(self):
        for limit in range(1, 20):
            text = "a" * 20 + " fin. Otra oración.\n\nPárrafo."
            parts = list(app.chunks(text, limit))
            self.assertTrue(all(0 < len(p) <= limit for p in parts))
            self.assertEqual("".join("".join(parts).split()), "".join(text.split()))

    def test_page_continuity(self):
        self.assertEqual(app.join_pages(["Un día", "en el mar."], False), "Un día en el mar.")
        self.assertEqual(app.join_pages(["teórico-", "práctico"], False), "teórico-práctico")

    def test_automatic_engine_and_markdown(self):
        make_mixed(self.pdf)
        result = ("## Resultados\n\n| Mes | Total |\n|---|---|\n| Abril | 55 |", [], [])
        with patch("docling_engine.analyze", return_value=result) as analyze:
            self.run_cli(self.pdf)
            analyze.assert_called_once()
            self.assertEqual(analyze.call_args.args[2], 2)
        structure = json.loads(self.read("structure.json"))
        self.assertEqual([f["engine"] for f in structure], ["pymupdf", "docling"])
        self.assertIn("columns", structure[1]["hints"])
        line = structure[1]["md_line"]
        self.assertEqual(self.read("book.md").splitlines()[line - 1], "## Resultados")
        self.assertIn("Abril | 55", self.read("book.txt"))
        self.assertNotIn("##", self.read("book.txt"))
        self.assertIn("Resultados", self.read("parts/p0001-0002.txt"))
        self.assertFalse((self.book / "rag.jsonl").exists())

    def test_manual_engines_and_automatic_fallback(self):
        make_mixed(self.pdf)
        with patch("docling_engine.analyze", side_effect=ImportError("Missing model")) as analyze:
            self.run_cli(self.pdf, "--engine", "pymupdf")
            analyze.assert_not_called()
            self.run_cli(self.pdf, "--engine", "docling", code=1)
            self.assertEqual(analyze.call_args.args[2], 1)
            self.run_cli(self.pdf, code=1)
        fallback = self.output / "My collection (2)"
        report = json.loads(self.read("report.json", fallback))
        self.assertEqual(report["engines"], {"pymupdf": 2})
        self.assertIn("Missing model", report["warnings"]["2"])

    @unittest.skipUnless(shutil.which("pandoc"), "Pandoc missing")
    def test_epub_to_text_and_sections(self):
        epub = self.pdf.with_suffix(".EPUB")
        original = ("# Capítulo I\n\nUna *historia* del [mar](https://example.org).[^1]\n\n"
                    "[^1]: La nota del autor.\n\n# Capítulo II\n\nEl último párrafo.")
        subprocess.run(["pandoc", "-f", "markdown", "-t", "epub3", "-M", "title=El viaje",
                        "-o", str(epub)], input=original.encode(), check=True)
        with patch.object(app, "chunks") as chunks:
            self.run_cli(self.base, "--md")
            chunks.assert_not_called()
        self.assertFalse((self.book / "rag.jsonl").exists())
        self.assertFalse((self.book / "book.epub").exists())
        self.assertIn("# Capítulo II", self.read("book.md"))
        self.assertIn("Una historia del mar.", self.read("book.txt"))
        self.assertNotIn("https", self.read("book.txt"))
        self.assertIn("La nota del autor.", self.read("parts/s0001.txt"))
        self.assertIn("El último párrafo.", self.read("parts/s0002.txt"))

    @rag_only
    @unittest.skipUnless(shutil.which("pandoc"), "Pandoc missing")
    def test_explicit_epub_rag(self):
        epub = self.pdf.with_suffix(".EPUB")
        subprocess.run(["pandoc", "-f", "markdown", "-t", "epub3", "-M", "title=El viaje",
                        "-o", str(epub)], input=b"# I\n\nUno\n\n# II\n\nDos", check=True)
        self.run_cli(epub, "--rag")
        rows = [json.loads(s) for s in self.read("rag.jsonl").splitlines()]
        self.assertEqual([r["section"] for r in rows], [1, 2])
        self.assertNotIn("page", rows[0])
        self.assertEqual(rows[0]["title"], "El viaje")

    @unittest.skipUnless(extraction.docling_engine.MODELS.is_dir(), "Docling models missing")
    def test_real_docling_two_columns(self):
        make_mixed(self.pdf)
        self.run_cli(self.pdf)
        engines = self.report()["engines"]
        self.assertEqual(engines, {"pymupdf": 1, "docling": 1})
        text = self.read("book.txt")
        order = [text.index(f"Sector {n}") for n in range(1, 7)]
        self.assertEqual(order, sorted(order))


if __name__ == "__main__":
    unittest.main()
