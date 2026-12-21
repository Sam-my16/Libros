# Mandatory book processing rules

## RAG requires an explicit request

- Never prepare RAG chunks, indexing files, embeddings, or vector databases unless the user explicitly requests them for that job. Conversion, OCR, and translation do not grant this permission. Use `--rag` only when requested.

## Deterministic processing

- Use fixed, reproducible rules at every step. Identical input and options must produce identical files.
- Do not guess. If a rule cannot resolve a case, keep the text as read and record the issue in `report.json`.
- Before changing a rule, write a failing test. Measure the change against a verified book and revert it if it introduces more errors than it fixes.
- Never overwrite or delete previous output.

## Footnotes

- Move footnotes out of the body into a final section titled “Notes”. Link each reference to its note and each note back to its reference.
- Preserve printed numbering, including chapter resets and asterisks. Internal IDs must be unique across the book.
- Join notes that continue onto the next page. Rejoin the body paragraph interrupted by the footer as well.
- Do not treat indented quotations, epigraphs, verse, or image captions as footnotes.
- Link only when the page’s references match its notes or a legible number matches unambiguously. Otherwise keep the note unlinked and include it in `notes_to_review`.

## Scans and OCR

- If a sheet contains two pages, split it at the gutter and deskew each page before OCR.
- Repeat OCR when the PDF has an invisible text layer over an image.
- Do not tune the rules to a single book. They must pass tests for other layouts and for pages without notes.
- OCR often misreads superscripts. Never guess a correction to a number or reference. Check every case in `notes_to_review`, `numbering_to_review`, `unmatched_references`, and `poor_ocr` against the page image.
- Check interleaved or out-of-order lines against the image.

## Before delivery

- Count references and notes by page and numbering sequence. Verify that every EPUB link works in both directions.
- Compare the text with the original extraction to confirm that moving notes did not lose content.
- Report the counts of linked and unresolved notes and list the pages checked against images.

## Translations

These rules apply to every translation, regardless of input format or target language.

### Proper names

- Preserve the source spelling of people, characters, places, entities, and cited titles. Respect diacritics, capitalization, and intentional variants. Do not Hispanicize, translate, or adapt these names to the target language.
- For OCR text, verify uncertain spellings against the page image. Before delivery, compare names with the original section by section and check that corrections appear in every format.

### Independent review after translation

1. Once the draft is complete, bring in a new agent who did not participate in the translation. Give the agent the original and draft with page or section references.
2. Ask the agent to compare meaning and intent, checking for omissions, additions, reversals of meaning, attribution errors, changes in voice, tone or register, and altered names. Request specific proposed corrections with locations and an account of what the agent checked.
3. Check the proposals against the source, apply justified corrections, and regenerate and verify the final files.
4. Report actual review coverage and unresolved questions. Distinguish automated checks, passage comparisons, and a complete reading.
