# Libros

```mermaid
flowchart TD
    P([PDF]) --> A["PyMuPDF · OCR as needed<br/>Notes, columns, and tables"]
    E([EPUB]) --> B["Pandoc<br/>Sections in reading order"]
    A --> M["Markdown"]
    B --> M
    M --> D(["book.md"])
    M --> T(["md_parts/"])
    D -.-> L["Translate and review<br/>outside Libros"]
    T -.-> L
    L --> C["Assemble and typeset"]
    M --> C
    C --> F(["book.pdf"])
    C --> G(["book.epub"])
    M -.->|"Only with --rag"| R(["rag.jsonl"])

    classDef source fill:#e0e7ff,stroke:#6366f1,color:#1e1b4b
    classDef core fill:#115e59,stroke:#0f766e,color:#ffffff
    classDef output fill:#ccfbf1,stroke:#0d9488,color:#134e4a
    classDef optional fill:#fef3c7,stroke:#b45309,color:#78350f,stroke-dasharray:5 4
    class P,E source
    class M core
    class D,T,F,G output
    class R,L optional
```

Convert PDF and EPUB books locally to editable Markdown, selectable-text PDF, or EPUB 3.

*Libros is continually improving.*

## Quick start

Use Python 3.12 and install [Pandoc](https://pandoc.org/installing.html) for EPUB support. Run these commands in PowerShell from the repository root.

```powershell
python -m venv .venv
$python = ".\.venv\Scripts\python.exe"
& $python -m pip install -r requirements.txt
```

Drag a book onto [Convert.cmd](Convert.cmd) and press **M** for Markdown, **P** for PDF, or **E** for EPUB. For a batch, put books in [input/](input/) and double-click the launcher.

## Command line

```powershell
& $python books.py ".\input\Essay.pdf" --epub
& $python books.py ".\input\Novel.epub" --pdf
& $python books.py ".\input\Essay.pdf" --md --parts
& $python books.py ".\Translation.md" --pdf --epub --epub-language en
```

Markdown is the default. Each run creates a new folder under `output/`. Check `report.json` for extraction issues and unresolved notes.

**Translation.** Edit a copy of `book.md` or translate the numbered files in `md_parts/`, including `notes.md` when present. Preserve names, links, and image paths. After [review](AGENTS.md), pass the file or the entire `md_parts` folder to Libros.

**RAG is off by default.** Only use `--rag` when explicitly requested. It writes `rag.jsonl` without creating embeddings or a vector database.

<details>
<summary>Optional models for scans and complex layouts</summary>

For OCR, place [Tesseract language files](https://github.com/tesseract-ocr/tessdata_fast) in `tessdata/`. The default `spa+eng` requires `spa.traineddata` and `eng.traineddata`. Use `--languages eng` for English only.

For tables, columns, and figures, download the Docling models.

```powershell
.\.venv\Scripts\docling-tools.exe models download layout tableformer --output-dir .\models
```

</details>

The translation workflow is based on [gvmfhy’s PDF Translator](https://github.com/gvmfhy/pdf-translator).

## License

[MIT](LICENSE). It covers the code in this repository, not the books you convert. Dependencies keep their own licenses. In particular, [PyMuPDF](https://pymupdf.readthedocs.io/en/latest/about.html#license-and-copyright) is AGPL-3.0 or commercial, which matters if you redistribute Libros together with it.
