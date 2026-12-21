"""Convert between Markdown, plain text, PDF and EPUB."""
from collections import Counter
import html
import json
import os
import re
import shutil
import subprocess
from uuid import NAMESPACE_URL, uuid5

from markdown_it import MarkdownIt

import pymupdf

import footnotes as notes


MD = MarkdownIt("commonmark", {"html": False}).enable("table")


def from_text(text):
    """Escape literal PDF and TXT punctuation before parsing Markdown."""
    parts = []
    for p in text.split("\n\n"):
        title = re.fullmatch(r"(?:cap[ií]tulo|chapter|parte|part)\s+(?:\d+|[ivxlcdm]+)", p, re.I)
        p = re.sub(r"([\\*_\x60\[\]<>|&~])", r"\\\1", p)
        p = re.sub(r"^([#=+-]|\d+[.)])", lambda m: m[0][:-1] + "\\" + m[0][-1], p, flags=re.M)
        parts.append(("## " if title else "") + p)
    return "\n\n".join(parts)


def to_text(markdown):
    """Remove markup and image paths while retaining labels and table rows."""
    markdown = re.sub(r"(?m)^\[\^(\d+)\]:[ \t]*", r"Note \1. ", markdown)
    markdown = re.sub(r"(?<!\\)\[\^(\d+)\]", r"[\1]", markdown)
    lines = []
    row = None
    prefix = ""
    for t in MD.parse(markdown):
        if t.type == "tr_open":
            row = []
        elif t.type == "tr_close":
            lines.append(" | ".join(row))
            row = None
        elif t.type == "list_item_open":
            prefix = f"{t.info}. " if t.info else "• "
        elif t.type in ("fence", "code_block"):
            lines.append(t.content.rstrip())
        elif t.type == "inline":
            value = "".join(" " if x.type in ("softbreak", "hardbreak") else x.content
                            for x in t.children if x.type != "image").strip()
            if row is not None:
                row.append(value)
            elif value:
                lines.append(prefix + value)
                prefix = ""
    return "\n\n".join(lines).strip()


def pandoc(input, *args, directory=None):
    program = shutil.which("pandoc")
    if not program:
        raise RuntimeError("Pandoc is required to read or create EPUB files.")
    # Pandoc uses this epoch for EPUB metadata and ZIP entries.
    environment = {"SOURCE_DATE_EPOCH": "315532800", **os.environ}
    proc = subprocess.run([program, *args], input=input, cwd=directory, capture_output=True, env=environment)
    if proc.returncode:
        raise RuntimeError(proc.stderr.decode("utf-8", "replace").strip() or "Pandoc failed.")
    return proc.stdout.decode("utf-8").replace("\r\n", "\n")


def metadata_text(node):
    if isinstance(node, list):
        return "".join(metadata_text(i) for i in node)
    if not isinstance(node, dict):
        return ""
    kind = node["t"]
    if kind in ("Str", "MetaString"):
        return node["c"]
    if kind == "MetaList":
        return ", ".join(metadata_text(x) for x in node["c"])
    if kind == "Space":
        return " "
    return metadata_text(node.get("c"))


def simplify(node):
    """Keep visible link labels and image descriptions for translation."""
    if isinstance(node, list):
        for item in node:
            simplify(item)
    elif isinstance(node, dict):
        if node.get("t") in {"Image", "Link"}:
            node["t"] = "Span"
            node["c"] = node["c"][:2]
        for item in node.values():
            simplify(item)


def read_epub(path):
    # Pandoc follows the EPUB spine and separates documents with empty anchors.
    data = pandoc(path.read_bytes(), "-f", "epub", "-t", "json", "--sandbox")
    doc = json.loads(data)
    meta = doc["meta"]
    title = metadata_text(meta.get("title")).strip() or path.stem
    author = metadata_text(meta.get("author"))
    doc["meta"] = {}
    separator = "SECTION" + uuid5(NAMESPACE_URL, data).hex
    for block in doc["blocks"]:
        content = block.get("c")
        if block["t"] != "Para" or len(content) != 1 or content[0]["t"] != "Span":
            continue
        attributes, children = content[0]["c"]
        if not children and attributes[0].lower().endswith((".xhtml", ".html", ".htm", ".xml")):
            block["c"] = [{"t": "Str", "c": separator}]
    simplify(doc["blocks"])
    md = pandoc(json.dumps(doc).encode(), "-f", "json", "-t", "gfm-raw_html",
                "--wrap=none", "--reference-location=block", "--sandbox")
    sections = [p.strip() for p in md.split(separator) if p.strip()]
    if len(sections) == 1:
        sections = [p.strip() for p in re.split(r"(?m)(?=^# )", sections[0]) if p.strip()]
    if not sections or not any(to_text(s) for s in sections):
        raise ValueError("No readable EPUB text. Check for image-only content or copy protection.")
    return sections, title, author


