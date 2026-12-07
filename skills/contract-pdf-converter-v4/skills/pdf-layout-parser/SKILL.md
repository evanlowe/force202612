---
name: pdf-layout-parser
description: Extract page geometry, text spans, glyph/style metadata, blocks, images, drawings and source coordinates.
---
# PDF Layout Parser

## Primary source
PyMuPDF `Page.get_text("dict"/"rawdict")`, page geometry, `get_drawings`, image metadata and annotations. Record exact tool version.

## Complementary parser
Docling's `DocumentConverter` and `DoclingDocument.export_to_dict()` provide semantic/layout/table interpretation. Preserve the raw Docling JSON separately and map supported elements into the project IR; do not treat Docling JSON as the page-faithful source.

## Required fields
- MediaBox, CropBox, visible page rect, rotation, user unit if available
- page width/height in PDF points; coordinate origin top-left after PyMuPDF normalization
- text block bbox, line bbox, span bbox, exact text, font name, font size, flags, color and origin
- image bbox, extracted asset reference and hash
- vector drawing bbox/type/line/fill metadata where available
- source page, reading order, parser name/version, confidence and review flags

Keep raw text separate from normalized text. Do not discard span-level font changes or line breaks.
