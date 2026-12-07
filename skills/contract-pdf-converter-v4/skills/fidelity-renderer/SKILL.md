---
name: fidelity-renderer
description: Render immutable source pages for OCR input, asset extraction and editable DOCX visual validation. Do not use it to create a page-image DOCX.
---
# Fidelity Renderer

## Goal
Preserve internal source evidence for OCR, stamps, signatures, seals, watermarks, tables and visual comparison.

## Procedure
1. Render every source page separately at configurable DPI (default 400 for contract mode) using PyMuPDF `get_pixmap(dpi=..., colorspace=RGB, alpha=False, annots=True)`.
2. Store lossless PNG by default. Record width/height in pixels, source page dimensions in points, DPI, file hash, rotation and render options.
3. Do not crop, deskew, denoise, recolor, OCR-clean or otherwise alter the fidelity master.
4. Use these renders to compare the editable DOCX page by page after Word/LibreOffice rendering.
5. Keep page renders as intermediate artifacts. Never package them as a page-image DOCX fallback.
