---
name: ooxml-layout-restorer
description: Apply WordprocessingML/OOXML layout properties to editable contract DOCX reconstruction.
---
# OOXML Layout Restorer

Use this skill for the editable DOCX. Source page renders are internal validation evidence, not a page-image DOCX output.

## Required OOXML areas
- `word/document.xml`: paragraphs, runs, tables and section properties.
- `word/styles.xml`: style definitions and East Asian font mappings.
- `word/numbering.xml`: multilevel numbering definitions, abstract numbering and concrete numbering instances.
- `w:sectPr`: per-section page size, orientation, margins, columns and section breaks.
- `word/header*.xml` / `word/footer*.xml`: page headers, footers and fields.
- `w:tbl`, `w:tr`, `w:tc`: grid, widths, cell margins, borders, row properties, horizontal/vertical merges and repeated header rows.
- relationships and media: anchored images and page assets.

## Guardrails
- Keep geometry in points in IR; convert to EMU/twips only at serialization.
- Do not depend on default Word styles or installed default fonts. Set explicit values for critical formatting.
- Microsoft Word is the primary rendering and editing target. Use standard WordprocessingML and set `w:ascii`, `w:hAnsi`, `w:eastAsia` and `w:cs` font mappings for critical runs and styles.
- Do not embed source PDF fonts without license review.
- Validate with the target Microsoft Word version where possible. When Word is unavailable, use LibreOffice headless rendering for early visual checks and report suite-specific differences; do not rewrite the deliverable around LibreOffice behavior.
- Unsupported elements must be reported, not flattened silently in the editable output.
