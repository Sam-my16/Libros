# Libros

Convert **PDF and EPUB** books to editable Markdown, a typeset PDF, or EPUB 3. Everything runs locally. You can translate the Markdown with an LLM of your choice and use the reviewed text to build a new book.

The workflow for extracting, reviewing, and assembling a book in parts is based on [gvmfhy’s PDF Translator](https://github.com/gvmfhy/pdf-translator). Libros adds EPUB input, OCR for scanned pages, and footnote handling.

## Windows setup

Use Python 3.12. To read or write EPUB files, install [Pandoc](https://pandoc.org/installing.html). Run these commands in PowerShell from the repository root.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

**Drag a book onto [Convert.cmd](Convert.cmd)** and press **M** for Markdown, **P** for PDF, or **E** for EPUB. To process a batch, put your PDFs and EPUBs in [input/](input/) and double-click the launcher.

## Command line

```powershell
$python = ".\.venv\Scripts\python.exe"
& $python books.py ".\input\Essay.pdf" --epub
& $python books.py ".\input\Novel.epub" --pdf
& $python books.py ".\input\Essay.pdf" --md --pdf --epub
```

**Markdown is the default.** Without a path, the converter reads PDFs and EPUBs directly inside `input/`. It saves each book in `output/<name>/`. Repeat runs create new folders with suffixes such as ` (2)` and ` (3)`.

| Option | Output |
| --- | --- |
| `--md` | Editable `book.md` with detected headings, tables, and footnote links. |
| `--pdf` | `book.pdf` with selectable text, numbered A5 pages, and linked notes. Text reflows, so page breaks can change. |
| `--epub` | `book.epub` in EPUB 3 format. Set the language with `--epub-language en`. |
| `--parts` | Numbered files in `md_parts/`, grouped by 20 PDF pages or one EPUB section by default. |
| `--txt` | `book.txt` and plain-text parts with page or section references. |

**RAG is optional and off by default.** Only use `--rag` when explicitly requested. It writes `rag.jsonl` for a PDF or EPUB. The `--characters` option adjusts the chunk size without enabling RAG. Libros does not generate embeddings or vector databases.

## Translate with an LLM

1. Extract the book with `--md`. Add `--parts` to work in smaller batches.
2. Translate a copy of `book.md` or the files in `md_parts/`. Keep proper names, numbering, footnote tags, IDs, image paths, and table formatting intact. Include `notes.md` if present. Libros does not send book content to any external service.
3. Review the translation and the transitions between parts using [AGENTS.md](AGENTS.md). Export the reviewed file or pass the complete folder named `md_parts`. Libros joins the numbered files starting at `0001.md` and appends `notes.md` last.

```powershell
& $python books.py ".\input\Essay.pdf" --md --parts --pages 10
# After review, choose either the complete file or the folder of parts.
& $python books.py ".\Translation.md" --pdf --epub --epub-language en
& $python books.py ".\Translation\md_parts" --pdf --epub --epub-language en
```

Keep `images/` beside the complete Markdown file or the `md_parts/` folder. Libros embeds only local figures that follow its generated path pattern. EPUB extraction retains text and image descriptions but omits the original illustrations. You can also export a UTF-8 TXT file to PDF or EPUB.

## Optional models

Download the resources you need once. Git excludes models, input books, and generated output.

**Scans.** PyMuPDF uses Tesseract. The default for `--languages` is `spa+eng`. For other languages, download the matching files from [tessdata_fast](https://github.com/tesseract-ocr/tessdata_fast). If set, `TESSDATA_PREFIX` takes precedence over the local `tessdata/` folder.

```powershell
New-Item -ItemType Directory -Force .\tessdata | Out-Null
foreach ($language in 'spa','eng') {
    Invoke-WebRequest "https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/main/$language.traineddata" -OutFile ".\tessdata\$language.traineddata"
}
```

**Tables, columns, and figures.** The default `auto` engine uses PyMuPDF and selects Docling for pages with signs of a complex layout. Download the Docling models with this command.

```powershell
.\.venv\Scripts\docling-tools.exe models download layout tableformer --output-dir .\models
```

If Docling fails in automatic mode, Libros keeps the PyMuPDF text and records a warning. With `--engine docling`, a failure stops that book. The batch continues with the remaining books.

## Review the results

Libros saves `report.json` when it finds issues. Use `--report` to always save the report and, for PDFs and EPUBs, `structure.json`. For scans, use `pdf_page` and `side` to locate each page in the original. Check reading order, OCR quality, and unresolved notes before translating.

Run `& $python books.py --help` for all options. The exit code is 1 for errors or extraction warnings. Unresolved notes alone do not stop the batch.

## Development

```powershell
& $python -m pip install reportlab==5.1.3
& $python -m unittest -v
```

Tests use temporary books. Integration tests require the corresponding local resources. Tests that generate RAG chunks require explicit authorization and `TEST_RAG=1`.

For reproducible output, use the same software versions and models. Pandoc uses January 1, 1980 as a fixed build date unless you set `SOURCE_DATE_EPOCH`.

[View the workflow and roadmap](ROADMAP.md)