def markdown_notes(md):
    """Link numbered Pandoc notes with exactly one reference each."""
    definition = re.compile(r"(?m)^\[\^(\d+)\]:[ \t]*(.*(?:\n(?: {4}|\t).*)*)")
    reference = re.compile(r"(?<!\\)\[\^(\d+)\](?!:)")
    marks = list(definition.finditer(md))
    if not marks:
        return md
    counts = Counter(m[1] for m in marks)
    refs = Counter(reference.findall(md))
    safe = {n for n in counts if counts[n] == refs[n] == 1}
    footer = [{"id": f"p0-{m[1]}", "number": m[1], "text": m[2], "link": m[1] in safe}
           for m in marks]
    body = definition.sub("", md).rstrip()
    body = reference.sub(lambda m: f"⟦p0-{m[1]}⟧" if m[1] in safe else m[0], body)
    return notes.to_html(body + "\n\n" + notes.section(footer, str), footer)


IMAGE = re.compile(r"images/p\d+/[\w.-]+\.(?:png|jpe?g)", re.I)


def local_image(resources, src):
    file = resources / src
    return IMAGE.fullmatch(src) and file.is_file() and file.resolve().is_relative_to(resources.resolve())


def to_html(markdown, resources):
    # Only include local images generated by the converter.
    def image(tokens, idx, options, env):
        src = tokens[idx].attrGet("src") or ""
        if local_image(resources, src):
            return f'<img src="{html.escape(src)}" alt="Figure" />'
        return html.escape(tokens[idx].content)

    render = MarkdownIt("commonmark", {"html": False}).enable("table")
    render.renderer.rules["image"] = image
    body = render.render(markdown_notes(markdown))
    # Restore only generated note links and leave other HTML escaped.
    anchor = (r'(?:&lt;sup&gt;)?&lt;a id=&quot;(?:ref|note)-(p\d+-\d+)&quot; '
             r'href=&quot;#(?:ref|note)-\1&quot;&gt;[\d*†‡?.]+&lt;/a&gt;(?:&lt;/sup&gt;)?')
    return re.sub(anchor, lambda m: html.unescape(m[0]), body)


def create_pdf(destination, body, title, author, resources):
    """Typeset A5 pages with selectable text, local figures and internal links."""
    sheet = pymupdf.paper_rect("a5")
    box = pymupdf.Rect(42, 42, sheet.width - 42, sheet.height - 50)
    css = """
        body { margin: 0; font: 11pt serif; line-height: 1.4; color: #20252c; }
        h1, h2, h3 { font-family: sans-serif; color: #174b52; page-break-after: avoid; }
        h1 { font-size: 20pt; } h2 { font-size: 16pt; }
        .notes { page-break-before: always; }
        p { margin: 0 0 .7em; } a { color: #076b71; }
        img { max-width: 100%; max-height: 475pt; }
        table { border-collapse: collapse; font-size: 9pt; }
        td, th { border: .5pt solid #abc2c4; padding: 4pt; }
        th { background-color: #e4eeee; }
        pre { white-space: pre-wrap; }
    """
    body = body.replace("<h1>Notes</h1>", '<h1 class="notes">Notes</h1>')
    story = pymupdf.Story(body, user_css=css, archive=pymupdf.Archive(str(resources)))
    with story.write_with_links(lambda *_: (sheet, box, None)) as doc:
        doc.set_metadata({"title": title, "author": author})
        for p in doc:
            # MuPDF adds a zero-width link at the destination anchor.
            for link in p.get_links():
                if link["from"].is_empty:
                    p.delete_link(link)
            p.insert_textbox((42, sheet.height - 32, sheet.width - 42, sheet.height - 12),
                             str(p.number + 1), fontsize=9, align=1, color=(.3, .4, .4))
        data = doc.tobytes(garbage=4, deflate=True, no_new_id=True)
    (destination / "book.pdf").write_bytes(data)


def create_epub(destination, body, title, author, language, digest, resources):
    identifier = uuid5(NAMESPACE_URL, json.dumps([title, author, language, digest, body]))
    args = ["--from=html", "--to=epub3", "--output=book.epub",
            "--metadata", f"identifier={identifier.urn}",
            "--metadata", f"title={title}", "--metadata", f"lang={language}"]
    if resources != destination:
        args.extend(["--resource-path", str(resources)])
    if author:
        args.extend(["--metadata", f"author={author}"])
    try:
        pandoc(body.encode("utf-8"), *args, directory=destination)
    except (OSError, RuntimeError):
        (destination / "book.epub").unlink(missing_ok=True)
        raise
