# Libros · Roadmap

[Setup and examples](README.md) · [Review guidelines](AGENTS.md)

## How it works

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

Choose one or more outputs. The command line defaults to Markdown. Translation is optional. RAG requires an explicit request.

## Next steps in priority order

```mermaid
flowchart LR
    A("1 · Automate<br/>tests") --> B("2 · Expand<br/>footnote checks")
    B --> C("3 · Benchmark<br/>long books")
    C --> D("4 · Verify on<br/>another computer")
    classDef nextStep fill:#115e59,stroke:#0f766e,color:#ffffff
    classDef planned fill:#eef2ff,stroke:#6366f1,color:#1e1b4b
    class A nextStep
    class B,C,D planned
```

- [ ] Run the suite in a clean environment with Python 3.12 and Pandoc. Keep RAG off.
- [ ] Check PDF and EPUB links in both directions by page and numbering sequence. Cover more layouts, asterisks, and numbering resets.
- [ ] Measure time and memory for digital books, scans, and multi-column layouts without publishing the originals.
- [ ] Test the launcher and repeat conversions from a clean clone on another computer.

## Code map

| Stage | Files |
| --- | --- |
| Commands, parts, and assembly | [books.py](books.py) · [Convert.cmd](Convert.cmd) |
| PDF extraction and layout analysis | [extraction.py](extraction.py) · [scans.py](scans.py) · [docling_engine.py](docling_engine.py) |
| Numbering, references, and links | [footnotes.py](footnotes.py) |
| Markdown, PDF, EPUB, and plain text | [formats.py](formats.py) |
| Tests | [test_books.py](test_books.py) · [test_footnotes.py](test_footnotes.py) |
