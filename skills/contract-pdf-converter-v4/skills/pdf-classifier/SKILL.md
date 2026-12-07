---
name: pdf-classifier
description: Inspect PDF at page level and route native, scanned, hybrid or uncertain pages to appropriate parsing paths.
---
# PDF Classifier

1. Inventory the entire file: page count, MediaBox/CropBox, rotation, annotations, fonts, image references, text spans and extracted-character coverage.
2. Classify **each page**, not just the whole PDF. Identify text-layer-only, image-only and mixed pages/regions.
3. Detect malformed fonts, replacement glyphs, empty spans, duplicate text layers, unusual encodings and likely reading-order ambiguity.
4. Return page-level classification plus document-level summary. Uncertain pages use hybrid routing and a review flag.
5. Route visual fidelity rendering separately from OCR/layout parsing. The fidelity renderer always renders the original PDF page.

Do not use text-layer presence alone as proof that text extraction is reliable.
