"""Convert books locally. Run books.py --help for options."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys
from tempfile import TemporaryDirectory

import formats
import footnotes as notes
from extraction import BASE, continues, extract_pdf, join_text, join_pages


def chunks(text, limit):
    """Split without overlap, preferring paragraphs, then sentences, then spaces."""
    start = 0
    while start < len(text):
        end = start + limit
        if end >= len(text):
            yield text[start:]
            return
        for separator in ("\n\n", ". ", "? ", "! ", " "):
            pos = text.rfind(separator, start + limit // 2, end + 1)
            if pos >= 0:
                end = pos + len(separator.rstrip())
                break
        part = text[start:end].strip()
        if part:
            yield part
        start = end
        while start < len(text) and text[start].isspace():
            start += 1


def save_text(path, text):
    path.write_text(text + "\n", encoding="utf-8", newline="\n")


def join_markdown(sections, structure, hyphens):
    """Join paragraphs across pages. A continuation-only page has no md_line."""
    blocks, line, previous = [], 1, None
    for record, content in zip(structure, sections):
        record["md_line"] = None
        record["headings"] = re.findall(r"^#{1,6} (.+)$", content, flags=re.M)
        if not content:
            continue
        simple = record["engine"] == "pymupdf"
        if simple and previous and continues(previous, content):
            first, _, content = content.partition("\n\n")
            blocks[-1] = join_text(blocks[-1], first, hyphens)
            line += first.count("\n")
        if content:
            record["md_line"] = line
            blocks.append(content)
            line += content.count("\n") + 2
        previous = blocks[-1].rsplit("\n\n", 1)[-1] if simple else None
    return "\n\n".join(blocks)


def save_md_parts(destination, md, footer, structure, step):
    """Split the assembled text to keep paragraphs intact across files."""
    parts = destination / "md_parts"
    parts.mkdir()
    lines = md.split("\n")
    cuts = [0]
    for i in range(step, len(structure), step):
        line = next((f["md_line"] for f in structure[i:i + step] if f["md_line"]), None)
        if line and line - 1 > cuts[-1]:
            cuts.append(line - 1)
    cuts.append(len(lines))
    for n, (a, b) in enumerate(zip(cuts, cuts[1:]), 1):
        save_text(parts / f"{n:04d}.md", "\n".join(lines[a:b]).rstrip("\n"))
    if footer:
        save_text(parts / "notes.md", footer)


def save_book(destination, sections, structure, report, options, found=(), hyphens=False):
    pdf = "pages" in report
    unit, label = ("page", "Page") if pdf else ("section", "Section")
    texts = [formats.to_text(md) for md in sections]
    report["no_text"] = [i for i, t in enumerate(texts, 1) if not t]
    md = join_markdown(sections, structure, hyphens)
    footer = notes.section(found, formats.from_text)
    md = notes.to_html(md, found)
    footer_md = notes.to_html(footer, found)
    if options.parts:
        save_md_parts(destination, md, footer_md, structure, options.pages if pdf else 1)
    if footer_md:
        md += "\n\n" + footer_md
    if options.md and md:
        save_text(destination / "book.md", md)

    if options.txt or options.rag:
        numbers = {n["id"]: n["number"] for n in found}
        texts = [notes.to_plain(t, numbers) for t in texts]
    if options.txt:
        parts = destination / "parts"
        parts.mkdir()
        text = join_pages(texts, hyphens) if pdf else "\n\n".join(texts)
        if footer:
            notes_txt = notes.to_plain(formats.to_text(footer), numbers)
            save_text(parts / "notes.txt", notes_txt)
            text += "\n\n" + notes_txt
        if text.strip():
            save_text(destination / "book.txt", text)
        step = options.pages if pdf else 1
        for start in range(0, len(texts), step):
            end = min(start + step, len(texts))
            content = "\n\n".join(
                f"[{label} {i + 1}]\n{texts[i]}".rstrip() for i in range(start, end)
            )
            name = f"p{start + 1:04d}-{end:04d}" if pdf else f"s{start + 1:04d}"
            save_text(parts / f"{name}.txt", content)

    if options.rag:
        for n in found:
            texts[n["page"] - 1] += f"\n\n[{n['number']}] {n['text']}"
        total = 0
        with (destination / "rag.jsonl").open("w", encoding="utf-8", newline="\n") as output:
            for number, content in enumerate(texts, 1):
                for n, part in enumerate(chunks(content, options.characters), 1):
                    entry = {
                        "id": f"{report['sha256']}:{unit[0]}{number}:f{n}",
                        "source": report["file"], unit: number,
                        "title": report["title"], "text": part,
                    }
                    output.write(json.dumps(entry, ensure_ascii=False) + "\n")
                    total += 1
        report["chunks"] = total
        print(f"  RAG chunks: {total}.")

    if options.report:
        save_text(destination / "structure.json", json.dumps(structure, ensure_ascii=False, indent=2))
    if found:
        pending = sum(not n["link"] for n in found)
        print(f"  Notes: {len(found) - pending} linked, {pending} pending.")
    if not any(texts) and not footer:
        report["warnings"]["text"] = "No text recovered. Check OCR settings."
        return ""
    return md


def assemble(folder):
    files = sorted(folder.glob("[0-9][0-9][0-9][0-9].md"))
    if not files or any(p.stem != f"{i:04d}" for i, p in enumerate(files, 1)):
        raise ValueError("Check the part numbering starting at 0001.md.")
    notes_md = folder / "notes.md"
    if notes_md.is_file():
        files.append(notes_md)
    return "\n\n".join(p.read_text(encoding="utf-8-sig").strip("\n") for p in files)


def process(path, folder, options):
    kind = ".md" if path.is_dir() else path.suffix.lower()
    if path.is_dir():
        text = assemble(path)
        digest = hashlib.sha256(text.encode()).hexdigest()
    else:
        with path.open("rb") as file:
            digest = hashlib.file_digest(file, "sha256").hexdigest()
    title = path.parent.name if path.is_dir() else path.stem
    report = {"file": path.name, "sha256": digest, "title": title, "author": "", "warnings": {}}
    resources = folder
    if kind in {".txt", ".md"}:
        if options.rag or options.txt or options.parts:
            raise ValueError("For Markdown, TXT and assembled parts, use --pdf, --epub or --md.")
        if not path.is_dir():
            text = path.read_text(encoding="utf-8-sig").strip()
        if not text.strip():
            raise ValueError("The file is empty.")
        md = formats.from_text(text) if kind == ".txt" else text
        resources = path.parent
        if options.md:
            save_text(folder / "book.md", md)
            for src in set(formats.IMAGE.findall(md)):
                if formats.local_image(resources, src):
                    (folder / src).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(resources / src, folder / src)
    else:
        if kind == ".epub":
            sections, title, author = formats.read_epub(path)
            report.update(title=title, author=author, sections=len(sections),
                           engines={"pandoc": len(sections)})
            structure = [{"section": i, "engine": "pandoc"} for i in range(1, len(sections) + 1)]
            md = save_book(folder, sections, structure, report, options)
        else:
            if not (options.md or options.parts or options.report):
                resources = folder.parent / "resources"
                resources.mkdir()
            sections, structure, found, hyphens = extract_pdf(path, resources, options, report)
            md = save_book(folder, sections, structure, report, options, found, hyphens)

    if md and (options.pdf or options.epub):
        body = formats.to_html(md, resources)
        for output_format in ("pdf", "epub"):
            if not getattr(options, output_format):
                continue
            try:
                if output_format == "pdf":
                    formats.create_pdf(folder, body, report["title"], report["author"], resources)
                else:
                    formats.create_epub(folder, body, report["title"], report["author"],
                                        options.epub_language, digest, resources)
            except (OSError, RuntimeError, ValueError) as error:
                report["warnings"][output_format] = str(error)

    if options.report or any(report.get(k) for k in (
            "no_text", "warnings", "check_order", "notes_to_review",
            "poor_ocr", "numbering_to_review", "unmatched_references")):
        save_text(folder / "report.json", json.dumps(report, ensure_ascii=False, indent=2))
        print("  See report.json.")
    for warning in report["warnings"].values():
        print(f"  {warning}", file=sys.stderr)
    return not report["warnings"]


def convert(path, options):
    print(f"Processing {path.name}", flush=True)
    root = options.output.resolve()
    root.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=root) as temp:
        folder = Path(temp) / "book"
        folder.mkdir()
        success = process(path, folder, options)
        destination = root / path.stem
        version = 1
        while destination.exists():
            version += 1
            destination = root / f"{path.stem} ({version})"
        folder.rename(destination)
        print(f"  Saved to {destination}")
        return success


def positive(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("Must be greater than zero.")
    return number


def main(args=None):
    parser = argparse.ArgumentParser(description="Convert PDF and EPUB books. Markdown is the default output.",
                                     allow_abbrev=False)
    parser.add_argument("inputs", nargs="*", type=Path, default=[BASE / "input"],
                        help="PDF, EPUB, Markdown, TXT or folders. Defaults to input/.")
    parser.add_argument("--output", type=Path, default=BASE / "output", help="Output directory.")
    parser.add_argument("--engine", choices=["auto", "pymupdf", "docling"], default="auto",
                        help="PDF engine per page. Pandoc reads EPUB files.")
    parser.add_argument("--pdf", action="store_true", help="Create a PDF with selectable text.")
    parser.add_argument("--md", action="store_true", help="Save editable Markdown.")
    parser.add_argument("--parts", action="store_true", help="Split Markdown for translation.")
    parser.add_argument("--txt", action="store_true", help="Save plain text in full and in parts.")
    parser.add_argument("--report", action="store_true", help="Save the report and structure even when no issues are found.")
    parser.add_argument("--pages", type=positive, default=20, help="Pages per part (20).")
    parser.add_argument("--rag", action="store_true", help="Create rag.jsonl for this run only.")
    parser.add_argument("--characters", type=positive, default=1400, help="Maximum characters per chunk with --rag (1400).")
    parser.add_argument("--ocr", choices=["auto", "always", "never"], default="auto",
                        help="Scan recognition mode (auto).")
    parser.add_argument("--languages", default="spa+eng", help="OCR language models (spa+eng).")
    parser.add_argument("--keep-margins", action="store_true", help="Keep repeated headers and footers.")
    parser.add_argument("--join-hyphens", action="store_true", help="Remove line-end hyphens before lowercase letters.")
    parser.add_argument("--epub", action="store_true", help="Create an EPUB with Pandoc. Accepts Markdown and TXT files too.")
    parser.add_argument("--epub-language", default="und", help="EPUB language code, such as en or es.")
    options = parser.parse_args(args)
    if not any((options.pdf, options.epub, options.md, options.txt, options.rag, options.parts)):
        options.md = True
    paths = {}
    failed = False
    for input in options.inputs:
        input = input.expanduser()
        if input.is_dir() and input.name == "md_parts":
            paths[input.resolve()] = None
        elif input.is_dir():
            books = sorted(p for p in input.iterdir() if p.is_file()
                            and p.suffix.lower() in {".pdf", ".epub"})
            if not books:
                print(f"Put PDF or EPUB files in {input}.", file=sys.stderr)
                failed = True
            for book in books:
                paths[book.resolve()] = None
        elif input.is_file() and input.suffix.lower() in {".pdf", ".epub", ".txt", ".md"}:
            paths[input.resolve()] = None
        else:
            print(f"Missing or unsupported file: {input}", file=sys.stderr)
            failed = True
    for path in paths:
        try:
            if not convert(path, options):
                failed = True
        except (OSError, RuntimeError, ValueError) as error:
            print(f"Error in {path.name}. {error}", file=sys.stderr)
            failed = True
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
