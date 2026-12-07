---
name: docx-generator
description: Generate an editable DOCX from normalized contract IR using native Word paragraphs, tables, numbering and sections.
---
# DOCX Generator

Generate `contract-editable.docx` with `editable-reconstructor`. Do not generate a page-image DOCX fallback.

## Editable reconstruction requirements
- Consume versioned Document IR.
- Preserve exact raw text, source page and bbox traceability.
- Use native Word paragraphs, heading styles, tables and numbering definitions.
- Preserve section size, orientation, page breaks, headers/footers and page fields where possible.
- Use OOXML for features not supported by python-docx.
- Audit source fonts and record substitutions.
- Keep stamps/signatures as image assets; do not redraw or OCR them as text.
- Emit a reconstruction log listing exact, approximate, unsupported and review-required elements.

Never claim visual parity without rendering the output DOCX to PDF and comparing page by page.
