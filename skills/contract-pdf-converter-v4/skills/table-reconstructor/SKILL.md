---
name: table-reconstructor
description: Recover complex contract tables and preserve cell topology, repeated headers and cross-page continuation.
---
# Table Reconstructor

Detect table boundaries before paragraph reconstruction. Use PaddleOCR-VL, PP-StructureV3, Docling/TableFormer or a dedicated table detector for candidate structure; verify every grid against PDF lines, geometry, text spans and the rendered source page. Preserve raw cell strings and source coordinates.

Emit native Word tables with the verified row/column grid, explicit column widths and row heights, rowspan/colspan, borders, cell padding, repeated headers, and horizontal/vertical cell alignment. Preserve paragraph alignment and indentation inside each cell; do not simulate a table with spaces, tabs, images or flattened reading-order text. Cross-page continuation must be an explicit relation, not a guessed merge. Ambiguous topology blocks automatic editable reconstruction and requires review.
