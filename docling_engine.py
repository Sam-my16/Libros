"""Local Docling adapter with lazy imports."""
from functools import cache
from io import BytesIO
import os
from pathlib import Path

import pymupdf

MODELS = Path(__file__).resolve().parent / "models"
if not MODELS.exists() and MODELS.with_name("modelos").is_dir():
    MODELS = MODELS.with_name("modelos")


def crop(pdf, index, ocr_data, page):
    """Crop the footer to avoid extracting notes twice."""
    footer, rows = page["footer"], page["rows"]
    if ocr_data and not footer:
        return ocr_data
    with pymupdf.open(stream=ocr_data, filetype="pdf") as copy:
        if not ocr_data:
            copy.insert_pdf(pdf, from_page=index, to_page=index)
        if footer:
            limit = (rows[footer - 1]["y1"] + rows[footer]["y0"]) / 2
            box = copy[0].cropbox
            box.y1 = min(box.y0 + limit, box.y1)
            copy[0].set_cropbox(box)
        return copy.tobytes()


@cache
def converter():
    if not MODELS.is_dir():
        raise RuntimeError("Missing models/. See the Docling setup in README.md.")
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption

    options = PdfPipelineOptions(
        artifacts_path=MODELS, do_ocr=False, do_table_structure=True,
        generate_picture_images=True, images_scale=2.0, enable_remote_services=False,
    )
    return DocumentConverter(
        allowed_formats=[InputFormat.PDF],
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)},
    )


def analyze(data, destination, number, keep_margins=False, scans=False):
    """Process one page at a time to retain provenance and limit memory use."""
    engine = converter()
    from docling.datamodel.base_models import DocumentStream, ConversionStatus
    from docling_core.types.doc import ImageRefMode, ContentLayer

    file = DocumentStream(name=f"p{number}.pdf", stream=BytesIO(data))
    result = engine.convert(file)
    if result.status != ConversionStatus.SUCCESS:
        raise RuntimeError(f"Docling returned {result.status}.")
    doc = result.document
    folder = f"images/p{number:04d}"
    if doc.pictures:
        (destination / folder).mkdir(parents=True, exist_ok=True)
    md = doc.export_to_markdown(
        image_mode=ImageRefMode.REFERENCED, image_dir=destination / folder,
        image_uri_prefix=folder + "/", traverse_pictures=scans,
        included_content_layers={ContentLayer.BODY, ContentLayer.FURNITURE}
        if keep_margins else None,
    )
    tables = []
    for i, table in enumerate(doc.tables, 1):
        path = destination / "tables" / f"p{number:04d}_{i:03d}.csv"
        path.parent.mkdir(exist_ok=True)
        rows = table.export_to_dataframe(doc=doc)
        header = list(rows.columns) != list(range(len(rows.columns)))
        rows.to_csv(path, index=False, header=header, encoding="utf-8-sig")
        tables.append(path.relative_to(destination).as_posix())
    images = sorted(p.relative_to(destination).as_posix() for p in (destination / folder).glob("*"))
    return md.strip(), tables, images
