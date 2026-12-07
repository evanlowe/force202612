---
name: editable-reconstructor
description: Reconstruct a separate editable DOCX using native Word paragraphs, tables, styles and multilevel numbering.
---
# Editable Reconstructor

1. Consume normalized Document IR, not raw Markdown.
2. Rebuild paragraphs, heading styles, list numbering, tables and sections as native Word elements. Never flatten recognized tables into tab-separated or reading-order text.
3. Infer paragraph alignment from line and block geometry. Preserve centered and right-aligned content, justified body text, left/right indentation, first-line or hanging indentation, tab stops, paragraph spacing and line spacing. Use Word paragraph properties rather than repeated spaces.
4. Reconstruct verified tables with native rows and cells, explicit column widths, merged cells, repeated header rows, borders, cell margins and horizontal/vertical cell alignment. Keep ambiguous cells reviewable instead of guessing topology.
5. Preserve page size and section boundaries where source page breaks are meaningful, but report reflow and pagination changes.
6. Use exact PDF font metadata as a reference. Apply only approved font substitutions from config; do not extract/repackage embedded font files unless license permits.
7. Optimize the deliverable for Microsoft Word. Set explicit ASCII, high-ANSI, East Asian and complex-script font mappings; prefer an approved Word-available CJK font such as Microsoft YaHei when substitution is required.
8. Use OOXML for multilevel numbering, table merges, repeated header rows, cell margins/borders, header/footer parts and page fields.
9. Keep signatures/stamps as image assets at approximate page-relative position. Flag floating-object placement as approximation if not reconstructed exactly.
10. Use LibreOffice as a secondary local renderer when Word is unavailable. Keep LibreOffice-only substitutions in the test environment or a disposable test copy, never in the Word-targeted deliverable.
11. Emit a reconstruction log: exact, approximated, unsupported, manually reviewed.

Never describe this output as pixel-perfect unless the rendered comparison actually passes the configured threshold.
